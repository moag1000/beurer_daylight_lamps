"""The Therapy Hub as its own config entry, through the real integration.

Since Home Assistant 2026.8 a device belongs to exactly one config entry and
identifiers are only unique within it. These tests set up lamps through the
real integration (see ``setup_lamp``) and check what users see: one hub
device, per-person sensors that survive reloading a lamp, and clean removal.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.beurer_daylight_lamps.const import (
    DOMAIN,
    THERAPY_HUB_IDENTIFIER,
)
from custom_components.beurer_daylight_lamps.therapy import TherapySession
from custom_components.beurer_daylight_lamps.therapy_hub import (
    async_register_hub_device,
    hub_device_info,
    is_hub_entry,
)

HUB = "custom_components.beurer_daylight_lamps.therapy_hub"
MAC_1 = "AA:BB:CC:DD:EE:01"
MAC_2 = "AA:BB:CC:DD:EE:02"
TODAY_ANNA = "sensor.beurer_therapy_hub_anna_light_exposure_today"


def _hub_entries(hass: HomeAssistant) -> list:
    return [e for e in hass.config_entries.async_entries(DOMAIN) if is_hub_entry(e)]


def _hub_devices(hass: HomeAssistant) -> list[dr.DeviceEntry]:
    return [
        device
        for device in dr.async_get(hass).devices
        if (DOMAIN, THERAPY_HUB_IDENTIFIER) in device.identifiers
    ]


def _add_session(entry, person: str, minutes: float) -> None:
    start = datetime.now(UTC) - timedelta(minutes=minutes + 1)
    entry.runtime_data.instance.therapy_tracker.sessions.append(
        TherapySession(
            start_time=start,
            end_time=start + timedelta(minutes=minutes),
            color_temp_kelvin=5300,
            person_id=person,
        )
    )


async def test_one_hub_device_for_several_lamps(
    hass: HomeAssistant, setup_lamp
) -> None:
    """Two lamps share one hub entry and one hub device."""
    await setup_lamp(MAC_1)
    await setup_lamp(MAC_2)
    await hass.async_block_till_done()

    hubs = _hub_entries(hass)
    assert len(hubs) == 1
    assert hubs[0].state is ConfigEntryState.LOADED
    devices = _hub_devices(hass)
    assert len(devices) == 1
    assert devices[0].config_entry_id == hubs[0].entry_id


async def test_person_sensors_sum_all_lamps(hass: HomeAssistant, setup_lamp) -> None:
    """A person's minutes are summed over all lamps, with statistics support."""
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    lamp_1 = await setup_lamp(MAC_1)
    lamp_2 = await setup_lamp(MAC_2)
    await hass.async_block_till_done()
    _add_session(lamp_1, "person.anna", 10)
    _add_session(lamp_2, "person.anna", 5)
    _add_session(lamp_2, "person.ben", 30)

    assert await async_setup_component(hass, "homeassistant", {})
    await hass.services.async_call(
        "homeassistant",
        "update_entity",
        {"entity_id": TODAY_ANNA},
        blocking=True,
    )
    state = hass.states.get(TODAY_ANNA)
    assert float(state.state) == 15.0
    assert state.attributes["device_class"] == "duration"
    assert state.attributes["state_class"] == "total_increasing"
    entity = er.async_get(hass).async_get(TODAY_ANNA)
    assert entity.unique_id == "therapy_today_anna"
    assert entity.config_entry_id == _hub_entries(hass)[0].entry_id


