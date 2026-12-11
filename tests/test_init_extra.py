"""Extra coverage for setup helpers and services in __init__.py."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryNotReady,
)
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.beurer_daylight_lamps as integ
from custom_components.beurer_daylight_lamps.const import DOMAIN

PKG = "custom_components.beurer_daylight_lamps"


class TestSetupHelpers:
    """Instance creation and Bluetooth callbacks."""

    def test_create_instance_failure_raises_issue(self, hass: HomeAssistant) -> None:
        entry = MockConfigEntry(
            domain=DOMAIN, data={"mac": "AA:BB:CC:DD:EE:FF", "name": "TL100"}
        )
        with (
            patch(f"{PKG}.BeurerInstance", side_effect=ValueError("boom")),
            pytest.raises(ConfigEntryNotReady),
        ):
            integ._create_instance(hass, entry, MagicMock(), -60, True)  # noqa: FBT003
        issue = ir.async_get(hass).async_get_issue(
            DOMAIN, f"initialization_failed_{entry.entry_id}"
        )
        assert issue is not None
        assert issue.translation_placeholders["error"] == "boom"

    def test_create_instance_unavailable(self, hass: HomeAssistant) -> None:
        entry = MockConfigEntry(domain=DOMAIN, data={"mac": "AA:BB:CC:DD:EE:FF"})
        with patch(f"{PKG}.BeurerInstance") as cls:
            inst = integ._create_instance(hass, entry, MagicMock(), None, False)  # noqa: FBT003
        assert inst is cls.return_value
        assert inst._ble_available is False
        assert inst._device_name == "Beurer Lamp"

    def test_bluetooth_callbacks(self, hass: HomeAssistant) -> None:
        entry = MagicMock()
        inst = MagicMock()
        new_device = object()
        with (
            patch(f"{PKG}.bluetooth.async_register_callback") as reg,
            patch(f"{PKG}.bluetooth.async_track_unavailable") as track,
            patch(f"{PKG}._get_ble_device_and_rssi", return_value=(new_device, -55)),
        ):
            integ._register_bluetooth_callbacks(hass, entry, inst, "AA:BB")
            discovered = reg.call_args.args[1]
            unavailable = track.call_args.args[1]
            info = MagicMock(rssi=-55, address="AA:BB", source="hci0")
            discovered(info, MagicMock())
            inst.update_rssi.assert_called_once_with(-55)
            inst.update_ble_device.assert_called_once_with(new_device)
            inst.mark_seen.assert_called_once()
            info.rssi = None
            discovered(info, MagicMock())
            assert inst.update_rssi.call_count == 1
            unavailable(info)
            inst.mark_unavailable.assert_called_once()
        assert entry.async_on_unload.call_count == 2


async def test_remove_config_entry_device(hass: HomeAssistant) -> None:
    assert await integ.async_remove_config_entry_device(hass, MagicMock(), MagicMock())
