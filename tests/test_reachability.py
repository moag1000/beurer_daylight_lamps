"""Bluetooth path explanations from Home Assistant, through the real stack."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

MAC = "AA:BB:CC:DD:EE:01"


async def test_diagnostics_explain_bluetooth_paths(
    hass: HomeAssistant, setup_lamp, hass_client
) -> None:
    """The diagnostics download says which scanners can reach the lamp."""
    entry = await setup_lamp(MAC)
    reachability = entry.runtime_data.instance.reachability()
    assert reachability
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diagnostics["connection"]["bluetooth_paths"] == reachability
