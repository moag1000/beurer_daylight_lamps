"""The lamp in the device registry: deleting devices and the name users gave it."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.beurer_daylight_lamps.const import (
    DOMAIN,
    THERAPY_HUB_IDENTIFIER,
)
from custom_components.beurer_daylight_lamps.therapy_hub import is_hub_entry

MAC = "AA:BB:CC:DD:EE:01"


async def _remove(hass: HomeAssistant, ws_client, device_id: str, entry_id: str):
    client = await ws_client()
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": entry_id,
            "device_id": device_id,
        }
    )
    return await client.receive_json()


async def test_lamp_and_hub_cannot_be_deleted_stale_device_can(
    hass: HomeAssistant, setup_lamp, hass_ws_client
) -> None:
    """The active lamp and the hub stay; a device the lamp no longer uses goes."""
    assert await async_setup_component(hass, "config", {})
    entry = await setup_lamp(MAC)
    registry = dr.async_get(hass)
    lamp = registry.async_get_device_by_identifier(
        (DOMAIN, dr.format_mac(MAC)), entry.entry_id
    )
    hub_entry = next(
        e for e in hass.config_entries.async_entries(DOMAIN) if is_hub_entry(e)
    )
    hub = registry.async_get_device_by_identifier(
        (DOMAIN, THERAPY_HUB_IDENTIFIER), hub_entry.entry_id
    )
    # e.g. the lamp of this entry before it was replaced by another one
    stale = registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "aa:bb:cc:dd:ee:99")},
        name="Old lamp",
    )

    assert not (await _remove(hass, hass_ws_client, lamp.id, entry.entry_id))["success"]
    assert not (await _remove(hass, hass_ws_client, hub.id, hub_entry.entry_id))[
        "success"
    ]
    assert (await _remove(hass, hass_ws_client, stale.id, entry.entry_id))["success"]

    assert registry.async_get(lamp.id) is not None
    assert registry.async_get(hub.id) is not None
    assert registry.async_get(stale.id) is None


async def test_repair_issues_use_the_name_the_user_gave(
    hass: HomeAssistant, setup_lamp
) -> None:
    """Repair issues name the lamp as the user renamed it on the device page."""
    entry = await setup_lamp(MAC)
    registry = dr.async_get(hass)
    lamp = registry.async_get_device_by_identifier(
        (DOMAIN, dr.format_mac(MAC)), entry.entry_id
    )
    instance = entry.runtime_data.instance
    assert instance._device_display_name() == "TL100"

    registry.async_update_device(lamp.id, name_by_user="Bedroom lamp")
    assert instance._device_display_name() == "Bedroom lamp"
