"""The lamp's own power button (E8) and the D0 FF status that follows it.

Packets captured from two TL100: after a press the lamp sends E8, drops the
link and then answers every status request with 04 D0 FF, lit or dark.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.components.light import ColorMode

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)

M = "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"
BUTTON = bytearray.fromhex("feef0c0babbb06e8000000ee550d0a")
SHORT_OFF = bytearray.fromhex("feef0c09abbb04d0ff2b550d0a")
WHITE_OFF = bytearray.fromhex("feef0c0dabbb08d00100630078c2550d0a")


@pytest.fixture
def lamp():
    """A connected, dark TL100."""
    device = MagicMock(address="AA:BB:CC:DD:EE:FF")
    device.name = "TL100"
    instance = BeurerInstance(device)
    instance._client = MagicMock(is_connected=True)
    instance._send_packet = AsyncMock()
    instance._available = True
    with patch(f"{M}.asyncio.sleep", new=AsyncMock()):
        yield instance


async def receive(lamp: BeurerInstance, *frames: bytearray) -> None:
    """Let the lamp send frames."""
    for frame in frames:
        await lamp._handle_notification(MagicMock(), frame)


async def test_button_turns_lit_lamp_off(lamp: BeurerInstance) -> None:
    """A press while RGB is lit shows the lamp off and refreshes HA."""
    lamp._color_on = True
    lamp._mode = ColorMode.RGB
    callback = MagicMock()
    lamp.set_update_callback(callback)
    await receive(lamp, BUTTON)
    assert lamp.is_on is False
    callback.assert_called()


async def test_button_turns_dark_lamp_on_in_white(lamp: BeurerInstance) -> None:
    """A press while off shows native white with its last brightness."""
    lamp._brightness = 128
    await receive(lamp, BUTTON)
    assert lamp.is_on is True
    assert lamp.color_mode == ColorMode.WHITE
    assert lamp.white_brightness == 128


async def test_button_burst_counts_once(lamp: BeurerInstance) -> None:
    """Copies of one press must not toggle the state back."""
    lamp._light_on = True
    await receive(lamp, BUTTON, BUTTON, BUTTON)
    assert lamp.is_on is False


async def test_second_press_toggles_again(lamp: BeurerInstance) -> None:
    """A real second press switches back on."""
    lamp._light_on = True
    await receive(lamp, BUTTON)
    lamp._last_button_event -= 1.0  # the next press comes a second later
    await receive(lamp, BUTTON)
    assert lamp.is_on is True


async def test_short_off_keeps_a_lamp_lit_by_its_button(lamp: BeurerInstance) -> None:
    """D0 FF is no "off" after the lamp was switched on at the lamp."""
    await receive(lamp, BUTTON, SHORT_OFF, SHORT_OFF, SHORT_OFF)
    assert lamp.is_on is True


async def test_real_status_ends_the_button_state(lamp: BeurerInstance) -> None:
    """Once the lamp reports real values, D0 FF twice means off again."""
    await receive(lamp, BUTTON, WHITE_OFF)
    assert lamp.is_on is False
    lamp._light_on = True
    await receive(lamp, SHORT_OFF, SHORT_OFF)
    assert lamp.is_on is False


async def test_turn_off_ends_the_button_state(lamp: BeurerInstance) -> None:
    """Switched on at the lamp, then off and on from Home Assistant."""
    await receive(lamp, BUTTON)
    await lamp.turn_off()
    lamp._light_on = True
    await receive(lamp, SHORT_OFF, SHORT_OFF)
    assert lamp.is_on is False


async def test_unknown_state_stays_unknown(lamp: BeurerInstance) -> None:
    """Without a known state there is nothing to toggle."""
    lamp._state_unconfirmed = True
    await receive(lamp, BUTTON)
    assert lamp.is_on is None


async def test_switching_off_at_the_lamp_stops_the_simulation(
    lamp: BeurerInstance,
) -> None:
    """A sunrise must not go on sending to a lamp that was switched off."""
    lamp._light_on = True
    lamp._sunrise_simulation = MagicMock(stop=AsyncMock())
    session = lamp._therapy_session_task = MagicMock(done=lambda: False)
    await receive(lamp, BUTTON)
    lamp._sunrise_simulation.stop.assert_awaited_once()
    session.cancel.assert_called_once()
