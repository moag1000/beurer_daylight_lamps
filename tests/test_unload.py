"""Unloading a lamp stops everything that could still talk to it."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import format_mac

from custom_components.beurer_daylight_lamps.beurer_daylight_lamps import (
    BeurerInstance,
)
from custom_components.beurer_daylight_lamps.const import DOMAIN

MAC = "AA:BB:CC:DD:EE:01"


async def test_unload_stops_running_sunrise(hass: HomeAssistant, setup_lamp) -> None:
    """A sunrise must not keep sending from the instance of an unloaded entry."""
    entry = await setup_lamp(MAC)
    instance = entry.runtime_data.instance
    light_id = er.async_get(hass).async_get_entity_id("light", DOMAIN, format_mac(MAC))

    await hass.services.async_call(
        DOMAIN,
        "start_sunrise",
        {"duration": 30},
        target={"entity_id": light_id},
        blocking=True,
    )
    simulation = instance.sunrise_simulation
    task = simulation._task
    assert simulation.is_running
    assert task is not None
    assert not task.done()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert not simulation.is_running
    assert task.done()


async def test_no_connect_after_shutdown(hass: HomeAssistant) -> None:
    """A late command on an unloaded instance must not open a connection."""
    device = MagicMock()
    device.address = MAC
    device.name = "TL100"
    instance = BeurerInstance(device, rssi=-60, hass=hass)
    await instance.shutdown()

    with patch(
        "custom_components.beurer_daylight_lamps.beurer_daylight_lamps."
        "establish_connection",
        AsyncMock(),
    ) as establish:
        assert await instance.connect() is False
    establish.assert_not_called()