async def test_person_sensors_survive_lamp_reload(
    hass: HomeAssistant, setup_lamp
) -> None:
    """Reloading the first lamp (e.g. after changing options) keeps the sensors."""
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    lamp_1 = await setup_lamp(MAC_1)
    await setup_lamp(MAC_2)
    await hass.async_block_till_done()
    assert hass.states.get(TODAY_ANNA) is not None

    assert await hass.config_entries.async_reload(lamp_1.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get(TODAY_ANNA)
    assert state is not None
    assert state.state != STATE_UNAVAILABLE
    assert len(_hub_devices(hass)) == 1


async def test_person_added_later_gets_sensors(hass: HomeAssistant, setup_lamp) -> None:
    """A person created after setup gets its sensors."""
    await setup_lamp(MAC_1)
    await hass.async_block_till_done()
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await hass.async_block_till_done()
    assert hass.states.get(TODAY_ANNA) is not None


async def test_hub_removed_with_last_lamp(hass: HomeAssistant, setup_lamp) -> None:
    """The hub stays while a lamp is left and goes with the last one."""
    lamp_1 = await setup_lamp(MAC_1)
    lamp_2 = await setup_lamp(MAC_2)
    await hass.async_block_till_done()

    await hass.config_entries.async_remove(lamp_1.entry_id)
    await hass.async_block_till_done()
    assert len(_hub_entries(hass)) == 1

    await hass.config_entries.async_remove(lamp_2.entry_id)
    await hass.async_block_till_done()
    assert _hub_entries(hass) == []
    assert _hub_devices(hass) == []


async def test_migrates_hub_of_older_versions(hass: HomeAssistant, setup_lamp) -> None:
    """The hub device that older versions put on the lamp entry is replaced.

    The per-person sensor keeps its entity id (and so its history): it moves
    to the hub entry by its unchanged unique id.
    """
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    lamp = MockConfigEntry(
        domain=DOMAIN,
        data={"mac": MAC_1, "name": "TL100"},
        unique_id="aa:bb:cc:dd:ee:01",
        title="TL100",
    )
    lamp.add_to_hass(hass)
    old_hub = dr.async_get(hass).async_get_or_create(
        config_entry_id=lamp.entry_id,
        identifiers={(DOMAIN, THERAPY_HUB_IDENTIFIER)},
        name="Beurer Therapy Hub",
    )
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        "therapy_today_anna",
        config_entry=lamp,
        device_id=old_hub.id,
        suggested_object_id="therapy_today_anna",
    )

    await setup_lamp(MAC_1, entry=lamp)
    await hass.async_block_till_done()

    hub_entry = _hub_entries(hass)[0]
    entity = er.async_get(hass).async_get("sensor.therapy_today_anna")
    assert entity is not None
    assert entity.config_entry_id == hub_entry.entry_id
    assert hass.states.get("sensor.therapy_today_anna") is not None
    devices = _hub_devices(hass)
    assert [d.config_entry_id for d in devices] == [hub_entry.entry_id]
    assert entity.device_id == devices[0].id


async def test_person_progress_uses_goal_set_on_lamp(
    hass: HomeAssistant, setup_lamp
) -> None:
    """The hub's goal follows the lamp's goal slider, not the initial options."""
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    lamp = await setup_lamp(MAC_1)
    await hass.async_block_till_done()
    _add_session(lamp, "person.anna", 15)
    ent_reg = er.async_get(hass)
    goal_number = ent_reg.async_get_entity_id(
        "number", DOMAIN, "aa:bb:cc:dd:ee:01_therapy_goal"
    )
    progress = ent_reg.async_get_entity_id("sensor", DOMAIN, "therapy_progress_anna")

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": goal_number, "value": 60},
        blocking=True,
    )
    assert await async_setup_component(hass, "homeassistant", {})
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": progress}, blocking=True
    )

    # 15 of 60 minutes, not 15 of the default 30
    assert hass.states.get(progress).state == "25"


def test_hub_device_and_entities_describe_the_same_device() -> None:
    """The device is registered with separate fields; they must match the sensors'."""
    registry = MagicMock()
    with patch(f"{HUB}.dr.async_get", return_value=registry):
        async_register_hub_device(MagicMock(), MagicMock(entry_id="hub"))
    info = hub_device_info()
    registry.async_get_or_create.assert_called_once_with(
        config_entry_id="hub",
        identifiers=info["identifiers"],
        name=info["name"],
        manufacturer=info["manufacturer"],
        model=info["model"],
        entry_type=info["entry_type"],
    )
