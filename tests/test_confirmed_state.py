"""On/off follows what the lamp reports, not only what was sent to it.

Frames captured from a TL100 that was switched off at the lamp during a
sunrise, reported that, and stayed "on" in Home Assistant for days.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.const import (
    CMD_MODE,
    MAX_UNANSWERED_STATUS_REQUESTS,
    MODE_WHITE,
)

M = "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"
OFF = bytearray.fromhex("feef0c09abbb04d0ff2b550d0a")
WHITE_75 = bytearray.fromhex("feef0c0dabbb08d001014b0078eb550d0a")


@pytest.fixture
def inst():
    """A connected TL100 that is on and has recorded packets."""
    device = MagicMock(address="AA:BB:CC:DD:EE:FF")
    device.name = "TL100"
    instance = BeurerInstance(device)
    instance._client = MagicMock(is_connected=True)
    instance._send_packet = AsyncMock()
    instance._available = True
    instance._light_on = True
    with patch(f"{M}.asyncio.sleep", new=AsyncMock()):
        yield instance


async def test_off_reported_twice_is_off(inst: BeurerInstance) -> None:
    """Both queries of one status request answered with "off"."""
    callback = MagicMock()
    inst.set_update_callback(callback)
    await inst._handle_notification(MagicMock(), OFF)
    assert inst.is_on is True
    await inst._handle_notification(MagicMock(), OFF)
    assert inst.is_on is False
    callback.assert_called()


async def test_single_off_from_a_lit_lamp(inst: BeurerInstance) -> None:
    """Off for one mode, on for the other: the lamp is lit (bug before 1.9.5)."""
    for _ in range(3):
        await inst._handle_notification(MagicMock(), WHITE_75)
        await inst._handle_notification(MagicMock(), OFF)
    assert inst.is_on is True


async def test_off_during_mode_switch_is_ignored(inst: BeurerInstance) -> None:
    """A late reply must not turn the state off while a command runs."""
    inst._mode_switch_target = MagicMock()
    await inst._handle_notification(MagicMock(), OFF)
    await inst._handle_notification(MagicMock(), OFF)
    assert inst.is_on is True


async def test_silent_lamp_becomes_unknown(inst: BeurerInstance) -> None:
    """Commands accepted but no status reply: do not claim it is on."""
    callback = MagicMock()
    inst.set_update_callback(callback)
    for _ in range(MAX_UNANSWERED_STATUS_REQUESTS):
        await inst.request_status()
    assert inst.is_on is True
    await inst.request_status()
    assert inst.is_on is None
    callback.assert_called_once()

    # the next command must not rely on the mode it assumed before
    inst._send_packet.reset_mock()
    await inst.set_white(200)
    assert inst._send_packet.await_args_list[0].args[0] == [CMD_MODE, MODE_WHITE]
    assert inst.is_on is None


@pytest.mark.parametrize(
    ("frame", "expected"), [(WHITE_75, True), (OFF, False)], ids=["on", "off"]
)
async def test_answer_ends_unknown(
    inst: BeurerInstance, frame: bytearray, expected: bool
) -> None:
    """The first reply after the silence sets the state again."""
    for _ in range(MAX_UNANSWERED_STATUS_REQUESTS + 1):
        await inst.request_status()
    assert inst.is_on is None
    callback = MagicMock()
    inst.set_update_callback(callback)
    await inst._handle_notification(MagicMock(), frame)
    assert inst.is_on is expected
    callback.assert_called()


async def test_answering_lamp_stays_known(inst: BeurerInstance) -> None:
    """A lamp that answers is never unknown."""
    for _ in range(3 * MAX_UNANSWERED_STATUS_REQUESTS):
        await inst.request_status()
        await inst._handle_notification(MagicMock(), WHITE_75)
    assert inst.is_on is True
