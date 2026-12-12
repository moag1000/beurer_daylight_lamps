"""Base entity for the entities of a lamp."""

from __future__ import annotations

from homeassistant.helpers.device_registry import (
    CONNECTION_BLUETOOTH,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, VERSION, detect_model
from .coordinator import BeurerDataUpdateCoordinator


def lamp_device_info(mac: str, device_name: str) -> DeviceInfo:
    """Return the device of a lamp."""
    mac = format_mac(mac)
    return DeviceInfo(
        identifiers={(DOMAIN, mac)},
        name=device_name,
        manufacturer="Beurer",
        model=detect_model(device_name),
        sw_version=VERSION,
        connections={(CONNECTION_BLUETOOTH, mac)},
    )


class BeurerEntity(CoordinatorEntity[BeurerDataUpdateCoordinator]):
    """An entity of a lamp: on the lamp's device, updated by its coordinator."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: BeurerDataUpdateCoordinator, device_name: str
    ) -> None:
        """Attach the entity to the lamp."""
        super().__init__(coordinator)
        self._instance = coordinator.instance
        self._device_name = device_name
        self._attr_device_info = lamp_device_info(self._instance.mac, device_name)
