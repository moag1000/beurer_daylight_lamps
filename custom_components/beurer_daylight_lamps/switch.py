"""Switch platform for Beurer Daylight Lamps - Adaptive Lighting & Device Settings."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from homeassistant.components.light.const import ColorMode
from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_OFF, EntityCategory
from homeassistant.core import callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import (
    format_mac,
)
from homeassistant.helpers.restore_state import RestoreEntity

from .config_flow import CONF_ADAPTIVE_LIGHTING_DEFAULT, DEFAULT_ADAPTIVE_LIGHTING
from .const import DOMAIN, LOGGER
from .entity import BeurerEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import BeurerDataUpdateCoordinator
    from .data import BeurerConfigEntry

SWITCH_DESCRIPTIONS = [
    SwitchEntityDescription(
        key="adaptive_lighting",
        translation_key="adaptive_lighting",
    ),
]

# Device hardware switches (discovered from APK reverse engineering)
DEVICE_SWITCH_DESCRIPTIONS = [
    SwitchEntityDescription(
        key="feedback_sound",
        translation_key="feedback_sound",
        entity_category=EntityCategory.CONFIG,
    ),
    SwitchEntityDescription(
        key="fade",
        translation_key="fade",
        entity_category=EntityCategory.CONFIG,
    ),
]

KEEP_CONNECTED_DESCRIPTION = SwitchEntityDescription(
    key="keep_connected",
    translation_key="keep_connected",
    entity_category=EntityCategory.CONFIG,
)


# BLE commands are sent one at a time
PARALLEL_UPDATES = 1

# Adaptive Lighting (HACS) integration
AL_DOMAIN = "adaptive_lighting"
AL_SERVICE_SET_MANUAL_CONTROL = "set_manual_control"


def _remove_stale_switches(
    hass: HomeAssistant, mac: str, descriptions: list[SwitchEntityDescription]
) -> None:
    """Remove switches this lamp no longer offers from the entity registry."""
    registry = er.async_get(hass)
    for desc in descriptions:
        unique_id = f"{format_mac(mac)}_{desc.key}"
        if entity_id := registry.async_get_entity_id("switch", DOMAIN, unique_id):
            registry.async_remove(entity_id)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BeurerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Beurer Daylight Lamp switches from a config entry."""
    LOGGER.debug("Setting up Beurer switch entities")
    coordinator = entry.runtime_data.coordinator
    name = entry.data.get("name", "Beurer Lamp")

    entities: list[SwitchEntity] = []
    if hass.config_entries.async_entries(AL_DOMAIN):
        entities.extend(
            BeurerAdaptiveLightingSwitch(coordinator, name, entry.entry_id, desc)
            for desc in SWITCH_DESCRIPTIONS
        )
    else:
        # Without Adaptive Lighting the switch has nothing to control
        _remove_stale_switches(hass, coordinator.instance.mac, SWITCH_DESCRIPTIONS)
    # Add device hardware switches (feedback sound, fade)
    # Note: WL75 does not support the fade hardware setting
    instance = entry.runtime_data.instance
    for desc in DEVICE_SWITCH_DESCRIPTIONS:
        if desc.key == "fade" and instance.is_wl75:
            continue
        entities.append(BeurerDeviceSwitch(coordinator, name, desc))

    # Wake-up lights report alarms and radio over the link, so they keep it
    if not instance.is_wl:
        entities.append(
            BeurerKeepConnectedSwitch(coordinator, name, KEEP_CONNECTED_DESCRIPTION)
        )

    # Add alarm switches for WL models (WL75 has 2 slots, WL90 has 3 slots)
    if instance.is_wl and instance.wl90 is not None:
        entities.extend(
            BeurerAlarmSwitch(coordinator, name, slot)
            for slot in range(len(instance.wl90.alarms))
        )

    async_add_entities(entities)


