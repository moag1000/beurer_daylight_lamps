"""At least one second between any two packets, chained ones included.

The lamp firmware freezes when several packets arrive within 2-3 seconds. The
gap is checked on the GATT client, below every command chain, with a fake clock.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.exc import BleakError
from homeassistant.components.light import ColorMode

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.const import (
    CMD_OFF,
    MODE_RGB,
    MODE_WHITE,
    READ_CHARACTERISTIC_UUID,
    WRITE_CHARACTERISTIC_UUID,
)
from custom_components.beurer_daylight_lamps.light import BeurerLight
from tests.conftest import create_mock_coordinator

M = "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"
GAP = 1.0
real_sleep = asyncio.sleep


class Lamp:
    """A connected instance whose packets are recorded with their time."""

    def __init__(self, name: str) -> None:
        self.now = 1000.0
        self.write_seconds = 0.0
        self.packets: list[tuple[float, float, bytes]] = []
        self.fail_next = False
        device = MagicMock(address="AA:BB:CC:DD:EE:FF")
        device.name = name
        self.inst = BeurerInstance(device)
        self.inst._client = self.client()
        self.inst._write_uuid = WRITE_CHARACTERISTIC_UUID
        self.inst._available = True

    def client(self) -> MagicMock:
        client = MagicMock(is_connected=True)
        client.write_gatt_char = AsyncMock(side_effect=self.write)
        client.start_notify = AsyncMock()
        client.stop_notify = AsyncMock()
        client.disconnect = AsyncMock()
        client.services = [
            SimpleNamespace(
                characteristics=[
                    SimpleNamespace(uuid=WRITE_CHARACTERISTIC_UUID),
                    SimpleNamespace(uuid=READ_CHARACTERISTIC_UUID),
                ]
            )
        ]
        return client

    async def write(self, _uuid: str, data: bytes) -> None:
        start = self.now
        self.now += self.write_seconds
        self.packets.append((start, self.now, bytes(data)))
        if self.fail_next:
            self.fail_next = False
            raise BleakError("link lost")

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await real_sleep(0)

    def assert_spaced(self, at_least: int) -> None:
        assert len(self.packets) >= at_least
        gaps = [
            round(later[0] - earlier[1], 6)
            for earlier, later in zip(self.packets, self.packets[1:], strict=False)
        ]
        assert min(gaps) >= GAP, gaps


@pytest.fixture(params=["TL100", "WL75_1"])
def lamp(request: pytest.FixtureRequest):
    """A lamp on a fake clock."""
    lamp = Lamp(request.param)
    fake_time = MagicMock(wraps=time)
    fake_time.monotonic = lambda: lamp.now
    with (
        patch(f"{M}.time", fake_time),
        patch(f"{M}.asyncio.sleep", new=lamp.sleep),
    ):
        yield lamp


@pytest.mark.parametrize(
    ("command", "packets"),
    [
        (lambda i: i.set_white(200), 3),
        (lambda i: i.set_color((1, 2, 3)), 3),
        (lambda i: i.set_color_with_brightness((1, 2, 3), 100), 4),
        (lambda i: i.set_color_with_brightness_fast((1, 2, 3), 100), 3),
        (lambda i: i.set_effect("Rainbow"), 3),
        (lambda i: i.set_timer(30), 3),
        (lambda i: i.turn_on(), 3),
        (lambda i: i.turn_off(), 3),
        (lambda i: i.send_command([0x30, 1], [0x30, 2]), 2),
    ],
    ids=[
        "white",
        "color",
        "color_brightness",
        "fast",
        "effect",
        "timer",
        "on",
        "off",
        "raw",
    ],
)
@pytest.mark.parametrize("write_seconds", [0.0, 0.8])
async def test_chained_packets(
    lamp: Lamp,
    command: Callable[[BeurerInstance], Awaitable[None]],
    packets: int,
    write_seconds: float,
) -> None:
    """Packets of one command, mode switch included, keep the gap."""
    lamp.write_seconds = write_seconds
    await command(lamp.inst)
    lamp.assert_spaced(packets)


async def test_separate_commands(lamp: Lamp) -> None:
    """Commands from several entities at once keep the gap too."""
    await asyncio.gather(
        lamp.inst.set_white(200),
        lamp.inst.set_color((1, 2, 3)),
        lamp.inst.request_status(),
        lamp.inst.turn_off(),
    )
    lamp.assert_spaced(8)


async def test_connection_setup(lamp: Lamp) -> None:
    """The packets sent right after connecting keep the gap."""
    async with lamp.inst._command_lock.hold():
        assert await lamp.inst._setup_after_connect()
    lamp.assert_spaced(4)


async def test_resend_after_link_error(lamp: Lamp) -> None:
    """A lost packet is not repeated right behind the reconnect packets."""

    async def connect() -> bool:
        lamp.inst._client = lamp.client()
        lamp.inst._write_uuid = WRITE_CHARACTERISTIC_UUID
        await lamp.inst._request_status()
        return True

    lamp.fail_next = True
    lamp.inst.connect = connect
    lamp.inst.disconnect = AsyncMock(
        side_effect=lambda: setattr(lamp.inst._client, "is_connected", False)
    )
    await lamp.inst.send_command([0x30, 1])
    lamp.assert_spaced(4)


@pytest.mark.parametrize("lamp", ["TL100"], indirect=True)
@pytest.mark.parametrize(
    ("color_on", "modes"),
    [(True, [MODE_RGB, MODE_WHITE]), (False, [MODE_WHITE, MODE_RGB])],
)
async def test_off_starts_with_the_lit_mode(
    lamp: Lamp, color_on: bool, modes: list[int]
) -> None:
    """The lamp goes dark with the first packet, not one gap later."""
    lamp.inst._color_on = color_on
    lamp.inst._light_on = not color_on
    await lamp.inst.turn_off()
    assert [(p[2][7], p[2][8]) for p in lamp.packets[:2]] == [
        (CMD_OFF, mode) for mode in modes
    ]


@pytest.mark.parametrize("lamp", ["TL100"], indirect=True)
@pytest.mark.parametrize("seconds", [1, 10, 25])
async def test_fade_keeps_gap_and_duration(hass, lamp: Lamp, seconds: int) -> None:
    """A fade never sends faster and still ends on time."""
    inst = lamp.inst
    inst._mode = ColorMode.WHITE
    inst._light_on = True
    inst._brightness = 50
    light = BeurerLight(create_mock_coordinator(inst), "Lamp", "entry")
    light.hass = hass
    light.async_write_ha_state = MagicMock()

    with patch(
        "custom_components.beurer_daylight_lamps.light.time",
        MagicMock(monotonic=lambda: lamp.now),
    ):
        await light.async_turn_on(brightness=250, transition=seconds)
        fade_start = lamp.now
        await hass.async_block_till_done(wait_background_tasks=True)

    lamp.assert_spaced(4)
    assert inst.white_brightness == 250
    # the closing status requests may take a few gaps more
    assert lamp.now - fade_start <= seconds + 4 * GAP
