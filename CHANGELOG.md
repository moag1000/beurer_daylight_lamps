# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.42.0] - 2027-01-02

### Added

- **"Keep connected" switch** (daylight lamps without alarm and radio, on by default): a TL100 glows faintly while anything is connected to it over Bluetooth, even when it is off. With the switch off, the connection to a dark lamp is released after 10 seconds and the lamp is completely dark. Commands connect on demand, which takes a few seconds, and the connection stays while the lamp is lit. While it is released, Home Assistant does not notice the lamp's own power button. Idea and first version by @mike-vention.

### Fixed

- **Lamp shown as on after it was switched off with its own button**: the lamp reports the button, but the integration ignored it, and the light stayed on in Home Assistant for hours or days. On and off at the lamp now show up at once. Switching it off at the lamp also ends a running fade, sunrise, sunset or therapy session, which otherwise kept sending commands to it. Found by @mike-vention.
- **Light turned *unknown* for a few seconds whenever the Bluetooth connection dropped**: radio links drop now and then, often without anyone noticing, and the integration reconnects by itself. The light now keeps its last state for up to a minute and only then becomes *unknown*. Automations that trigger on a state change no longer see these gaps.
- **Reconnections were never counted**: *Reconnection count* stayed at 0 and the repair notice about a lamp that keeps losing its connection (6 times within an hour) could never appear. If it appears after this update, the problem is not new, it just was not reported.
- **Last BLE notification** showed `0a` half of the time, the cut-off end of a longer message. It now keeps the last complete message, which also halves the entries this sensor adds to the database.
- **Lamp freezes when packets follow each other too quickly**: at least 1 second now passes between any two packets, no matter whether they belong to one command (mode switch, color, brightness, status), to several commands or to the connection setup, and also when a lost packet is sent again. Before it was 0.1 s, so every brightness step sent three packets within half a second. A command that switches the mode now takes a few seconds to complete.
- **Transitions send far fewer packets**: a fade makes at most one step per second, asks the lamp for its state only at the end, and follows the clock, so it ends on time.
- **Turning off** sends the packet for the lit mode first, so the lamp goes dark at once.
- **Lamp shown as on although it is dark**: the lamp's short "off" status was dropped as a heartbeat since 1.9.5 (a single one had been seen from a lit lamp). Two in a row now turn the light off in Home Assistant.
- **Lamp shown as on for days although it no longer answers**: if the lamp accepts commands but leaves several status requests unanswered, its state is now *unknown* instead of the last assumed one, and a warning suggests to unplug it. The next command then switches the mode again.
- **Lamp stays unavailable after a Home Assistant restart**: Home Assistant reports a Bluetooth advertisement only when it changes, and the lamp always sends the same one. If a Shelly heard it before the Bluetooth proxy did, the integration was never told that the lamp is in range and stayed disconnected, for days, until *Reconnect* was pressed. While the lamp is unavailable, the integration now checks every 60 seconds whether an adapter or proxy that can connect sees it.
- **German entity names**: *Helligkeit Weiß*, *Helligkeit Farbe*, *Tägliches Lichtziel*, *Signalstärke* and *Sanfter Übergang* are written with umlauts, and the alarm switches are called *Wecker 1-3* like their time entities. Only the displayed names change, entity IDs stay the same.

### Documentation