class BeurerAdaptiveLightingSwitch(BeurerEntity, SwitchEntity, RestoreEntity):
    """Let the Adaptive Lighting integration (HACS) adjust this lamp, or not.

    Adaptive Lighting must leave the lamp alone while this switch is off, an
    effect plays or a therapy session runs. The switch tells it so with
    ``adaptive_lighting.set_manual_control`` and hands the lamp back when
    none of that applies any more.
    """

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        name: str,
        entry_id: str,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, name)
        self._entry_id = entry_id
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"
        self._is_on: bool = True  # Default: Adaptive Lighting enabled
        # Adaptive Lighting starts without manual control for the lamp
        self._manual_control_sent = False
        # False when Adaptive Lighting already had the lamp on manual control
        # (e.g. the user changed it) before this switch blocked it
        self._release_on_unblock = True

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Change the entity ID in place: nothing here depends on it."""

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added to hass."""
        await super().async_added_to_hass()

        # Restore previous state
        if (last_state := await self.async_get_last_state()) is not None:
            self._is_on = last_state.state == "on"
            LOGGER.debug(
                "Restored Adaptive Lighting state: %s",
                "enabled" if self._is_on else "disabled",
            )
        elif entry := self.hass.config_entries.async_get_entry(self._entry_id):
            # New lamp: start with the default chosen in the options
            self._is_on = bool(
                entry.options.get(
                    CONF_ADAPTIVE_LIGHTING_DEFAULT, DEFAULT_ADAPTIVE_LIGHTING
                )
            )
        await self._async_sync_manual_control()

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return self._instance.available

    @property
    def is_on(self) -> bool:
        """Return True if Adaptive Lighting is enabled."""
        return self._is_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        return {
            "therapy_mode_active": self._instance.therapy_tracker.has_active_session,
            "current_effect": self._instance.effect
            if self._instance.effect != "Off"
            else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable Adaptive Lighting for this lamp."""
        self._is_on = True
        self.async_write_ha_state()
        await self._async_sync_manual_control()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable Adaptive Lighting for this lamp."""
        self._is_on = False
        self.async_write_ha_state()
        await self._async_sync_manual_control()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow effect and therapy changes of the lamp."""
        super()._handle_coordinator_update()
        if self.should_block_adaptive_lighting() != self._manual_control_sent:
            self.hass.async_create_task(self._async_sync_manual_control())

    def _al_has_manual_control(
        self, registry: er.EntityRegistry, light_entity_id: str
    ) -> bool:
        """Return True if an Adaptive Lighting switch has the lamp on manual."""
        for entry in registry.entities.values():
            if entry.platform != AL_DOMAIN or entry.domain != "switch":
                continue
            state = self.hass.states.get(entry.entity_id)
            if state is not None and light_entity_id in (
                state.attributes.get("manual_control") or []
            ):
                return True
        return False

    def should_block_adaptive_lighting(self) -> bool:
        """Return True if Adaptive Lighting must not adjust the lamp now.

        That is when the switch is off, an effect plays (effects should not
        be overridden) or a therapy session runs (it needs steady daylight).
        """
        # The effect only plays in RGB mode; white mode keeps the last one
        effect_playing = (
            self._instance.color_mode != ColorMode.WHITE
            and (self._instance.effect or "Off") != "Off"
        )
        return (
            not self._is_on
            or effect_playing
            or self._instance.therapy_tracker.has_active_session
        )

    async def _async_sync_manual_control(self) -> None:
        """Mark the lamp as manually controlled in Adaptive Lighting, or release it."""
        block = self.should_block_adaptive_lighting()
        if block == self._manual_control_sent:
            return
        if not self.hass.services.has_service(AL_DOMAIN, AL_SERVICE_SET_MANUAL_CONTROL):
            return  # Adaptive Lighting not loaded (yet)
        registry = er.async_get(self.hass)
        light_entity_id = registry.async_get_entity_id(
            "light", DOMAIN, format_mac(self._instance.mac)
        )
        if light_entity_id is None:
            return
        if block:
            self._release_on_unblock = not self._al_has_manual_control(
                registry, light_entity_id
            )
        elif not self._release_on_unblock:
            # Adaptive Lighting's own manual control stays as it was
            self._manual_control_sent = False
            return
        try:
            await self.hass.services.async_call(
                AL_DOMAIN,
                AL_SERVICE_SET_MANUAL_CONTROL,
                {"lights": [light_entity_id], "manual_control": block},
                blocking=True,
            )
        except ServiceValidationError as err:
            # The lamp is not part of any Adaptive Lighting switch
            LOGGER.debug(
                "Adaptive Lighting does not manage %s: %s", light_entity_id, err
            )
        self._manual_control_sent = block
        LOGGER.debug(
            "Adaptive Lighting manual control for %s: %s", light_entity_id, block
        )


class BeurerDeviceSwitch(BeurerEntity, SwitchEntity):
    """Switch for device hardware settings (feedback sound, fade).

    These control actual device firmware settings discovered from
    APK reverse engineering of the Beurer LightUp app.

    - Feedback Sound: Beep/sound when pressing physical buttons
    - Fade: Smooth brightness transitions instead of instant changes
    """

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        name: str,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize the device switch."""
        super().__init__(coordinator, name)
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return self._instance.available

    @property
    def is_on(self) -> bool | None:
        """Return True if the device setting is enabled."""
        if self.entity_description.key == "feedback_sound":
            return self._instance.feedback_enabled
        if self.entity_description.key == "fade":
            return self._instance.fade_enabled
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the device setting."""
        if self.entity_description.key == "feedback_sound":
            await self._instance.set_feedback(True)
        elif self.entity_description.key == "fade":
            await self._instance.set_fade(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the device setting."""
        if self.entity_description.key == "feedback_sound":
            await self._instance.set_feedback(False)
        elif self.entity_description.key == "fade":
            await self._instance.set_fade(False)


class BeurerAlarmSwitch(BeurerEntity, SwitchEntity):
    """Switch for enabling or disabling an alarm slot on WL75/WL90 lamps."""

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        name: str,
        slot: int,
    ) -> None:
        """Initialize the alarm switch."""
        super().__init__(coordinator, name)
        self._slot = slot
        self._attr_translation_key = f"alarm_{slot + 1}"
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_alarm_{slot + 1}"

    @property
    def _alarm(self) -> Any:
        """Return the AlarmItem for this slot."""
        if self._instance.wl90 and self._slot < len(self._instance.wl90.alarms):
            return self._instance.wl90.alarms[self._slot]
        return None

    @property
    def available(self) -> bool:
        """Return True if entity is available and alarm slot exists."""
        return self._instance.available and self._alarm is not None

    @property
    def is_on(self) -> bool:
        """Return True if the alarm is enabled."""
        alarm = self._alarm
        return bool(alarm.enabled) if alarm else False

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable this alarm on the device."""
        alarm = self._alarm
        if not alarm or not self._instance.wl90:
            return
        # sync_alarm stores the alarm only once the lamp received it
        await self._instance.wl90.sync_alarm(self._slot, replace(alarm, enabled=True))
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable this alarm on the device."""
        alarm = self._alarm
        if not alarm or not self._instance.wl90:
            return
        await self._instance.wl90.sync_alarm(self._slot, replace(alarm, enabled=False))
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return alarm details (time, days, tone, volume, snooze, sunrise)."""
        alarm = self._alarm
        if not alarm:
            return {}
        return {
            "slot": self._slot,
            "time": f"{alarm.hour:02d}:{alarm.minute:02d}",
            "days": alarm.days_list,
            "tone": alarm.tone,
            "volume": alarm.volume,
            "snooze_minutes": alarm.snooze_minutes,
            "sunrise_enabled": alarm.sunrise_enabled,
            "sunrise_time": alarm.sunrise_time,
            "sunrise_brightness": alarm.sunrise_brightness,
        }


class BeurerKeepConnectedSwitch(BeurerEntity, SwitchEntity, RestoreEntity):
    """Hold the Bluetooth link while the lamp is dark, or release it.

    A TL100 glows faintly while a Bluetooth client is connected, also with the
    light off. With this switch off, the link of a dark lamp is dropped and
    commands connect on demand; the lamp's own power button is then not
    noticed until the next command.
    """

    def __init__(
        self,
        coordinator: BeurerDataUpdateCoordinator,
        name: str,
        description: SwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, name)
        self.entity_description = description
        self._attr_unique_id = f"{format_mac(self._instance.mac)}_{description.key}"

    async def async_added_to_hass(self) -> None:
        """Restore the setting."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state == STATE_OFF:
            await self._instance.set_keep_connected(False)

    @property
    def available(self) -> bool:
        """Return True: a setting of the integration, usable without a link."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True if the link is held while the lamp is dark."""
        return self._instance.keep_connected

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Connect now and keep the link."""
        await self._instance.set_keep_connected(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Release the link whenever the lamp is dark."""
        await self._instance.set_keep_connected(False)
        self.async_write_ha_state()
