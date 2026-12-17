"""Therapy Hub: per-person therapy totals across all Beurer lamps.

The hub is a config entry of its own (created automatically with the first
lamp, removed with the last one). It owns the "Beurer Therapy Hub" device and
the per-person sensors, so they do not depend on which lamp is loaded.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import SOURCE_SYSTEM
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .config_flow import DEFAULT_THERAPY_GOAL
from .const import (
    CONF_ENTRY_TYPE,
    DOMAIN,
    ENTRY_TYPE_THERAPY_HUB,
    LOGGER,
    THERAPY_HUB_IDENTIFIER,
)
from .therapy import start_of_local_week

if TYPE_CHECKING:
    from collections.abc import Iterator

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .data import BeurerConfigEntry
    from .therapy import TherapyTracker

THERAPY_HUB_NAME = "Beurer Therapy Hub"
THERAPY_HUB_MANUFACTURER = "Beurer"
THERAPY_HUB_MODEL = "Therapy Aggregation"


def is_hub_entry(entry: ConfigEntry) -> bool:
    """Return True for the Therapy Hub's config entry."""
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_THERAPY_HUB


def hub_device_info() -> dr.DeviceInfo:
    """Return the device info of the Therapy Hub device."""
    return dr.DeviceInfo(
        identifiers={(DOMAIN, THERAPY_HUB_IDENTIFIER)},
        name=THERAPY_HUB_NAME,
        manufacturer=THERAPY_HUB_MANUFACTURER,
        model=THERAPY_HUB_MODEL,
        entry_type=dr.DeviceEntryType.SERVICE,
    )


def async_register_hub_device(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Create the Therapy Hub device, also while no person has sensors yet.

    Passes the fields one by one: unpacking a DeviceInfo is deprecated from
    HA 2026.12 on, and its replacement does not exist in older versions.
    """
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, THERAPY_HUB_IDENTIFIER)},
        name=THERAPY_HUB_NAME,
        manufacturer=THERAPY_HUB_MANUFACTURER,
        model=THERAPY_HUB_MODEL,
        entry_type=dr.DeviceEntryType.SERVICE,
    )


def lamp_entries(hass: HomeAssistant) -> list[BeurerConfigEntry]:
    """Return the config entries of all lamps (without the hub)."""
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if not is_hub_entry(entry)
    ]


def loaded_lamp_entries(hass: HomeAssistant) -> list[BeurerConfigEntry]:
    """Return the config entries of all loaded lamps."""
    return [
        entry
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        if not is_hub_entry(entry)
    ]


def _hub_entry(hass: HomeAssistant) -> ConfigEntry | None:
    return next(
        (e for e in hass.config_entries.async_entries(DOMAIN) if is_hub_entry(e)),
        None,
    )


def async_ensure_hub_entry(hass: HomeAssistant) -> None:
    """Create the hub's config entry if it does not exist yet."""
    if _hub_entry(hass) is not None:
        return
    hass.async_create_task(
        hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_SYSTEM}),
        "beurer_create_therapy_hub",
    )


def async_remove_hub_entry_if_unused(
    hass: HomeAssistant, removed_entry_id: str
) -> None:
    """Remove the hub's config entry once the last lamp is removed."""
    if any(e.entry_id != removed_entry_id for e in lamp_entries(hass)):
        return
    if (hub := _hub_entry(hass)) is not None:
        hass.async_create_task(
            hass.config_entries.async_remove(hub.entry_id),
            "beurer_remove_therapy_hub",
        )


def async_remove_legacy_hub_device(hass: HomeAssistant, lamp_entry_id: str) -> None:
    """Remove the hub device that versions before 1.41 created for every lamp."""
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, lamp_entry_id):
        if (DOMAIN, THERAPY_HUB_IDENTIFIER) in device.identifiers:
            LOGGER.debug("Removing old Therapy Hub device of entry %s", lamp_entry_id)
            dev_reg.async_remove_device(device.id)


def _iter_trackers(hass: HomeAssistant) -> Iterator[TherapyTracker]:
    """Yield the TherapyTracker of each loaded lamp."""
    for entry in loaded_lamp_entries(hass):
        yield entry.runtime_data.instance.therapy_tracker


def today_minutes_for(hass: HomeAssistant, person_id: str) -> float:
    """Return total therapy minutes for person_id today (local calendar day)."""
    since = dt_util.start_of_local_day()
    return sum(t.minutes_since(since, person_id) for t in _iter_trackers(hass))


def week_minutes_for(hass: HomeAssistant, person_id: str) -> float:
    """Return total therapy minutes for person_id this week (Monday, local time)."""
    since = start_of_local_week()
    return sum(t.minutes_since(since, person_id) for t in _iter_trackers(hass))


def daily_goal_minutes(hass: HomeAssistant) -> int:
    """Return the daily goal in effect on the first loaded lamp.

    The goal lives in each lamp's therapy tracker (set by the options or the
    lamp's goal slider); a lamp's options only hold the value it started with.
    """
    for tracker in _iter_trackers(hass):
        return tracker.daily_goal_minutes
    return DEFAULT_THERAPY_GOAL


def goal_progress_for(hass: HomeAssistant, person_id: str, goal_minutes: int) -> int:
    """Return today's goal completion for person_id as an integer percentage (0-100)."""
    if goal_minutes <= 0:
        return 0
    return min(100, int(today_minutes_for(hass, person_id) / goal_minutes * 100))
