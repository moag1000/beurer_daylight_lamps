"""Switch "Keep connected": release the link of a dark lamp.

A TL100 glows faintly while a Bluetooth client is connected, also with both
channels off.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import mock_restore_cache

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.switch import (
    KEEP_CONNECTED_DESCRIPTION,
    BeurerKeepConnectedSwitch,
)
from tests.conftest import create_mock_coordinator

M = "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"


@pytest.fixture
def lamp():
    """A connected, dark TL100 whose link may be released."""
    device = MagicMock(address="AA:BB:CC:DD:EE:FF")
    device.name = "TL100"
    instance = BeurerInstance(device)
    instance._available = True
    instance._keep_connected = False
    client = MagicMock(is_connected=True, stop_notify=AsyncMock())

    async def disconnect() -> None:
        client.is_connected = False
        instance._on_disconnect(client)

    client.disconnect = AsyncMock(side_effect=disconnect)
    instance._client = client
    yield instance
    instance._cancel_idle_disconnect()


async def test_dark_lamp_is_released_and_shown_off(lamp: BeurerInstance) -> None:
    """Idle time over: link gone, no reconnect, "off" instead of "unknown"."""
    with (
        patch(f"{M}.IDLE_DISCONNECT_DELAY", 0),
        patch.object(lamp, "_auto_reconnect", new=AsyncMock()) as reconnect,
    ):
        lamp._schedule_idle_disconnect()
        for _ in range(100):
            if not lamp.is_connected:
                break
            await asyncio.sleep(0.01)
    assert lamp.is_connected is False
    assert lamp.is_on is False
    reconnect.assert_not_called()


@pytest.mark.parametrize(
    "attribute", ["_light_on", "_color_on", "_keep_connected", "_state_unconfirmed"]
)
async def test_link_is_kept(lamp: BeurerInstance, attribute: str) -> None:
    """Lit, setting on, or state unknown: the link stays."""
    setattr(lamp, attribute, True)
    lamp._schedule_idle_disconnect()
    assert lamp._idle_disconnect_handle is None
    await lamp._release_link()
    assert lamp.is_connected is True


async def test_lamp_that_went_dark_by_itself_is_released(lamp: BeurerInstance) -> None:
    """Timer end: no command follows, the countdown must start anyway."""
    lamp._light_on = True
    await lamp._trigger_update()
    assert lamp._idle_disconnect_handle is None
    await lamp._handle_notification(
        MagicMock(), bytearray.fromhex("feef0c0babbb06eb010000ec550d0a")
    )
    assert lamp.is_on is False
    assert lamp._idle_disconnect_handle is not None


async def test_released_lamp_is_left_alone(lamp: BeurerInstance) -> None:
    """Neither a poll nor an advertisement connects again."""
    await lamp._release_link()
    with patch.object(lamp, "connect", new=AsyncMock()) as connect:
        await lamp.update()
        lamp._available = False
        with patch.object(lamp, "_safe_create_task") as create:
            lamp.mark_seen()
        await lamp._auto_reconnect()
    connect.assert_not_called()
    create.assert_not_called()


async def test_link_lost_while_dark_stays_down(lamp: BeurerInstance) -> None:
    """Switched off with its button the lamp drops the link itself."""
    with patch.object(lamp, "_auto_reconnect", new=AsyncMock()) as reconnect:
        await lamp._client.disconnect()
    reconnect.assert_not_called()
    assert lamp.is_on is False


async def test_command_connects_again(lamp: BeurerInstance) -> None:
    """A command reaches a released lamp, which then is no longer released."""
    await lamp._release_link()
    client = MagicMock(is_connected=True, write_gatt_char=AsyncMock())

    async def setup() -> bool:
        lamp._write_uuid = "w"
        lamp._available = True
        return True

    with (
        patch(f"{M}.asyncio.sleep", new=AsyncMock()),
        patch(f"{M}.establish_connection", new=AsyncMock(return_value=client)),
        patch.object(lamp, "_setup_after_connect", new=setup),
        patch.object(lamp, "_start_watchdog"),
    ):
        await lamp.set_white(200)
    assert client.write_gatt_char.await_count > 0
    assert lamp.is_on is True

    # lit now: a lost link is restored as usual
    client.is_connected = False
    with patch.object(lamp, "_auto_reconnect", new=AsyncMock()) as reconnect:
        lamp._on_disconnect(client)
    reconnect.assert_called_once()


async def test_switching_on_connects_now(lamp: BeurerInstance) -> None:
    """E.g. before a wake-up ramp."""
    await lamp._release_link()
    with patch.object(lamp, "connect", new=AsyncMock(return_value=True)) as connect:
        await lamp.set_keep_connected(True)
    connect.assert_awaited_once()


@pytest.mark.parametrize(("stored", "expected"), [("off", False), ("on", True)])
async def test_setting_is_restored(
    hass: HomeAssistant, lamp: BeurerInstance, stored: str, expected: bool
) -> None:
    """The setting survives a restart."""
    lamp._keep_connected = True
    lamp._client.is_connected = False
    entity = BeurerKeepConnectedSwitch(
        create_mock_coordinator(lamp), "Lamp", KEEP_CONNECTED_DESCRIPTION
    )
    entity.hass = hass
    entity.entity_id = "switch.lamp_keep_connected"
    mock_restore_cache(hass, [State(entity.entity_id, stored)])
    await entity.async_added_to_hass()
    assert entity.is_on is expected
    assert entity.available is True
