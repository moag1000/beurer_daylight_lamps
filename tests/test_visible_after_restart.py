"""A lamp that is in range is found again without a new advertisement event.

Home Assistant reports an advertisement only when its content changes. The lamp
always sends the same one, so when a scanner that cannot connect (a Shelly) hears
it first after a restart, no event for a connectable path has to follow.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.coordinator import (
    BeurerDataUpdateCoordinator,
)

FROM_ADDRESS = (
    "custom_components.beurer_daylight_lamps.beurer_daylight_lamps"
    ".bluetooth.async_ble_device_from_address"
)


@pytest.fixture
def lamp(hass: HomeAssistant):
    """A lamp that was not visible when Home Assistant started."""
    device = MagicMock(address="AA:BB:CC:DD:EE:FF")
    device.name = "TL100"
    instance = BeurerInstance(device, None, hass)
    instance._ble_available = False
    instance._auto_reconnect = AsyncMock()
    coordinator = BeurerDataUpdateCoordinator(hass, instance, "TL100")
    coordinator._first_refresh = False
    return instance, coordinator


async def test_poll_reconnects_a_visible_lamp(hass: HomeAssistant, lamp) -> None:
    """A proxy sees the lamp, but no callback came: the poll reconnects."""
    instance, coordinator = lamp
    with patch(FROM_ADDRESS, return_value=instance._ble_device) as lookup:
        await coordinator._async_update_data()
        await hass.async_block_till_done()
    assert lookup.call_args.kwargs["connectable"] is True
    assert instance.ble_available
    instance._auto_reconnect.assert_called_once()


async def test_poll_leaves_an_absent_lamp_alone(hass: HomeAssistant, lamp) -> None:
    """No scanner that can connect sees the lamp: no connection attempt."""
    instance, coordinator = lamp
    with patch(FROM_ADDRESS, return_value=None):
        await coordinator._async_update_data()
        await hass.async_block_till_done()
    assert not instance.ble_available
    instance._auto_reconnect.assert_not_called()


async def test_absent_lamp_is_looked_up_every_minute(lamp) -> None:
    """The lookup costs no radio traffic, so it runs often enough to notice."""
    _, coordinator = lamp
    with patch(FROM_ADDRESS, return_value=None):
        await coordinator._async_update_data()
    assert coordinator.current_poll_interval == 60