- README (English and German) checked against the code: missing entities (*Therapy user* select, *Last BLE notification*, the Therapy Hub's per-person sensors), the *Set therapy user* and *Send raw command* actions, reconfigure, the real sunrise profile values and what a simulation does when the connection drops.
- CONTRIBUTING, PROTOCOL and the ESPHome guide: current action syntax (`action:` with a target instead of `device_id` in `data`), Python 3.14, lint and mypy, only sensors that exist, no outdated timer notes. SECURITY lists 1.42.x as supported.

## [1.41.1] - 2026-12-17

### Fixed

- **Sunrise or sunset kept running after a reload**: reloading a lamp (for example after renaming it or changing its options) did not stop a running simulation. It kept sending for up to an hour from the old connection and reconnected next to the new one, which could take a second Bluetooth slot. Unloading a lamp now stops the simulation, and nothing reconnects afterwards.
- **Therapy Hub progress used the wrong daily goal**: the per-person *goal progress* sensors took the goal from the first lamp's options, not from the lamp's *daily goal* slider. After changing the slider (or without ever opening the options, then 30 minutes) the percentage was wrong. It now uses the goal in effect on the lamp.
- **Empty "Bluetooth adapter at capacity" repair dialog**: the dialog opened by *Fix* showed no lamp address and no Bluetooth paths. It now shows both.
- **Set alarm reported success for alarms it did not set**: an unknown day name (for example `Mo,Di` instead of `Mon,Tue`) was silently dropped, so the alarm was stored for fewer days or none, and alarm slot 2 on a WL75 only wrote a warning to the log. Both now fail with a clear message. A daylight lamp in the target (for example a whole area) is still skipped without an error.
- **Renaming a lamp could fail with "cannot connect"**: reconfigure ran the full connection test (the lamp blinks) while the integration itself held the lamp's connection. Renaming now just saves the new name and reloads the lamp. The lamp no longer blinks when you rename it.
- **Manual MAC address without colons**: `AABBCCDDEEFF` or `AA-BB-CC-DD-EE-FF` were accepted but never found the lamp. They are now converted to `AA:BB:CC:DD:EE:FF`.
- The *weak signal* and *frequent reconnects* repairs no longer suggest a Shelly proxy: Shelly proxies only scan passively and cannot connect to the lamp.
- **"Bluetooth adapter at capacity" although the lamp was just off**: when no Bluetooth adapter or proxy that can connect sees the lamp (switched off or out of range), Home Assistant reports the same error as for an adapter without free slots. The integration then logged an error and opened the repair, although free slots would not have helped. It now logs *not in range or not advertising* and opens no repair.
- **Deprecation warning for the Therapy Hub device** (HA 2026.12+): the hub device was registered in a way that stops working in HA 2027.12. No change to the device.

## [1.41.0] - 2026-12-13

### Breaking

- **Minimum Home Assistant 2026.10.0**: the Assist tools now use HA's `ToolResult`, which exists since 2026.10. On HA 2026.9, stay on v1.40.0.

### Fixed

- **Deprecation warning on every Assist tool call** (HA 2026.10+): the sunrise, sunset, stop and therapy status tools return a `ToolResult` (the old dict return stops working in HA 2027.11). They also declare a title and annotations, so assistants know the status tool only reads and none of the tools reach outside Home Assistant.
- **Sunrise, sunset and stop stopped at the first unreachable lamp**: with several lamps as target, the lamps after a failing one got nothing. All actions now run on every targeted lamp and then report the failure.
- **Therapy Hub with several lamps** (HA 2026.8+): since devices belong to a single config entry, every lamp created its own *Beurer Therapy Hub* device, and the per-person sensors disappeared until the next restart when the first lamp was reloaded (e.g. after changing its options). The hub is now an entry of its own, created with the first lamp and removed with the last one. It owns the hub device and the per-person sensors. The extra hub devices are removed on update; the per-person sensors keep their entity ids and history. They now have translated names with the person's name and the *duration* device class.
- **Deleting the lamp's device is refused**: the device page offered to delete the active lamp, which came back on the next reload without the user's device settings. Only devices the entry no longer uses (for example an old Therapy Hub device) can be deleted now.

### Changed

- **Actions are entity actions of the light platform**: Home Assistant now resolves the target (lamp, device, area, label) and calls each lamp, as for its own actions. An unavailable lamp (not seen by any Bluetooth adapter) is skipped with a warning in the log, like `light.turn_on` does, instead of failing with a connection error. *Set therapy user* errors are translated.
- **`send_raw_command` is admin-only**: it sends arbitrary bytes to the lamp, so only Home Assistant administrators may call it (automations and scripts keep working). All other actions stay available to every user.
- **Connection path chosen by Home Assistant only**: the integration's own adapter selection (Shelly detection by name, adapter cooldowns, fallback to non-connectable devices) is removed. It had no effect: Home Assistant's Bluetooth client picks the adapter or proxy itself (signal, free slots, recent failures) and only uses the lamp's address. Logs no longer name an adapter that was not used. The README no longer lists Shelly proxies as supported: they only scan passively and cannot connect.
- **Connection problems explain the Bluetooth paths**: failed connections log, the diagnostics download shows and the *Bluetooth adapter at capacity* repair names which scanners see the lamp, whether they can connect, their free slots and recent failures (from Home Assistant's Bluetooth stack). An issue then shows at a glance whether only a Shelly sees the lamp or a proxy has no free slot.
- **Adding a lamp finds rarely advertising lamps**: when no lamp is in Home Assistant's Bluetooth history, the setup asks all scanners for a short active scan before falling back to entering the MAC address. A lamp seen only by a passive scanner is now labelled *not connectable* instead of *via Proxy*.
- The identify button uses Home Assistant's *identify* device class, and renaming an entity ID changes it in place from HA 2026.11 on (a running fade is no longer interrupted). Repair issues look up the lamp's name with the device-registry lookup that replaces the deprecated one.
- All lamp entities share one base entity (`entity.py`) instead of 22 copies of the device description. No change for users: same device, same entity IDs.
- Reconfigure finishes through Home Assistant's `async_update_and_abort`, so its success message comes from Home Assistant's own translations; the entry's update listener reloads the lamp when its name changed, and applies a new daily goal without a reload as before. Two abort texts that duplicated HA's (or were unused) are removed.

### Removed

- The *device not found* repair flow: no version creates this issue anymore. A leftover issue is deleted when the lamp is set up.
- The reauthentication step: nothing ever started it (Bluetooth lamps have no credentials), so it was unreachable. The quality scale marks the rule as exempt.

## [1.40.0] - 2026-11-24

Thanks to @n-st for reporting #18 and to @rickkdotnet for reporting #17 with a precise analysis of the cause.

### Fixed

- **Actions failed with "not a valid option at 'entity_id'"** (#18): every action with a target (`set_timer`, `apply_preset`, `start_sunrise`, `start_sunset`, `stop_simulation`, `set_alarm`, `sync_time`, `send_raw_command`) was rejected by Home Assistant since v1.21.0, also the README examples and the Assist tools for sunrise/sunset. The actions now accept a lamp, device or area as target, as in any other integration. A call without a target is rejected with a clear error instead of doing nothing.
- **Therapy minutes stayed at 0 with native white light** (#17): daylight on the native white LEDs (e.g. TL100, WL75 white light, the *Start light therapy* button) now counts. Before, only white from the RGB channel was tracked, and the RGB channel's "off" status even ended a running white session.
- **Therapy minutes were lost or overcounted**: dimming below 80 % or changing the color during a session no longer discards the minutes already collected; the session ends and keeps them. The session now also ends when the lamp's timer turns it off and when it is turned off from Home Assistant. While the Bluetooth connection is lost, the session pauses: if the lamp is back within 5 minutes and still shines daylight, it simply continues (the gap is not counted); otherwise it ends at the moment the connection was lost. So minutes no longer keep counting while the lamp is off or unreachable, and short dropouts do not split a session. RGB effects no longer count as therapy light.
- **WL75 white brightness**: the mood light status no longer overwrites the white light brightness.
- **Wrong integration version in diagnostics and device info**: they showed 1.38.0 since v1.38.0; a test now keeps it in line with the manifest.
- **Per-person therapy minutes used the UTC day**: *today* and *this week* of the per-person sensors now start at local midnight / Monday, like the lamp's own counters since 1.38.0.
- **Failed commands looked successful**: when a command did not reach the lamp (out of range, link lost), actions, switches and numbers reported success and the entity showed the new state. They now show an error naming the lamp, and the state only changes once the lamp received the command. An action targeting several lamps still runs on all of them and names the ones that failed.
- **Sunrise/sunset did not retry**: a lost step was meant to be repeated, but the retry never triggered. It now retries, and *sunrise finished* is no longer fired for a sunrise that was stopped or could not reach the lamp.
- **Commands could interleave**: alarm, radio, speaker, timer, time sync and settings commands were not serialized with the light commands, so a packet could land in the middle of a mode switch.
- **Alarm switch**: no longer shows an alarm as on (or off) when the lamp never received it.
- **Feedback sound / fade switches reset the clock display**: changing either setting before the lamp had reported its settings wrote default display, date and time formats to the lamp. The settings are now read first; if the lamp does not answer, nothing is written.
- **Missing names**: the FM radio, Bluetooth speaker, both volume controls and three connection sensors had no name, and the *Set alarm* action had no description in the UI (the English and German translations were incomplete).
- **Malformed notifications**: a cut-off or corrupted notification is ignored instead of setting wrong state (a short RGB status raised an error).
- **Slower startup with an unreachable lamp**: adding the light entity no longer waits for a Bluetooth connection.
- **The config flow's connection test** fails right away when the lamp cannot be reached, instead of waiting for a second connect attempt.

### Changed

- **The *Adaptive Lighting* switch now does something**: it only appears when the [Adaptive Lighting](https://github.com/basnijholt/adaptive-lighting) integration is installed (an existing switch is removed otherwise). While it is off, while a therapy session runs or while an effect plays, the lamp is marked as manually controlled in Adaptive Lighting (`adaptive_lighting.set_manual_control`), so it does not change the daylight; afterwards Adaptive Lighting takes the lamp back. If Adaptive Lighting had already put the lamp on manual control itself (because you changed it by hand), that stays as it was. Before, the switch had no effect at all. If you install Adaptive Lighting later, reload the lamp (or restart Home Assistant) to get the switch.
- **The lamp now becomes unavailable when Home Assistant no longer sees it** (no connection and no Bluetooth advertisements for a few minutes), and available again as soon as it advertises. Since 1.33.0 it stayed available forever after the first connection, so commands to a lamp that was gone failed slowly and automations could not tell.
- The *Fade* switch is now named *Fade transitions* in English, as in the source strings.

## [1.39.1] - 2026-11-17

### Fixed

- **Device triggers in automations**: the device triggers (*turned on/off*, *therapy goal reached*, *connection lost/restored*) failed validation when used in an automation, because the trigger schema did not accept the entity. They work now.
- **Connection watchdog**: restarting the watchdog no longer loses track of the new watchdog task, so it can always be stopped on disconnect or unload.
- **WL75 sunrise/sunset**: each simulation step now updates the light entity in Home Assistant, as it already did on TL lamps.

### Changed

- Test coverage raised from 74 % to 97 % (1008 tests), which completes the Silver rule *test-coverage* of the quality scale.

## [1.39.0] - 2026-11-10

### Added

- **Sunrise/sunset progress sensor**: shows how far a running simulation is (0–100 %) and whether a sunrise or sunset is running, e.g. for a dashboard bar.
- **Repair notice for a weak or unstable Bluetooth link**: Home Assistant shows a warning under *Settings → System → Repairs* when the lamp's signal stays at -85 dBm or weaker for 10 minutes, or when it reconnects 6 times within an hour, with tips (move it closer, add a Bluetooth proxy, close the LightUp app). The notice disappears on its own once the link is stable again.

## [1.38.0] - 2026-11-10

> **⚠️ Requires Home Assistant 2026.9.0 or newer (Python 3.14).** HACS hides this update on older installs. On HA 2025.12 – 2026.8, stay on **v1.37.0**: it has the same fixes and WL75 support.

### Added

- **Sunrise / sunset at the push of a button**: buttons *Start sunrise*, *Start sunset* and *Stop sunrise/sunset*, with the settings *Sunrise profile*, *Sunrise duration* and *Sunset duration* (kept across restarts). No service call or YAML needed.
- **Start light therapy**: one button switches to full daylight (native white) and turns the lamp off once today's goal is reached; if the goal is already reached, the session lasts one full goal. Changing the light (off, color, effect, dimming below 80 %) ends the session without turning the lamp off. A new lamp event and trigger *Light therapy session finished* fire at the end.
- **Lamp event entity**: reports *timer finished*, *timer cancelled*, *sleep timer finished* (WL75/WL90 radio/music) and *sunrise/sunset finished*.
- **Alarm time entities** (WL75/WL90): set the wake-up time of each alarm slot directly from the dashboard.
- **Integration triggers and conditions** (HA 2026.9 automation editor): lamp timer/sleep timer finished, timer cancelled, sunrise/sunset finished, daily therapy goal reached; conditions *goal reached* and *lamp is connected*.
- **Brand images in the integration** (`brand/`, HA 2026.3+, now required by HACS/Marketplace): the Beurer icon and logo from the home-assistant/brands repository ship with the integration.
- **Therapy minutes survive restarts**: the therapy history (last 7 days) and the daily goal are saved per lamp and restored after a Home Assistant restart or update; a session running at shutdown keeps its minutes. The data is deleted when the lamp is removed.
- **Transitions**: `light.turn_on` / `light.turn_off` with `transition` now fade the brightness in steps (the lamp has no timed fade itself); before, the transition was ignored. A new command stops a running fade; after a fade-out the next plain turn-on restores the previous brightness.
- **ZIP releases for HACS**: every release gets `beurer_daylight_lamps.zip` (built by GitHub Actions); with `zip_release` in `hacs.json`, HACS / the Marketplace downloads only the integration.
- **German README** (`README.de.md`).
- **Blueprint *Morning Light Therapy***: optional *End at Daily Goal* input ends the session as soon as the daily light goal is reached.
- **Assist/LLM tools**: start sunrise or sunset, stop a simulation and read the therapy status by voice, for lamps exposed to Assist.

### Changed

- **Options now take effect**: the daily goal from the options is applied to the lamp (it was only used by the per-person sensors), and *Enable Adaptive Lighting by default* sets the switch for a newly added lamp. The *Update interval* option was removed: it was never used, polling is adaptive (30 s on / 5 min off / 15 min unavailable).
- **Services are registered at integration setup** (`async_setup`), so they exist even when no lamp is loaded yet.
- **`PARALLEL_UPDATES`** is set on every platform.
- **Quality scale file** uses Home Assistant's official rule names and reflects the current state (e.g. test coverage 72 %, not 86 %).
- **Blueprints use the current automation syntax** (`triggers:`/`conditions:`/`actions:`, `action:` instead of `service:`), and a test now validates every blueprint against Home Assistant. *Morning Light Therapy* needs HA 2026.9, the others 2024.10.
- **Minimum Home Assistant 2026.9.0 / Python 3.14**: validation uses `probatio` (HA's voluptuous replacement since 2026.9) instead of `voluptuous`, repair flows return `RepairsFlowResult`. Users on HA 2025.12 – 2026.8 can stay on v1.37.0.
- **Icons moved to `icons.json`**: entity icons are no longer set in code (HA icon translations). The *Daily goal reached* binary sensor now shows its on/off icons, alarm switches show `alarm`/`alarm-off` from `icons.json`, and every service has an icon.
- **CI on Python 3.14**: tests run against current HA and against the minimum HA 2026.9.0; mypy checks against current HA.

### Fixed

- **"Today" started at UTC midnight**: therapy minutes for *today* and *this week* now use the local day (Home Assistant's time zone), so in Germany the counter no longer resets at 01:00/02:00 and sessions after midnight count for the new day.

## [1.37.0] - 2026-11-09

Thanks to @mike-vention for the fixes (closes #6, #7, #8) and to @BigDi for WL75 support (#9).

### Added

- **WL75 Wake-up Light support**: the WL75 speaks its own BLE protocol (short `FE EF` framing, separate white light and mood light channels). Light, effects (scenes), timers, FM radio, settings and 2 alarm slots are supported; the Bluetooth speaker and the fade setting are hidden because the WL75 has neither. Also matches the `WL 75` / `WL 90` pairing names.
- **Alarm switches** for WL75 (2 slots) and WL90 (3 slots), with the alarm details as attributes.
- **`sync_time` service** and a **Last time sync** diagnostic sensor; the clock is now synced in Home Assistant's local time on connect and once a day.

### Changed

- **Native white is reported as color temperature**: in native white the light reports `COLOR_TEMP` (the requested Kelvin, or 5300 K) instead of `WHITE`, so the color temperature controls stay usable. `white:` keeps working.
- **Lint**: `CPY001` is ignored and the code passes `ruff check .` / `ruff format --check .` with current ruff.

### Fixed

- **Emulated color temperature was reported without Kelvin**: `color_temp_kelvin` checked the instance mode, which is only ever WHITE or RGB, so it always returned `None`; scenes saved in that state did nothing. The entity now reports COLOR_TEMP (with Kelvin) only while the lamp still shows the RGB that emulates it, without an effect; any change made elsewhere (select, number, preset, remote, restored state) is reported as RGB instead of a stale COLOR_TEMP.
- **`effect: Off` in native white lit the RGB LEDs**: both the light entity and `set_effect` (select) no longer switch to RGB to stop an effect that is not running.
- **Effect sent together with a color was lost**: a scene captured during an effect (effect + rgb_color) now applies the effect after the color.
- **`apply_preset` used RGB for daylight**: presets at or above 5000 K use the native white LEDs like `light.turn_on`; RGB presets set color and brightness in one call (which also clears a running effect). `WHITE_MODE_THRESHOLD_KELVIN` moved to `const.py`.
- **A packet lost to a dead link was not resent**: when a write times out or fails with a link error, `_send_packet` reconnects and sends it once more (e.g. turn_off's OFF WHITE no longer gets lost, leaving the light on). Link errors are logged as warnings.
- **Watchdog cancelled itself inside `disconnect()`**: the disconnect was aborted half-way, leaving a dead link marked connected.
- **Unload left a reconnecting instance behind**: `async_unload_entry` calls the new `shutdown()`; no reconnect is scheduled afterwards, so a reload no longer leaks a proxy slot.
- **Connected lamp marked unavailable when advertisements stopped**: `mark_unavailable` is ignored while connected.
- **Light showed "unknown" during every reconnect**: a disconnect keeps the last known on/off state (`assumed_state` marks it stale) instead of clearing it.
- **Mode-switch filter could drop the only real status**: if a notification was filtered during a mode switch, the command requests status once more afterwards.
- **Commands in the current mode did not refresh the entity**: `set_effect`, `set_color`, `set_color_with_brightness(_fast)`, `set_color_brightness`, `set_white`, `set_timer` and `cancel_timer` stored the new state optimistically without a push, and the confirming status was not a change. Effect, color, brightness and timer changes without a mode switch (also from the number/select entities and sunrise/sunset steps) showed up only at the next poll. Same root cause as the `turn_off` fix in 1.36.5.
- **Next poll scheduled with the old interval**: the coordinator now adjusts the polling interval before `async_set_updated_data`, so after off -> on the next refresh comes in 30 s, not 300 s.
- **Commands interleaved**: command methods now run under a per-device re-entrant lock. A second command (another entity, an automation, a poll) no longer slips between the packets of the isolated mode switch or clears the other command's mode-switch filter.
- **Concurrent `connect()` opened a second connection**: `connect()` is serialized, so a command or poll during a reconnect no longer leaves an orphaned client holding a proxy slot.
- **A stale client's disconnect tore down the live connection**: `_on_disconnect` ignores clients that are no longer current.
- **White started at 99 % after off or RGB**: a white "off" status keeps the last white brightness instead of resetting it to `None`, so `color_temp_kelvin >= 5000` without brightness resumes the previous level.
- **`turn_off` left the entity "on" until the next poll**: `turn_off` set the off state optimistically without refreshing the entity, so the lamp's off notification no longer looked like a change and was not pushed to HA. The entity stayed "on" for up to 30 s (adaptive polling) and a toggle sent another `turn_off` instead of `turn_on`. `turn_off` now refreshes the entity immediately.
- **`light.turn_on` with `white:` was ignored** (#6): `ATTR_WHITE` is now handled and switches to native white at the given intensity.
- **Brightness-only `turn_on` after native white lit the RGB LEDs** (#7): `_handle_brightness_only` now checks native white mode first, so a colour temperature >= 5000 K followed by a brightness change stays white.
- **HA brightness 1-2 was sent as 0 %** (#8): new `ha_brightness_to_percent()` rounds and keeps any non-zero brightness at least 1 %. Used by `set_color_with_brightness`, `set_color_with_brightness_fast`, `set_color_brightness` and `set_white`.

## [1.36.4] - 2026-05-21

### Fixed

- **Firmware crash on white↔RGB mode switch**: BLE mode-switch packets are now isolated from any follow-up brightness/color/effect commands. New helper `_switch_to_mode()` sends `CMD_MODE`, waits, queries `CMD_STATUS` for confirmation, then waits the new `MODE_SWITCH_SETTLE_DELAY` (1.0 s) before the caller emits further packets. Chained command bursts after `CMD_MODE` previously froze the lamp firmware and required a power-cycle.
- Refactored `set_color`, `set_color_with_brightness`, `set_color_with_brightness_fast`, `set_color_brightness`, `set_white`, `set_effect`, and `turn_on` to route every mode change through the new helper.
- Made week-based tests in `test_therapy_hub.py` independent of the current weekday so they no longer fail when run on Mon–Wed.

## [1.36.3] - 2026-05-17

### Fixed

- Match HA's `async_track_state_added_domain` callback signature in `sensor._make_person_listener` (`Callable[[Event[EventStateChangedData]], Any]`). Resolves mypy error on CI.

## [1.36.2] - 2026-05-17

### Fixed

- Fix CI mypy errors and test_init regression from v1.36.x (`therapy_hub.get_or_create_hub` cast, `sensor._make_person_listener` type annotation, `therapy_hub.ensure_device` tolerates unknown config entries in test mocks).

## [1.36.1] - 2026-05-17

### Fixed

- Fix CI lint errors and JSON syntax issues from v1.36.0 release.

## [1.36.0] - 2026-05-17

### Added

- **Per-person therapy attribution**: a select entity per lamp lets the active person be chosen from configured HA person entities.
- **Beurer Therapy Hub virtual device**: aggregated per-person sensors (therapy today, therapy week, therapy progress) grouped under a shared virtual device.
- **Service `beurer_daylight_lamps.set_therapy_user`**: set the active person from automations or scripts without opening the UI.
- **Event `beurer_daylight_lamps_therapy_session`**: fired on every session end with full payload: `entry_id`, `lamp_name`, `light_entity_id`, `person_id`, `start_time` (ISO), `end_time` (ISO), `duration_minutes`, `color_temp_kelvin`, `brightness_pct`.
- **Options-flow field `default_therapy_user`**: per-entry default attribution used when no person is selected on the lamp select entity.

### Notes

- All existing per-lamp therapy sensors (`therapy_today`, `therapy_week`, `therapy_progress`) continue to work unchanged.
- Sessions started before this version stay unattributed (`person_id=None`).

## [1.35.4] - 2026-05-11

### Fixed

- **Watchdog tore down healthy connections after a quiet stretch**: with a Beurer lamp connected through certain ESPHome Bluetooth proxy / firmware combinations, GATT notifications can stay silent even though commands are being delivered correctly. The watchdog only updated `_last_seen` from notifications, so a long off-period followed by the user turning the lamp on triggered `Watchdog: Connection … appears stale (300s without data while light on), forcing reconnect` within milliseconds of the on-transition — disconnecting the freshly-working link.
- A successful GATT write now also bumps `_last_seen`. The link is provably alive whenever a `write_gatt_char` returns without error, so a healthy reconnect cycle is no longer triggered just because the peripheral does not push notifications.

## [1.35.3] - 2026-05-06

### Fixed

- **Root cause for transient ESPHome GATT-subscribe failures**: when Home Assistant connected to a Beurer lamp and the integration immediately called `start_notify`, the lamp firmware sometimes aborted the BLE link mid-handshake (`Peripheral … changed connection status while waiting for BluetoothGATTNotifyResponse`). The Beurer firmware needs a short stabilization window after the BLE link comes up before it can handle GATT operations - the official LightUp app pauses ~300-500 ms in the same place.
- Wait `POST_CONNECT_SETTLE` (0.4 s) between the GATT connect and the first `start_notify`.
- Retry `start_notify` once after another `POST_CONNECT_SETTLE` if the lamp still aborts the subscribe with the known transient error pattern. Other `BleakError`s from `start_notify` continue to bubble up unchanged.

## [1.35.2] - 2026-05-06

### Fixed

- **Noisy log alerts for transient ESPHome proxy hiccups**: connection attempts that failed with the well-known ESPHome / aioesphomeapi messages "Peripheral changed connection status while waiting for BluetoothGATTNotifyResponse" / "BluetoothGATTErrorResponse: Unknown error (0)" are now logged at WARNING instead of ERROR. The auto-reconnect path already recovers from these — keeping them at ERROR triggered an HA UI alert popup for an event that resolves itself within a second.
- **Removed duplicate "Could not connect to … for update" warning**: `BeurerInstance.update()` no longer emits its own warning when `connect()` already failed. The original failure is logged once with the correct level inside `connect()`; the second warning only doubled the alert noise.

## [1.35.1] - 2026-05-06

### Fixed

- **Watchdog false-positive after reconnect**: `BeurerInstance` did not reset `_last_seen` when a new BLE connection was established, so the very first watchdog tick after a reconnect compared against a timestamp that could be hours old. The connection was then disconnected immediately and reconnected in a loop, producing repeated `Connection to … appears stale (26813s without data), forcing reconnect` warnings.
- **Watchdog runs only when light is on**: a powered-off lamp legitimately stops sending notifications and (on TL100) may stop advertising, so the 5-minute silence threshold treated normal off-states as a fault. The stale check is now skipped when `is_on` is not `True`. The reconnect path remains active when the light is on and silent, which is when an actual stuck connection matters.

## [1.35.0] - 2026-05-04

### Added

- **Differentiated Bluetooth error handling**: `BeurerInstance.connect()` now distinguishes the four `bleak-retry-connector` 4.x exception subtypes (`BleakNotFoundError`, `BleakOutOfConnectionSlotsError`, `BleakAbortedError`, `BleakConnectionError`) and logs each with a context-specific message.
- **New repair issue `adapter_full`**: When the BLE adapter reports it is out of connection slots (typical Linux/BlueZ situation when too many BLE peripherals are bound to one adapter), Home Assistant now surfaces an actionable repair card explaining the cause and suggesting a fix (reduce concurrent BLE devices, add a Bluetooth proxy, or restart the BT host). Translations available in English and German.

### Why

Both improvements use the same `bleak-retry-connector >= 4.0` baseline that v1.34 already requires, so there is no further dependency change. They turn previously opaque "BleakError: …" log lines into specific, user-actionable signals — particularly valuable for users running on Linux where the BlueZ slot cap silently breaks reconnects.

### Notes

- No breaking changes. Existing repair flows (`device_not_found`, `initialization_failed`) are unchanged.
- The Home Assistant analytics distribution as of 2026-05-04 shows ~81% of installations on HA 2025.12 or newer (our minimum) and ~77% on HA 2026.x, so the modern bleak-retry-connector exceptions are universally available across the supported user base.

## [1.34.0] - 2026-05-03

### Changed

- **Modernization release**: Toolchain, dependencies and CI pipelines aligned with current Home Assistant requirements.

### Breaking

- **Minimum Home Assistant version raised to `2025.12.0`** (was `2024.1.0`). Aligns with the December 2025 HA release that ships modern Bluetooth stack improvements, the stable `config_entry` coordinator API, and Python 3.13.2 baseline. Users on older HA can remain on v1.33.0.
- **Minimum Python version raised to `3.13`** (was `3.12`). HA Core 2025.2+ already requires 3.13; HA master (2026.5+) requires 3.14.

### Added

- **Python 3.14 forward-compat**: integration code is verified against Python 3.14 locally; CI matrix will add 3.14 once HA stable requires it (master only as of 2026-05).
- **Coordinator `config_entry` parameter**: `BeurerDataUpdateCoordinator` now accepts and forwards `config_entry` to `DataUpdateCoordinator` as recommended by HA 2025.5+ (avoids the `ContextVar` lookup deprecated in HA 2026.8 for core integrations).

### Updated

- **Manifest requirement**: `bleak-retry-connector>=4.0.0` (was `>=3.0.0`) — matches the version shipped by HA 2026.x.
- **Test dependencies** (`requirements_test.txt`):
  - `pytest>=9.0.0` (was `>=7.0.0`)
  - `pytest-asyncio>=1.3.0` (was `>=0.21.0`)
  - `pytest-cov>=7.0.0` (was `>=4.0.0`) — matches the exact pin in `pytest-homeassistant-custom-component`
  - `pytest-homeassistant-custom-component>=0.13.316` (was `>=0.13.0`)
  - `bleak>=2.0.0` (was `>=0.20.0`) — matches HA 2026.x pin
- **GitHub Actions**:
  - `actions/checkout@v4` → `@v6`
  - `actions/setup-python@v5` → `@v6`
  - `codecov/codecov-action@v4` → `@v6` (uses `files:` instead of legacy `file:`)
  - `softprops/action-gh-release@v1` → `@v3`

### Notes

- All 487 existing tests continue to pass on the new dependency baseline.
- mypy strict mode passes with no issues across all 20 source files.
- `bleak-retry-connector` 4.x and `bleak` 2.x are API-compatible with the imports used by this integration (`BleakClient`, `BleakError`, `BLEDevice`, `BleakClientWithServiceCache`, `establish_connection`).

## [1.33.0] - 2026-04-19

### Added

- **Always-on control**: Lamp stays controllable after disconnect. Commands automatically trigger reconnection, eliminating the need for manual reconnect. Entity remains "available" in HA once the first connection succeeds.
- **Assumed state indicator**: Light entity reports `assumed_state` when not actively connected, so HA UI reflects that the displayed state may be stale.

## [1.32.0] - 2026-04-07

### Added

- **WL75 Wake-up Light support**: Added BLE discovery, model detection, and full feature support for the Beurer WL75 (same protocol family as WL90, with radio, speaker, and alarm features)

### Fixed

- **White brightness 100% firmware bug**: Capped white mode brightness at 99% to work around a device firmware bug where setting brightness to exactly 100% causes some lamps to incorrectly switch to red/RGB mode (reported in upstream Deadolus#11)

### Changed

- **Renamed `is_wl90` to `is_wl`**: Internal API now uses generic WL model detection to accommodate the WL75 alongside the WL90

## [1.31.0] - 2026-03-29

### Changed

- **Modern config flow selectors**: Replaced bare `str`/`bool` and `vol.In()` with HA 2026 `TextSelector`, `NumberSelector`, `BooleanSelector` for better UI rendering
- **Options flow modernized**: Removed deprecated `__init__(config_entry)` pattern, now uses `self.config_entry` property. Therapy goal and update interval use slider selectors.
- **Config step data_description**: Added field-level help text to all config flow steps (user, manual, bluetooth_confirm, reconfigure) for better UX
- **Unknown error handler**: Added generic `except Exception` fallback in `_test_connection()` with `unknown` error translation
- **Hardcoded string removed**: "MAC manuell eingeben" replaced with English "Enter MAC manually" (translations handle localization)

## [1.30.5] - 2026-03-27

### Added

- **BLE command timeout**: Added explicit 6-second timeout per BLE write command, matching the Beurer LightUp APK's `TimeOutRequestProxy`. Previously relied on bleak's default ~30s timeout, causing long hangs when a connected device stops responding. Failed commands now log a warning and trigger a clean disconnect.

### Changed

- **Protocol documentation**: Comprehensive update from systematic APK analysis
  - Added communication architecture section (SPP vs BLE dual-mode)
  - Documented all 14 APK classes (was 4)
  - Added MusicCmd constants, LoopReceiver polling, radio preset encoding
  - Confirmed 0x39-0x3F range absent from APK source
  - Added systematic analysis checklist to CONTRIBUTING.md

## [1.30.4] - 2026-03-26

### Fixed

- **Slow HA startup when lamp unavailable**: The coordinator's first refresh no longer attempts a BLE connection, which could block Home Assistant startup for up to 150 seconds when the lamp is unreachable. The initial connection is now handled entirely by the non-blocking background task.

### Changed

- **Documentation updates**: Fixed outdated, duplicate, and missing information across all documentation files
  - README: Removed duplicate entity entries, added missing entities (Adaptive Lighting, connection health sensors), corrected polling description
  - CHANGELOG: Added missing entries for v1.30.1-1.30.3, corrected backoff constant values in v1.25.0
  - SECURITY: Updated supported version from 1.4.x to 1.30.x
  - CONTRIBUTING: Fixed duplicate command table entry for 0x3F

## [1.30.3] - 2026-03-22

### Changed

- **Extract data.py**: Extracted type definitions into `data.py` module following the blueprint pattern for better code organization

## [1.30.2] - 2026-03-22

### Changed

- **Code quality**: Applied ruff format to entire codebase, removed all disputable ruff ignores and fixed actual code issues
- **Type checking**: Resolved all mypy and ruff errors across entire project

## [1.30.1] - 2026-03-22

### Changed

- **Developer tooling**: Added ruff linting configuration and devcontainer support
- **Code quality**: Fixed all lint issues identified by ruff

## [1.30.0] - 2026-03-22

### Added

- **WL90 Wake-up Light support**: Full support for the Beurer WL90, including auto-discovery via BLE (`WL_90*`/`WL90*` name prefixes)
- **FM Radio** (WL90): Media player entity with on/off, volume (0-10), preset selection (1-10), auto-seek/fine-tune, sleep timer
- **Bluetooth Speaker** (WL90): Media player entity with on/off, volume control, sleep timer
- **Alarm service** (WL90): `set_alarm` service to configure 3 alarm slots with time, weekday selection, 12 alarm tones (Buzzer, Radio, Melody 1-10), snooze (1/2/5/10/20/30 min), and sunrise simulation
- **Radio/Speaker volume**: Dedicated number slider entities for WL90 radio and speaker volume
- **Device Permission Check**: Sends CMD 0x00 after connect (like the official app) to detect if another device holds the control lock
- **Time sync on connect**: Automatically syncs Home Assistant time to the device clock on every connection (prevents clock drift for alarms/timers)
- **Device settings**: Feedback sound (beep) and Fade transitions as switch entities, read from device via CMD 0x12
- **Sync Time button**: Manual time sync button entity (EntityCategory.CONFIG)
- **Timer state from notifications**: BLE status notifications now parsed for timer active/minutes (data[11]/data[12])
- **Timer end notifications**: Device-initiated timer expiry (0xEB/0xEC light, 0xED/0xEE radio/music) properly handled instead of being ignored as heartbeats
- **Settings response routing**: Settings notifications (0xE2/0xF2) correctly caught before version-based routing to prevent state corruption

### Changed

- **Protocol documentation**: PROTOCOL.md expanded with all 28 A2D commands and 19 D2A response types discovered from APK reverse engineering
- **Connect sequence**: Now mirrors the official Beurer LightUp app exactly: Permission → Time sync → Status → Settings → [WL90: Alarms → Radio → Music]
- **Entity naming**: Remaining hardcoded `name=` fields converted to `translation_key=` for internationalization
- **Timer range**: services.yaml corrected from 240 to 120 minutes (protocol limit)
- **Version**: Bumped to 1.30.0

### Fixed

- **Coordinator data unreachable**: WL90 data block was after a `return` statement (never executed)
- **WL90 notification state corruption**: Radio confirmation responses (0xF8/0xF9/0xFA/0xFE) fell through to version-based routing, causing spurious light state changes
- **Snooze byte encoding**: Protocol uses index (0-5) not minutes; added mapping table (1/2/5/10/20/30 min)
- **Radio preset indexing**: Changed from 0-based to 1-based (1-10) per APK protocol
- **Alarm tone range**: Corrected from 0-10 to 0-11 (12 tones: Buzzer, Radio, Melody 1-10)
- **Sunrise time minimum**: Corrected from 5 to 2 minutes per APK
- **Sunrise brightness minimum**: Corrected from 0 to 1 per APK
- **Timer exception message**: Corrected "1-240" to "1-120"
- **Sunset service translation**: Fixed wrong field name (`profile` → `end_brightness`) in strings.json

## [1.27.0] - 2026-02-19

### Fixed

- **Mode switch race condition** (fixes #4): Added `_mode_switch_in_progress` guard to prevent stale BLE notifications from overwriting mode state during white/RGB transitions. The `set_white()` method now also triggers mode switch when `color_on` is still true, ensuring reliable transition from RGB to native white mode.

- **Morning Light Therapy blueprint** (fixes #4): Phase 2 now uses explicit `color_temp_kelvin: 4500` instead of near-white `rgb_color: [255, 255, 250]`, avoiding reliance on the white-detection shortcut and ensuring a clean transition to native white mode in Phase 3.

- **White-ish RGB detection**: The HomeKit white-ish RGB detection now correctly sets `_color_temp_kelvin` to track the simulated color temperature state.

- **Config flow connection timeout** (fixes #3): Reduced timeout from 45s to 30s for faster user feedback. Added pre-flight GATT capability check that immediately detects when only passive Bluetooth scanners (e.g., Shelly plugs) are available, preventing a long wait on a doomed connection attempt.

- **Config flow error messages** (fixes #3): Connection timeout errors now provide specific diagnostics based on the failure cause (no GATT adapter, device not visible, connection slots full) instead of generic troubleshooting advice.

### Added

- New `no_gatt_adapter` error message in config flow when device is visible but no GATT-capable Bluetooth adapter is available

## [1.26.0] - 2026-01-22

### Added

- **Adaptive Polling Interval**: Polling frequency now adjusts based on device state
  - 30 seconds when light is on (responsive updates)
  - 5 minutes when light is off (save resources)
  - 15 minutes when device unavailable (minimal polling)
  - State transitions are logged for debugging
  - Reduces unnecessary BLE traffic and battery consumption

- **Connection Health Metrics**: New diagnostic sensors for monitoring BLE stability
  - `reconnect_count` - Total reconnections since startup (diagnostic)
  - `command_success_rate` - Percentage of successful BLE commands (diagnostic)
  - `connection_uptime` - Seconds since current connection established (diagnostic)
  - All disabled by default, enable via entity settings if needed
  - Includes `total_commands` as extra attribute on success rate sensor

- **Color Temperature Persistence**: Color temperature is now restored after Home Assistant restart
  - Uses `RestoreEntity` to persist color temp across restarts
  - Important since color temp is simulated via RGB and not stored on device
  - Includes new `BeurerLightExtraStoredData` dataclass for storage

- **Improved Service Error Feedback**: Services now raise `ServiceValidationError` with translations
  - Raw command failures show which devices failed
  - Invalid hex commands show the parsing error
  - No target entities shows a clear error message
  - All messages are translatable via `strings.json`

- **Therapy Tracker Public API**: Added `has_active_session` property
  - Replaces internal `_current_session is None` checks
  - Cleaner public API for checking if therapy is being tracked

### Fixed

- **Sunrise/Sunset Simulation Stability**: Fixed simulations overwhelming the BLE device
  - Created new `set_color_with_brightness_fast()` method with minimal overhead
  - Skips redundant mode switches, effect clears, and status requests
  - Only sends MODE/EFFECT commands once at start instead of every step
  - Reduces BLE commands from ~5 per step to ~2 per step
  - Adds final status request only at simulation end
  - Should significantly reduce connection drops during morning routines

- **Timer Limit Inconsistency**: Service schema now correctly limits timer to 120 minutes
  - Previously schema allowed 240 but device only supports 120
  - Now validates at service level matching the BLE protocol specification

- **Therapy Goal Validation Logging**: Now logs warning when goal is clamped to valid range
  - Helps users understand when their input was adjusted
  - Shows both original and clamped values

### Changed

- **Sunrise/Sunset Task Tracking**: Now uses `hass.async_create_background_task()`
  - Proper lifecycle management by Home Assistant
  - Better error tracking and cleanup
  - Task names include MAC address for identification

- **Optimized Initial Connect**: Removed unnecessary 2-second delay when device not visible
  - Sleep only happens when device is initially available
  - Faster startup for devices that are powered off

- **Refactored BLE Device Lookup**: Consolidated duplicate lookup code into `_get_ble_device_and_rssi()` helper
  - Reduces code duplication in `async_setup_entry()` and callbacks
  - Consistent behavior for connectable/non-connectable device lookup

### Technical Details

New constants in `const.py`:
- `POLL_INTERVAL_LIGHT_ON` (30s) - Polling when light is on
- `POLL_INTERVAL_LIGHT_OFF` (300s) - Polling when light is off
- `POLL_INTERVAL_UNAVAILABLE` (900s) - Polling when device unavailable

New properties in `beurer_daylight_lamps.py`:
- `reconnect_count` - Total reconnections since startup
- `command_success_rate` - Percentage of successful commands
- `connection_uptime_seconds` - Seconds since connection established
- `total_commands` - Total commands sent

New class in `sensor.py`:
- `BeurerConnectionHealthSensor` - Diagnostic sensor for connection metrics

New methods in `coordinator.py`:
- `_get_adaptive_interval()` - Calculates appropriate polling interval
- `_adjust_polling_interval()` - Adjusts interval based on state
- `current_poll_interval` property - Exposes current interval
- `poll_state` property - Exposes current polling state

New translations added to `strings.json`:
- `no_target_entities` - When service has no valid target
- `invalid_hex_command` - When raw command parsing fails
- `command_failed` - Updated to include device list
- `reconnect_count` - Reconnection count sensor name
- `command_success_rate` - Command success rate sensor name
- `connection_uptime` - Connection uptime sensor name

New class in `light.py`:
- `BeurerLightExtraStoredData` - Stores color_temp_kelvin across restarts

New method in `beurer_daylight_lamps.py`:
- `set_color_with_brightness_fast()` - Optimized for rapid sequential updates (simulations)

## [1.25.0] - 2026-01-21

### Added

- **Exponential Backoff for Reconnections**: Reconnect attempts now use exponential backoff
  - Starts at 1 second, doubles on each failure, maxes out at 60 seconds
  - Prevents overwhelming the BLE stack with rapid reconnection attempts
  - Automatically resets when connection succeeds or device becomes reachable again

- **Connection Watchdog**: Monitors connection health and detects stale connections
  - Checks every 60 seconds if data has been received
  - Forces reconnect if no data received for 5 minutes (stale connection)
  - Properly cleaned up on disconnect

- **Adapter Failure Tracking**: Intelligent rotation between Bluetooth adapters
  - Tracks which adapters failed recently (5 minute cooldown)
  - Prefers adapters that haven't failed when reconnecting
  - Falls back to cooldown adapters if all have failed

- **Reconnect Cooldown**: Prevents reconnect spam from frequent BLE advertisements
  - Minimum 30 seconds between reconnect attempts triggered by advertisements
  - Prevents queueing too many reconnect tasks

### Fixed

- **Race Condition in Reconnect Logic**: Fixed TOCTOU (Time-of-Check-Time-of-Use) race condition
  - Previously checked `lock.locked()` before acquiring, which could allow parallel reconnects
  - Now uses proper `async with lock` pattern with checks inside the lock
  - Affects `_auto_reconnect()`, `mark_seen()`, and `_on_disconnect()`

- **Watchdog Task Tracking**: Fixed memory leak where watchdog tasks were not properly tracked
  - `_safe_create_task()` now returns task reference
  - Watchdog task is now properly stored and can be cancelled on disconnect
  - Task cleanup in `finally` block ensures proper cleanup on exit

- **CancelledError Handling**: Fixed improper handling of task cancellation
  - `asyncio.CancelledError` is now properly re-raised to signal cancellation
  - Prevents tasks from hanging during Home Assistant shutdown
  - Applies to `_auto_reconnect()`, `_safe_create_task()`, and watchdog loop

### Changed

- **Logging Levels**: Adjusted logging levels for better signal-to-noise ratio
  - Routine reconnect attempts now use DEBUG level (was INFO)
  - Reconnect failures now use WARNING level (was DEBUG)
  - Successful reconnects still use INFO level

### Technical Details

New constants added to `const.py`:
- `RECONNECT_INITIAL_BACKOFF = 5.0` - Initial reconnect delay (seconds)
- `RECONNECT_MAX_BACKOFF = 60.0` - Maximum reconnect delay (seconds)
- `RECONNECT_BACKOFF_MULTIPLIER = 1.5` - Backoff multiplier on each failure
- `RECONNECT_MIN_INTERVAL = 30.0` - Minimum time between reconnect attempts
- `CONNECTION_WATCHDOG_INTERVAL = 60.0` - Watchdog check interval (seconds)
- `CONNECTION_STALE_TIMEOUT = 300.0` - Time without data before connection is stale
- `ADAPTER_FAILURE_COOLDOWN = 300.0` - Cooldown for failed adapters (seconds)

## [1.24.0] - 2026-01-09

### Fixed

- **BlueZ Notification Workaround**: Added workaround for bleak 2.0.0 regression on Linux/BlueZ
  - bleak 2.0.0 (shipped with HA 2026.1) switched from `StartNotify` to `AcquireNotify`
  - This can cause notification issues or disconnects on some BLE devices
  - Integration now uses `bluez={"use_start_notify": True}` when available (bleak >= 2.1.0)
  - Backwards compatible: Falls back to default behavior on older bleak versions
  - See [home-assistant/core#160503](https://github.com/home-assistant/core/issues/160503)

## [1.23.0] - 2026-01-09

### Added

- **Automatic Reconnect on Disconnect**: When the lamp disconnects but is still BLE-reachable, the integration now automatically attempts to reconnect
  - Prevents the lamp from staying "unavailable" when the connection drops temporarily
  - Especially useful with ESPHome Bluetooth Proxies where connections may be less stable

### Improved

- **Enhanced Diagnostic Logging**: Connection logs now include much more useful information
  - RSSI (signal strength) shown in connection attempts and success messages
  - Connection time measurement (e.g., "Connected in 24.9s")
  - Adapter name shown in connection logs
- **Better Timeout Error Messages**: Config flow connection timeout now shows:
  - Device RSSI and adapter information
  - Numbered troubleshooting steps (power cycle lamp, move closer, check connection slots, add proxy)
- **Disconnect Visibility**: Disconnect events now logged at INFO level (previously DEBUG) for better visibility

## [1.22.0] - 2025-12-27

### Added

- **Strict Typing**: Full mypy strict mode compliance
  - All 17 source files pass mypy with `strict = true`
  - Added `pyproject.toml` with mypy configuration
  - CI workflow now includes type checking

### Changed

- Improved Platinum tier compliance (strict typing now complete)

## [1.21.0] - 2025-12-27

### Added

- **Options Flow**: Configure integration settings after setup
  - Daily therapy goal (5-120 minutes)
  - Update interval (10-300 seconds)
  - Adaptive Lighting default state
- **Device Triggers**: Automation triggers for device events
  - Light turned on/off
  - Daily therapy goal reached
  - Connection lost/restored
- **German Translation**: Complete German translation for all UI elements

### Changed

- **CoordinatorEntity Pattern**: All entity classes now use CoordinatorEntity for centralized updates
- **Target-based Services**: Services now use `target` selector instead of `device_id`
  - Supports entity_id, device_id, and area_id targeting
  - Multiple lamps can be controlled with a single service call
- **Test Coverage**: Increased from 53% to 86% (477 tests)

### Improved

- Better separation of concerns between coordinator and entities
- More consistent code style across entity platforms
- Updated quality_scale.yaml with new features

## [1.14.0] - 2025-12-18

### Added - Adaptive Lighting Integration

#### New Entities
- **Switch**: `Adaptive Lighting` - Control whether Adaptive Lighting (HACS) can adjust this lamp
  - State persists across Home Assistant restarts via RestoreEntity
  - Automatically blocks Adaptive Lighting when:
    - Switch is turned off (user preference)
    - An effect is active (effects shouldn't be overridden)
    - Therapy mode is running (consistent light needed)
  - Extra state attributes show therapy mode status and current effect

#### Improvements
- Added German translations for all entity types (button, select, number, sensor, binary_sensor, switch)
- Added switch icons with state-dependent icons (brightness-auto/brightness-5)
- Platform.SWITCH added to integration platforms

### Changed
- Version bumped to 1.14.0

## [1.12.0] - 2025-12-17

### Added - Lifestyle Wellness Features

> **Important**: These features are for personal lifestyle tracking and wellness purposes only. This integration is **NOT a medical device** and should not be used for medical purposes.

#### New Services
- `beurer_daylight_lamps.start_sunrise` - Sunrise simulation with gradual brightness/color temperature increase
  - Profiles: gentle, natural, energize, therapy
  - Duration: 1-60 minutes
- `beurer_daylight_lamps.start_sunset` - Sunset simulation with gradual dimming
  - Configurable end brightness (0-100%)
  - Duration: 1-60 minutes
- `beurer_daylight_lamps.stop_simulation` - Stop any running simulation

#### New Entities
- **Sensor**: `Light exposure today` - Track bright light exposure in minutes
- **Sensor**: `Light exposure this week` - Weekly exposure tracking
- **Sensor**: `Daily goal progress` - Percentage of daily goal completed
- **Number**: `Daily light goal` - Configurable goal (5-120 minutes)
- **Binary Sensor**: `Daily goal reached` - True when goal is met

#### Quality & Developer Experience
- Added `diagnostics.py` - Comprehensive troubleshooting data download
- Added `repairs.py` - UI-guided repair flows for connection issues
- Added `quality_scale.yaml` - Self-documentation of compliance status
- Enhanced translations with repair flow messages
- Test suite with 126 tests (53% coverage)

### Changed
- Updated README.md with comprehensive documentation
- Added Data Updates & Communication section
- Expanded Known Limitations section (7 items)
- Added automation blueprints documentation

### Fixed
- Improved error handling in therapy tracking module

## [1.11.0] - 2025-12-17

### Added
- **Therapy Module Architecture**: `therapy.py` for wellness tracking
- **Sunrise/Sunset Engine**: Integration-layer simulation controller

## [1.10.0] - 2025-12-17

### Added
- **Timer-Funktion**: Auto-Off Timer (1-240 Minuten) via BLE-Protokoll
  - Neuer Service `beurer_daylight_lamps.set_timer`
  - Neue Number-Entity "Timer" mit Slider (1-240 min)
  - Timer nur im RGB-Modus verfügbar (Entity zeigt "unavailable" im White-Modus)
  - Timer-Kommando (0x3E) wurde durch Reverse Engineering entdeckt
- **Android BLE Sniffing Dokumentation**: CONTRIBUTING.md erweitert mit btsnooz.py Anleitung
- **Protokoll-Dokumentation**: Timer-Befehl in docs/PROTOCOL.md dokumentiert

### Changed
- Version auf 1.10.0 erhöht (Minor-Release wegen neuer Funktionalität)

## [1.9.6] - 2025-12-17

### Added
- **Heartbeat Counter Sensor**: Neuer Diagnose-Sensor zählt ACK/Heartbeat-Pakete
  - Hilft beim Monitoring der BLE-Verbindungsqualität
  - `state_class: total_increasing` für Statistiken
  - Standardmäßig deaktiviert (Entity-Registry)

### Fixed
- **Heartbeat-Pakete markieren Gerät als verfügbar**: Wenn nur Heartbeats empfangen werden, wird das Gerät jetzt korrekt als "available" markiert
- **Test-Fixes für Notification-Parsing**: Tests setzen jetzt korrekt das payload_len Byte (Position 6)

## [1.9.5] - 2025-12-17

### Fixed
- **Kritisch: Lampe wurde fälschlich als "aus" angezeigt**
  - Kurze ACK/Heartbeat-Pakete (payload_len < 8) wurden als Status interpretiert
  - Diese Pakete haben Version 0xFF was als "OFF" galt
  - Jetzt werden kurze Pakete ignoriert für State-Updates (nur Diagnostik)
- PROTOCOL.md: Paketstruktur-Dokumentation erweitert

## [1.9.4] - 2025-12-17

### Fixed
- **send_raw_command Service Logging**: Logs erscheinen jetzt als WARNING statt INFO
  - Alle RAW_CMD Logs sind nun ohne Debug-Modus sichtbar
  - Zeigt Device-Name, MAC, Verbindungsstatus und Ergebnis

## [1.9.3] - 2025-12-17

### Fixed
- **HomeKit/Siri "Kaltweiß" aktiviert jetzt White-Modus**:
  - Erkennt weiß-ähnliche RGB-Werte (alle >= 200, max Differenz 55) und nutzt nativen White-Modus
  - Siri "Kaltweiß" sendet RGB statt Farbtemperatur - wird jetzt korrekt behandelt
- **Effect wird jetzt immer zurückgesetzt beim Farbwechsel**:
  - Behebt Bug wo Rainbow/Forest Effect aktiv blieb obwohl Farbe gesetzt wurde
  - Effect wird nur zurückgesetzt wenn er nicht bereits "Off" ist (weniger BLE-Commands)

### Changed
- PROTOCOL.md: Dokumentiert Magic-Byte-Unterschied zwischen Commands (AB AA) und Responses (AB BB)

## [1.9.2] - 2025-12-17

### Added
- **Diagnostic Sensors für Reverse Engineering** (standardmäßig deaktiviert):
  - `Last raw notification` - Alle BLE-Notifications als Hex-String mit Historie
  - `Last unknown notification` - Nur Notifications mit unbekannten Version-Bytes
  - `Last notification version` - Das Version-Byte der letzten Notification
- **CONTRIBUTING.md erweitert**: Dokumentation für Entwickler zum Reverse Engineering neuer Features
- **PROTOCOL.md erweitert**: Anleitung zur Nutzung des `send_raw_command` Service über die HA UI

### Changed
- Unknown Notifications werden jetzt gespeichert statt nur geloggt (kein Log-Spam mehr)
- Notification-Handler speichert Raw-Daten für Diagnose-Sensoren

## [1.9.1] - 2025-12-17

### Added
- **HomeKit/Siri Weiß-Modus Unterstützung**: Farbtemperaturen >= 5000K aktivieren jetzt den nativen Weiß-Modus
  - In Apple Home: Farbtemperatur-Slider ganz nach "kalt" (rechts) schieben → Weiß-Modus
  - Mit Siri: "Hey Siri, stelle die Beurer Lampe auf kaltweiß" → Weiß-Modus
  - Der native Weiß-Modus bietet optimiertes 5300K Tageslicht für die Lichttherapie
- **Threshold konfigurierbar**: `WHITE_MODE_THRESHOLD_KELVIN = 5000` (kann bei Bedarf angepasst werden)

### Changed
- **Verbesserte color_mode Property**: Gibt jetzt korrekt WHITE zurück wenn der native Modus aktiv ist

## [1.9.0] - 2025-12-17

### Fixed
- **Moduswechsel führt nicht mehr zu falschen Helligkeiten/Farben**
  - Neue `set_color_with_brightness()` Methode setzt Farbe und Helligkeit atomar
  - Keine Race Conditions mehr zwischen Farb- und Helligkeitsänderungen
  - Modus wird nur gewechselt wenn wirklich nötig
- **Effect wird nur zurückgesetzt wenn nötig**: Beim Wechsel zu RGB wird Effect nur auf "Off" gesetzt wenn vorher ein anderer Effect aktiv war
- **Brightness-Änderungen wechseln nicht mehr ungewollt den Modus**
  - Brightness im RGB-Modus bleibt im RGB-Modus
  - Brightness im White-Modus bleibt im White-Modus
  - Color-Temp-Modus (simuliert) wird korrekt erkannt

### Changed
- **Vereinfachte light.py Logik**: Klarere Trennung zwischen Farbtemperatur, RGB-Farbe, Effect und reiner Helligkeit
- **Weniger BLE-Befehle**: Kein unnötiges `turn_on()` mehr, Moduswechsel direkt in den Methoden

## [1.8.11] - 2025-12-17

### Changed
- **HA wählt den besten Adapter automatisch**: Vereinfachte Verbindungslogik
  - Nutzt `async_ble_device_from_address` - HA wählt den besten Adapter mit freien Slots
  - `ble_device_callback` holt bei jedem Retry ein frisches Device von HA
  - Wenn ein Adapter keine Slots hat, wählt HA beim nächsten Retry automatisch einen anderen
  - Kein manuelles Iterieren durch Adapter mehr nötig
- **Logging zeigt Adapter-Wechsel**: "HA switched adapter: X -> Y" wenn HA einen anderen Proxy wählt

## [1.8.10] - 2025-12-17

### Fixed
- **Schnelleres Adapter-Fallback**: 15 Sekunden Timeout pro Adapter statt 45s gesamt
  - Bei "no connection slot" Fehler wird sofort der nächste Adapter probiert
  - Timeout verhindert Hängenbleiben bei nicht-reagierenden Proxies
- **Besseres Scanner-Logging**: Zeigt `source` (Adapter-MAC) statt Gerätenamen
  - Debug-Logging für Scanner-Details (source, name, adapter, type)

## [1.8.9] - 2025-12-17

### Added
- **Multi-Proxy Fallback**: Wenn ein Bluetooth Proxy keine freien Verbindungs-Slots hat, wird automatisch der nächste probiert
  - Nutzt `async_scanner_devices_by_address` um ALLE Adapter/Proxies zu finden die das Gerät sehen
  - Besonders nützlich für Shelly Plug Bluetooth Gateways (nur 1-2 Slots)
  - Log zeigt alle verfügbaren Adapter und welcher erfolgreich verbunden hat
  - Klare Fehlermeldung wenn kein Adapter freie Slots hat

### Changed
- **Verbesserte Verbindungslogik**: Probiert jeden verfügbaren Adapter nacheinander
  - Weniger Retry-Versuche pro Adapter (2 statt 5), aber mehr Adapter werden probiert
  - Schnellerer Wechsel zum nächsten Proxy bei "no connection slot" Fehlern

## [1.8.8] - 2025-12-17

### Fixed
- **Verbindung auch bei "non-connectable" Geräten versuchen**: ESPHome Proxies können manchmal auch non-connectable Geräte erreichen
  - Fallback auf ANY device wenn kein connectable gefunden
  - Bessere Log-Meldungen mit Hinweisen zur Problemlösung
- **ble_device_callback verbessert**: Versucht erst connectable, dann any device

## [1.8.7] - 2025-12-16

### Fixed
- **ESPHome Bluetooth Proxy Support**: Verbindung über Proxies sollte jetzt funktionieren
  - `ble_device_callback` hinzugefügt - holt bei jedem Retry frisches Device von HA
  - `BleakClientWithServiceCache` für schnellere Reconnects
  - 5 Retry-Versuche statt 3 für Proxy-Verbindungen
- **Dynamische Device-Referenz**: Bei jedem Verbindungsversuch wird das beste verfügbare Device geholt

## [1.8.6] - 2025-12-16

### Fixed
- **Kritischer Bug: BleakClient wurde nie aktualisiert**: Der BLE Client wurde bei der Initialisierung erstellt und nie aktualisiert wenn ein besserer Proxy gefunden wurde
  - Client wird jetzt erst bei `connect()` erstellt mit dem aktuellen Device
  - Ermöglicht dynamisches Wechseln zwischen Bluetooth-Adaptern/Proxies
- **Null-Pointer Checks**: Alle `_client.is_connected` Aufrufe prüfen jetzt zuerst ob `_client` existiert

## [1.8.5] - 2025-12-16

### Fixed
- **Config Flow hängt nicht mehr**: 45-Sekunden Timeout für Verbindungstest hinzugefügt
- **Non-connectable Geräte**: Klare Warnung wenn Gerät nicht verbindbar ist
  - Geräteliste zeigt "(via Proxy)" für solche Geräte
  - Logs zeigen klare Fehlermeldung mit Hinweis (Sleep-Modus, Entfernung)
- **Verbesserte Verbindungslogik**: Bevorzugt jetzt explizit connectable Geräte

## [1.8.2] - 2025-12-16

### Fixed
- **Color Temperature RGB conversion bug**: Fixed `TypeError: unsupported operand type(s) for ^=: 'int' and 'float'` when setting color temperature
  - `color_temperature_to_rgb()` returns floats, now properly converted to integers
- **Device discovery resilience**: Integration now starts even when device is not initially visible
  - Creates placeholder BLEDevice and waits for passive Bluetooth discovery
  - Allows RSSI sensor and other entities to work once device is found
- **Unit test fixes**: Updated tests for new HA Bluetooth API and mocked BleakClient

## [1.8.1] - 2025-12-16

### Added
- **Expert Mode Service** `beurer_daylight_lamps.send_raw_command`
  - Send raw BLE commands directly from Home Assistant UI
  - Supports hex format: `33 01 1E` or `33011E`
  - Perfect for reverse engineering Timer/Sunrise features
  - Check logs for responses

## [1.8.0] - 2025-12-16

### Added
- **New Entity Types**:
  - **Button entities**:
    - "Identify" - Blinks the lamp 3 times to find it
    - "Reconnect" - Forces a BLE reconnection
  - **Select entity**: "Effect" dropdown for choosing light effects
  - **Number entities**:
    - "White brightness" slider (0-100%)
    - "Color brightness" slider (0-100%)
  - **Binary sensors**:
    - "Connected" - Shows BLE connection status
    - "Bluetooth reachable" - Shows if device is seen by any adapter
- **Service `beurer_daylight_lamps.apply_preset`**: Apply predefined lighting presets
  - `daylight_therapy` - Full brightness 5300K for therapy
  - `relax` - Warm dim light (2700K, 40%)
  - `focus` - Cool bright light (5000K, 90%)
  - `reading` - Neutral white (4000K, 80%)
  - `warm_cozy` - Very warm (2700K, 60%)
  - `cool_bright` - Cool white full brightness
  - `sunset` - Orange sunset simulation
  - `night_light` - Very dim warm light
  - `energize` - Bright cool light to wake up
- **BLE Sniffer Tool**: `tools/ble_sniffer.py` for reverse engineering protocol
  - Interactive command mode
  - Logs all BLE traffic to CSV
  - Probe function for discovering unknown commands

## [1.7.1] - 2025-12-16

### Added
- **Color Temperature support**: Adjustable color temperature from 2700K (warm white) to 6500K (cool daylight)
  - Uses RGB simulation to achieve color temperature values
  - Slider in Home Assistant UI for easy adjustment
  - `color_temp_kelvin` property for automations

### Fixed
- **Brightness preserves color mode**: Adjusting brightness no longer switches from RGB to white mode
- **Color changes preserve brightness**: Changing color now keeps the current brightness level

## [1.7.0] - 2025-12-16

### Added
- **Passive Bluetooth listening**: Continuously receives advertisements from the lamp
  - Real-time RSSI updates without connecting
  - Automatic adapter switching to best available proxy
  - `async_register_callback` for device presence tracking
- **Unavailability detection**: Automatic notification when device is no longer seen
  - `async_track_unavailable` marks device unavailable after ~5 minutes
  - Proper availability state in Home Assistant
- **New BeurerInstance methods**:
  - `update_ble_device()` - Switch to better Bluetooth adapter dynamically
  - `mark_seen()` / `mark_unavailable()` - Track device presence
  - `ble_available` property - Check if device is seen by any adapter
  - `last_seen` property - Timestamp of last advertisement
- **Enhanced diagnostics**: Shows `ble_available`, `last_seen` timestamp

### Changed
- **Improved availability logic**: Device must be both seen by BLE and have status

### Fixed
- Better Shelly Bluetooth Proxy support through passive listening

## [1.6.8] - 2025-12-16

### Changed
- **Full HA Bluetooth stack integration**: Now uses Home Assistant's Bluetooth APIs everywhere
  - Supports ESPHome Bluetooth Proxies for extended range
  - Uses `async_ble_device_from_address` to find best available adapter
  - Automatically routes through nearest proxy with best signal
  - No more direct BleakScanner usage - all through HA's coordinated stack
- **Removed `get_device()` function**: Replaced by HA Bluetooth APIs

### Fixed
- Devices should now be reachable via Bluetooth Proxies throughout the house

## [1.6.7] - 2025-12-16

### Changed
- **Improved config flow**: Faster device setup with better UX
  - Device list now shows RSSI signal strength (e.g. "TL100 (-60 dBm)")
  - Device name auto-fills when selecting from list
  - Uses cached BLE device during validation (no re-scan needed)
  - RSSI saved from discovery for diagnostics

## [1.6.6] - 2025-12-16

### Changed
- **Enhanced logging**: Much more detailed connection logging to help diagnose BLE issues
  - Shows device name, address, and RSSI during connection attempts
  - Logs service/characteristic discovery count
  - More specific error messages with error types and errno codes

## [1.6.5] - 2025-12-16

### Changed
- **Improved discovery**: Now uses Home Assistant's Bluetooth stack instead of custom BLE scan for device discovery
- **Code cleanup**: Removed unused `discover()` and `_has_beurer_characteristics()` functions

### Fixed
- **Faster manual setup**: Device list in config flow now uses already-discovered devices from HA's continuous scan

## [1.6.4] - 2025-12-16

### Changed
- **Removed generic "Beurer" matcher**: Only matches specific TL model prefixes (TL50, TL70, TL80, TL90, TL100) to avoid conflicts with other Beurer devices

### Fixed
- **Discovery performance**: Removed characteristic-based fallback that was connecting to all BLE devices

## [1.6.3] - 2025-12-16

### Changed
- **Reliable BLE connections**: Now uses `bleak-retry-connector` for more stable Bluetooth connections
- **Integration name**: Renamed to "Beurer Daylight Therapy Lamps" to distinguish from original fork

### Fixed
- Removed warning about missing `bleak-retry-connector` in Home Assistant logs

## [1.6.2] - 2025-12-16

### Added
- **Exception translations**: Error messages are now translatable (Gold tier: exception-translations)
- **Entity translations**: Light entity name is now translatable
- **German translations**: Complete German translations for exceptions and issues
- **Additional tests**: Expanded test coverage for config flow and sensor

### Fixed
- Test for `unique_id` in sensor now expects normalized (lowercase) MAC address
- Test for `available` in sensor now tests connection state via `.available` property
- Test for device_info in sensor now expects normalized MAC in identifiers

## [1.6.1] - 2025-12-16

### Added
- **PARALLEL_UPDATES**: Limit concurrent updates to prevent BLE command conflicts (Silver tier requirement)
- **Documentation**: Added removal instructions to README
- **Documentation**: Added troubleshooting section to README

### Changed
- Moved `detect_model()` function to `const.py` (was causing circular import in tests)

### Fixed
- Test imports now correctly reference `detect_model` from `const.py`
- Test for `available` property now tests connection state, not power state
- Test for `unique_id` now expects normalized (lowercase) MAC address

## [1.6.0] - 2025-12-16

### Added
- **Repair Issues**: Connection problems now create repair issues in Home Assistant's Repairs section
  - "Device not found" issue with fix flow when device cannot be discovered
  - "Initialization failed" issue when device is found but fails to connect
- **MAC address normalization**: All unique IDs and device identifiers now use `format_mac()` for consistency

### Changed
- **DeviceInfo consistency**: Light and Sensor entities now share identical DeviceInfo (model, sw_version)
- **Removed unused Options Flow**: The scan_interval option was removed as it's not applicable to push-based BLE communication

### Fixed
- Availability logic now correctly reflects connection state, not power state
- Entities remain available when lamp is turned off (as long as BLE connection is active)

## [1.5.0] - 2024-12-16

### Added
- **Protocol documentation**: New `docs/PROTOCOL.md` with comprehensive BLE protocol documentation
- **BLE communication tests**: New test file `test_beurer_instance.py` with unit tests for:
  - Device initialization and validation
  - Callback management
  - RSSI updates
  - Notification parsing (white mode, RGB mode, device off)
  - Device discovery
- **Public properties**: New `is_connected`, `write_uuid`, `read_uuid` properties for better encapsulation
- **Public `set_color_mode()` method**: Replaces direct private attribute access
- **Rate limiting**: Commands are now rate-limited (minimum 100ms between commands) to prevent overwhelming the device

### Changed
- **Exception handling**: Replaced all bare `except Exception` with specific exceptions (`BleakError`, `TimeoutError`, `OSError`)
- **Protocol constants**: Magic numbers replaced with named constants (`CMD_STATUS`, `CMD_BRIGHTNESS`, `CMD_COLOR`, etc.)
- **Timing constants**: Hardcoded sleep delays replaced with documented constants (`COMMAND_DELAY`, `MODE_CHANGE_DELAY`, etc.)
- **MAC address normalization**: Consistent use of `format_mac()` for MAC address comparisons
- **Fire-and-forget tasks**: Added `_safe_create_task()` wrapper with proper error handling
- **Minimum HA version**: Added `homeassistant: "2024.1.0"` requirement to manifest.json
- **Simplified state management**: `is_on` property now derived from `_light_on`/`_color_on` flags, reducing redundant state

### Fixed
- Removed unused `CMD_MODE_WHITE` and `CMD_MODE_RGB` constants (both were 0x37, now unified as `CMD_MODE`)
- Diagnostics no longer accesses private `_client`, `_write_uuid`, `_read_uuid` attributes

## [1.4.0] - 2024-12-16

### Added
- **Diagnostics support**: Export debug information via Settings → Devices & Services
- **RSSI sensor**: Optional signal strength sensor (disabled by default)
- **Reconfigure flow**: Change device name after initial setup
- **RSSI update on reconnect**: Signal strength is refreshed when reconnecting to device

### Changed
- Callback system now supports multiple listeners (fixes issue with sensor not updating)
- `get_device()` now returns tuple `(device, rssi)` for better RSSI tracking

### Fixed
- Light and sensor entities now both receive state updates correctly

## [1.3.0] - 2024-12-16

### Added
- Unit tests for config flow, light entity, and integration setup
- Reauth flow for handling connection loss
- Options flow for configuring scan interval
- GitHub Actions workflow for running tests

## [1.2.0] - 2024-12-16

### Changed
- Refactored code to follow Home Assistant best practices
- Moved constants to dedicated `const.py` file
- Improved type hints throughout codebase
- Changed `integration_type` from "hub" to "device"
- Changed `iot_class` from "local_polling" to "local_push"

### Fixed
- Removed unused imports
- Consistent use of `ColorMode` enum

## [1.1.0] - 2024-12-16

### Added
- Bluetooth auto-discovery for TL50, TL70, TL80, TL90, TL100 models
- `async_step_bluetooth()` and `async_step_bluetooth_confirm()` in config flow
- Bluetooth matchers in manifest.json

### Changed
- Added `bluetooth_adapters` dependency

## [1.0.0] - Initial Fork

### Added
- Forked from [Bellamonte/beurer_daylight_lamps](https://github.com/Bellamonte/beurer_daylight_lamps)
- Full support for TL100 daylight therapy lamp
- On/Off control, brightness control, RGB color mode
- Light effects (Rainbow, Pulse, Forest, Wave, etc.)
- HACS compatibility
