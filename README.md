<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/moag1000/beurer_daylight_lamps/main/docs/images/sunrise-lamp-dark.png">
    <img src="https://raw.githubusercontent.com/moag1000/beurer_daylight_lamps/main/docs/images/sunrise-lamp.png" alt="Daylight lamp showing a sunrise" width="160">
  </picture>
</p>

# Beurer Daylight Therapy Lamps

🇩🇪 [Deutsche Version](README.de.md)

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/moag1000/beurer_daylight_lamps)](https://github.com/moag1000/beurer_daylight_lamps/releases)
[![Validate](https://github.com/moag1000/beurer_daylight_lamps/actions/workflows/validate-hacs-hassfest.yml/badge.svg)](https://github.com/moag1000/beurer_daylight_lamps/actions/workflows/validate-hacs-hassfest.yml)
[![Tests](https://github.com/moag1000/beurer_daylight_lamps/actions/workflows/tests.yml/badge.svg)](https://github.com/moag1000/beurer_daylight_lamps/actions/workflows/tests.yml)

Home Assistant custom integration for Beurer daylight therapy lamps via Bluetooth Low Energy (BLE).

## Motivation
I noticed that most integrations were fragile. After fiddling for some time I found out that one of the main issues is that the integrations were not reviewed for new developments in Home assistant itself. 
In addition to that, it bugged me, that no integration had the timer feature like the Beurer LightUp App so it was not possible to integrate it into automations with the already built-in device functions. I managed to sniff BLE traffic between the Beurer LightUp app and the TL100 and let AI sift through it (I was way too lazy to use wireshark). So now I got it working. As far as I can say, it's way more stable than the successors I have forked.

I heavily used claude as I did in other projects but focused on keeping it tight and close to Home Assitant standards and guidelines and general coding guidelines. It may still contain bad code, so feel free to review and submit issues or PRs.

## Supported Devices

| Model | Status | Notes |
|-------|--------|-------|
| TL100 | ✅ Tested | Full support |
| TL50  | ⚠️ Untested | Should work |
| TL70  | ⚠️ Untested | Should work |
| TL80  | ⚠️ Untested | Should work |
| TL90  | ⚠️ Untested | Should work |
| WL75  | ✅ Tested (by contributor) | Wake-up Light with FM radio, 2 alarms (own BLE protocol) |
| WL90  | ⚠️ Untested | Wake-up Light with Radio, Speaker, Alarms |

## Features

### Light Control
- 💡 On/off and brightness control
- 🎨 RGB color mode with color picker
- 🌡️ Color temperature (2700K - 6500K): from 5000K the lamp's native white LEDs are used (reported as color temperature, e.g. 5300K), below that it is emulated with RGB
- ⚪ `white:` in `light.turn_on` switches to native white at the given intensity
- ✨ Light effects (Rainbow, Pulse, Forest, Wave, etc.)
- 🔆 Separate white/color brightness sliders
- 🌗 Smooth transitions: `transition` in `light.turn_on`/`turn_off` fades the brightness

### Connectivity
- 📡 Bluetooth auto-discovery
- 🔄 ESPHome Bluetooth Proxy support
- 📶 Automatic adapter switching to best signal
- 🔗 Connection status monitoring

### Lifestyle Wellness Features

> **Important**: These features are for personal lifestyle tracking and wellness purposes only. This integration is **NOT a medical device** and should not be used for medical purposes.

- **Sunrise/Sunset Simulation**: Native integration layer simulation with gradual brightness and color temperature changes
- **Light Exposure Tracking**: Track daily and weekly bright light exposure minutes
- **Daily Goal Progress**: Configurable daily light exposure goal with progress sensor
- **Goal Reached Notification**: Binary sensor for automation triggers when daily goal is met
- **Per-person totals**: with a *therapy user* selected on the lamp, the **Beurer Therapy Hub** (an extra entry Home Assistant creates with the first lamp and removes with the last) sums each person's minutes over all lamps (*today*, *this week*, *daily goal progress*)

### Entities Created

| Entity Type | Name | Description |
|-------------|------|-------------|
| **Light** | Beurer Lamp | Main light entity with all controls |
| **Button** | Identify | Blinks the lamp 3 times to find it |
| **Button** | Reconnect | Forces BLE reconnection |
| **Button** | Sync time | Syncs HA clock to device |
| **Button** | Start sunrise / Start sunset / Stop sunrise/sunset | One-click simulations with the settings below |
| **Button** | Start light therapy | Full daylight until today's goal is reached, then off |
| **Select** | Sunrise profile | Profile for *Start sunrise* (gentle, natural, energize, therapy) |
| **Select** | Therapy user | Person (`person` entity) whose therapy minutes this lamp counts; feeds the Therapy Hub's per-person sensors |
| **Number** | Sunrise duration / Sunset duration | Durations for the buttons (1-60 min) |
| **Select** | Effect | Dropdown for light effects |
| **Number** | White brightness | Slider 1-100% |
| **Number** | Color brightness | Slider 1-100% |
| **Number** | Timer | Auto-off timer 0-120 min (0 = off, works in both modes) |
| **Number** | Daily light goal | Configurable daily exposure goal (5-120 min) |
| **Sensor** | Signal strength | RSSI in dBm (diagnostic, disabled by default) |
| **Sensor** | Last BLE notification | Last raw notification from the lamp as hex (diagnostic) |
| **Sensor** | Last time sync | When the lamp clock was last synced (diagnostic) |
| **Sensor** | Light exposure today | Minutes of bright light today |
| **Sensor** | Light exposure this week | Minutes of bright light this week |
| **Sensor** | Daily goal progress | Percentage of daily goal completed |
| **Sensor** | Sunrise/sunset progress | Progress of a running simulation (0-100 %), attribute `simulation`: sunrise, sunset or none |
| **Binary Sensor** | Connected | BLE connection status |
| **Binary Sensor** | Bluetooth reachable | Device seen by any adapter |
| **Binary Sensor** | Daily goal reached | True when daily exposure goal is met |
| **Event** | Lamp event | Timer finished/cancelled, sleep timer finished, sunrise/sunset finished, light therapy session finished |
| **Switch** | Feedback sound | Enable/disable device beep on button press |
| **Switch** | Fade transitions | Enable/disable the lamp's own smooth brightness transitions (not on WL75) |
| **Switch** | Keep connected | Off: release the Bluetooth connection while the lamp is dark, so its faint glow goes out (not on WL75 / WL90) |
| **Switch** | Adaptive Lighting | Only if [Adaptive Lighting](https://github.com/basnijholt/adaptive-lighting) is installed. Off, during a therapy session and while an effect plays, Adaptive Lighting leaves the lamp alone (`set_manual_control`); afterwards it takes over again. |
| **Sensor** | Reconnection count | Total BLE reconnections since startup (diagnostic, disabled) |
| **Sensor** | Command success rate | Percentage of successful BLE commands (diagnostic, disabled) |
| **Sensor** | Connection uptime | Seconds since current connection established (diagnostic, disabled) |

#### Wake-up Light Entities (WL75 / WL90)

| Entity Type | Name | Description |
|-------------|------|-------------|
| **Media Player** | FM Radio | Radio with on/off, volume, seek, presets (WL75, WL90) |
| **Media Player** | Bluetooth Speaker | BT speaker with on/off, volume (WL90 only) |
| **Number** | Radio volume | Radio volume slider 0-10 (WL75, WL90) |
| **Number** | Speaker volume | Speaker volume slider 0-10 (WL90 only) |
| **Switch** | Alarm 1-3 | Enable/disable an alarm slot (WL75: 2 slots, WL90: 3 slots) |
| **Time** | Alarm 1-3 time | Wake-up time of an alarm slot, written to the lamp on change |

#### Therapy Hub Entities

The *Beurer Therapy Hub* entry has one set of sensors per `person` in Home Assistant:

| Entity Type | Name | Description |
|-------------|------|-------------|
| **Sensor** | *{person}* light exposure today | The person's therapy minutes today, summed over all lamps |
| **Sensor** | *{person}* light exposure this week | The same for the current week (from Monday) |
| **Sensor** | *{person}* daily goal progress | Today's minutes as a percentage of the daily goal |

A session counts for the person selected in the lamp's *Therapy user* select, or for the *Default therapy user* from the options when none is selected.

#### Entity Notes

- **Timer**: Works in both White and RGB mode. Set to 0 to disable. Note: Timer is automatically cancelled when switching modes.
- **Signal Strength**: Disabled by default. RSSI values: -30 to -50 dBm = excellent, -50 to -70 = good, < -80 = poor

### Services

#### `beurer_daylight_lamps.apply_preset`

Apply predefined lighting presets:

| Preset | Description |
|--------|-------------|
| `daylight_therapy` | Full brightness 5300K for therapy |
| `relax` | Warm dim light (2700K, 40%) |
| `focus` | Cool bright light (5000K, 90%) |
| `reading` | Neutral white (4000K, 80%) |
| `warm_cozy` | Very warm (2700K, 60%) |
| `cool_bright` | Cool white full brightness |
| `sunset` | Orange sunset simulation |
| `night_light` | Very dim warm light |
| `energize` | Bright cool light to wake up |

Example usage:
```yaml
action: beurer_daylight_lamps.apply_preset
target:
  entity_id: light.beurer_tl100
data:
  preset: daylight_therapy
```

#### `beurer_daylight_lamps.set_timer`

Set an auto-off timer (1-120 minutes). The lamp will turn off automatically after the specified time. Works in both White and RGB mode.

```yaml
action: beurer_daylight_lamps.set_timer
target:
  entity_id: light.beurer_tl100
data:
  minutes: 30
```

#### `beurer_daylight_lamps.start_sunrise`

Start a sunrise simulation with gradual brightness and color temperature increase.

> **Lifestyle Feature**: This is a personal wellness feature, not a medical device.

```yaml
action: beurer_daylight_lamps.start_sunrise
target:
  entity_id: light.beurer_tl100
data:
  duration: 15  # minutes (1-60)
  profile: natural  # gentle, natural, energize, or therapy
```

**Profiles:**
| Profile | Color temperature | Brightness |
|---------|-------------------|------------|
| `gentle` | 2200K → 3500K | 5% → 60% |
| `natural` | 2700K → 5000K | 10% → 100% |
| `energize` | 3500K → 6500K | 20% → 100% |
| `therapy` | 2700K → 5300K | 10% → 100% |

The light changes once per minute, so the duration sets the pace for every profile. The simulation uses the RGB LEDs.

#### `beurer_daylight_lamps.start_sunset`

Start a sunset simulation with gradual brightness decrease and warm color shift.

```yaml
action: beurer_daylight_lamps.start_sunset
target:
  entity_id: light.beurer_tl100
data:
  duration: 30  # minutes (1-60)
  end_brightness: 0  # 0-100%, 0 = turn off at end
```

#### `beurer_daylight_lamps.stop_simulation`

Stop any running sunrise or sunset simulation.

```yaml
action: beurer_daylight_lamps.stop_simulation
target:
  entity_id: light.beurer_tl100
```

#### `beurer_daylight_lamps.set_alarm` (WL75 / WL90)

Configure an alarm slot with sunrise simulation (WL90: slots 0-2, WL75: slots 0-1).

```yaml
action: beurer_daylight_lamps.set_alarm
target:
  entity_id: light.beurer_wl90
data:
  slot: 0                    # Alarm slot 0, 1, or 2
  enabled: true
  hour: 7
  minute: 30
  days: "Mon,Tue,Wed,Thu,Fri"
  tone: 2                    # 0=Buzzer, 1=Radio, 2-11=Melody 1-10
  volume: 5
  snooze: 10                 # 1, 2, 5, 10, 20, or 30 minutes
  sunrise_enabled: true
  sunrise_time: 20           # Start 20 min before alarm
  sunrise_brightness: 50
```

#### `beurer_daylight_lamps.set_therapy_user`

Set the person a lamp's therapy minutes count for (same as the lamp's *Therapy user* select).

```yaml
action: beurer_daylight_lamps.set_therapy_user
data:
  entity_id: light.beurer_tl100
  person: person.alex
```

#### `beurer_daylight_lamps.send_raw_command` (expert, admin only)

Send raw protocol bytes to the lamp, for reverse engineering. See [docs/PROTOCOL.md](docs/PROTOCOL.md).

```yaml
action: beurer_daylight_lamps.send_raw_command
target:
  entity_id: light.beurer_tl100
data:
  command: "33 01 1E"  # timer value: white mode, 30 minutes
```

#### `beurer_daylight_lamps.sync_time`

Sync the lamp clock to Home Assistant's local time. This also happens on every connect and automatically once a day.

```yaml
action: beurer_daylight_lamps.sync_time
target:
  entity_id: light.beurer_wl75
```

## Requirements

| Component | Minimum version | Notes |
|---|---|---|
| Home Assistant Core | **2026.10.0** | Assist tools use HA's `ToolResult` (since 2026.10). On HA 2026.9 stay on v1.40.0, on HA 2025.12 – 2026.8 on v1.37.0. |
| Python | **3.14** | HA Core 2026.3+ requires Python 3.14. |
| Bluetooth | HA Bluetooth integration | Built-in BLE adapter or ESPHome BT proxy (active connections). Shelly BT proxies only scan passively and cannot connect to the lamp. |

> **Upgrading?** Make sure your Home Assistant Core is on **2026.10.0 or newer** before installing this version. HACS will hide the update on older HA installs. Users on HA 2026.9 can continue to use v1.40.0, on HA 2025.12 – 2026.8 v1.37.0, on HA ≤ 2025.11 v1.33.0.

## Installation

> **Note:** Restart Home Assistant after installation.

### HACS (recommended)

1. Open HACS in Home Assistant
2. Go to "Integrations"
3. Search for "Beurer Daylight Lamps"
4. Click "Download" and install

### Manual Installation

```bash
git clone https://github.com/moag1000/beurer_daylight_lamps
cd beurer_daylight_lamps
cp -r custom_components/beurer_daylight_lamps ~/.homeassistant/custom_components/
```

## Removal

1. Go to **Settings** → **Devices & Services**
2. Find the Beurer Daylight Lamps integration
3. Click the three dots menu → **Delete**
4. Restart Home Assistant
5. (Optional) Remove the integration folder from `custom_components/`

Deleting a lamp also deletes its stored therapy history. The Therapy Hub entry is removed together with the last lamp.

## Setup

### Automatic Discovery (recommended)

1. Turn on your Beurer lamp
2. Home Assistant will automatically detect the lamp via Bluetooth
3. A notification will appear - click "Configure"
4. The lamp will blink to confirm connection
5. Click "Submit" to complete setup

### Manual Setup

1. Go to **Settings** → **Devices & Services** → **Add Integration**
2. Search for "Beurer Daylight Lamps"
3. Select your lamp from the list or enter MAC address manually
4. The lamp will blink to confirm - click "Yes" if it blinked

### Reconfigure

To rename a lamp, open its entry and choose **Reconfigure**. The new name is saved and the lamp is reloaded; it does not blink.

### Options

**Settings** → **Devices & Services** → **Beurer Daylight Lamps** → **Configure**:

| Option | Default | Description |
|--------|---------|-------------|
| Daily light therapy goal | 30 min | Goal for the *Daily goal progress* / *Daily goal reached* entities (5-120 min). Same value as the *Daily light goal* number entity; changing either one updates the lamp. |
| Enable Adaptive Lighting by default | on | Initial state of the *Adaptive Lighting* switch for a newly added lamp. |
| Default therapy user | – | Person that therapy sessions are attributed to when none is selected on the lamp. |

Polling is adaptive (30 s while the light is on, 5 min while off, 60 s while unavailable, when it only checks whether the lamp is in range again), so there is no polling option. The lamp also pushes its state changes via Bluetooth notifications.

Therapy minutes (last 7 days) and the daily goal are stored per lamp and survive restarts and updates.

## Bluetooth Proxy Support

This integration works with ESPHome Bluetooth Proxies and local adapters. Home Assistant picks the connection path for every connect: the adapter or proxy with a good signal and a free connection slot, avoiding ones that failed recently. No configuration needed - just set up your proxies in Home Assistant.

Shelly Bluetooth proxies only scan passively: they see the lamp but cannot connect to it.

### ESP32 Bluetooth Proxy Setup (Important!)

> **⚠️ Critical**: The Beurer TL100 does **not** support BLE 5.0 PHY negotiation. Standard ESP32 Bluetooth Proxy configurations will fail with error `0x3e` (BLE_HCI_CONN_FAIL_ESTABLISH).

#### Hardware Compatibility

| ESP32 Variant | Works? | Notes |
|---------------|--------|-------|
| **ESP32-S3** | ✅ Yes | **Recommended** - Dual-core Xtensa, best WiFi/BLE coexistence |
| ESP32-WROOM-32 | ⚠️ Untested | Dual-core Xtensa, BLE 4.2 only, should work |
| ESP32-C3 | ❌ No | Single-core RISC-V, WiFi/BLE conflicts |
| ESP32-C6 | ❌ No | Single-core RISC-V, same issues as C3 |

**Why C3/C6 don't work:** Single-core RISC-V chips cannot handle WiFi and BLE simultaneously when the BLE connection requires frequent packet exchanges (like the TL100 does).

#### Required ESP-IDF Configuration

You **must** disable BLE 5.0 features in your ESPHome configuration:

```yaml
esp32:
  board: esp32-s3-devkitc-1
  variant: esp32s3
  framework:
    type: esp-idf
    version: recommended
    sdkconfig_options:
      # CRITICAL: Disable BLE 5.0 - TL100 doesn't support PHY negotiation
      CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n
      CONFIG_BT_BLE_42_FEATURES_SUPPORTED: y

      # WiFi/BLE Coexistence
      CONFIG_SW_COEXIST_ENABLE: y
      CONFIG_SW_COEXIST_PREFERENCE_BT: y
```

#### Complete ESPHome Example Configuration

```yaml
# ESP32-S3 Bluetooth Proxy for Beurer Daylight Lamps
# BLE 5.0 disabled - TL100 requires BLE 4.2 only

esphome:
  name: btproxy-beurer
  friendly_name: BT Proxy Beurer

esp32:
  board: esp32-s3-devkitc-1
  variant: esp32s3
  framework:
    type: esp-idf
    version: recommended
    sdkconfig_options:
      # CRITICAL: Disable BLE 5.0 for Beurer TL100 compatibility
      CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n
      CONFIG_BT_BLE_42_FEATURES_SUPPORTED: y

      # WiFi/BLE Coexistence (Dual-Core)
      CONFIG_SW_COEXIST_ENABLE: y
      CONFIG_SW_COEXIST_PREFERENCE_BT: y

      # BLE Connection Parameters
      CONFIG_BT_ACL_CONNECTIONS: "3"
      CONFIG_BT_GATT_MAX_SR_PROFILES: "8"

      # Dual-Core: Pin BT to Core 0
      CONFIG_BT_BLUEDROID_PINNED_TO_CORE: "0"

logger:
  level: DEBUG

api:
  encryption:
    key: !secret api_encryption_key

ota:
  - platform: esphome
    password: !secret ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: none

  ap:
    ssid: "BT-Proxy-Fallback"
    password: !secret fallback_password

captive_portal:

esp32_ble:

esp32_ble_tracker:
  scan_parameters:
    interval: 60ms
    window: 30ms
    active: true
    continuous: true

bluetooth_proxy:
  active: true
  cache_services: false
```

**Note:** Create a `secrets.yaml` file with your credentials:
```yaml
wifi_ssid: "YourWiFiNetwork"
wifi_password: "YourWiFiPassword"
api_encryption_key: "your-32-byte-base64-key"
ota_password: "your-ota-password"
fallback_password: "fallback-ap-password"
```

#### Troubleshooting ESP32 Proxy

| Problem | Solution |
|---------|----------|
| Error `0x3e` on connect | Missing `CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n` |
| Connection drops with C3/C6 | Switch to ESP32-S3 or WROOM-32 |
| Slow response | Enable `CONFIG_SW_COEXIST_PREFERENCE_BT: y` |
| Device not found | Increase `scan_parameters.window` to 50ms |

## Light Effects

The following effects are available (matching the Beurer LightUp app):

| Effect | Description |
|--------|-------------|
| Off | No effect |
| Random | Random color changes |
| Rainbow | Smooth rainbow cycle |
| Rainbow Slow | Slower rainbow cycle |
| Fusion | Color fusion effect |
| Pulse | Pulsing brightness |
| Wave | Wave-like transitions |
| Chill | Relaxing color changes |
| Action | Dynamic color changes |
| Forest | Green/nature tones |
| Summer | Warm summer colors |

## Blueprints

Three ready-to-use blueprints for common lighting scenarios. **Click the badge to import directly into Home Assistant!**

### Morning Light Therapy

[![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmoag1000%2Fbeurer_daylight_lamps%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbeurer_daylight_lamps%2Fmorning_light_therapy.yaml)

Wake up naturally with a sunrise simulation followed by bright light therapy.

- Gradual warm-to-cool transition (2700K -> 5300K)
- Configurable sunrise duration (0-30 min)
- Therapy session at full brightness (10-60 min), optionally ending early once the *Daily goal reached* sensor turns on
- Schedule: Workdays, weekends, or every day
- End behavior: Off, stay on, or switch to reading light

### Evening Wind Down

[![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmoag1000%2Fbeurer_daylight_lamps%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbeurer_daylight_lamps%2Fevening_wind_down.yaml)

Prepare for sleep by gradually dimming to warm light.

- Triggers at sunset or fixed time
- Gradual dimming over 15-120 minutes
- Warm light only (2700K) to avoid blue light
- Configurable start and end brightness

### Focus Work Session

[![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmoag1000%2Fbeurer_daylight_lamps%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fbeurer_daylight_lamps%2Ffocus_work_session.yaml)

Optimize your work environment with alerting cool light.

- Cool, alerting light (4000K-6500K configurable)
- Optional Pomodoro-style break reminders
- Work sessions from 15-120 minutes
- End with relaxing light or turn off

### Manual Installation

Alternatively, copy the blueprint files manually:

1. Download the YAML files from [`blueprints/automation/beurer_daylight_lamps/`](blueprints/automation/beurer_daylight_lamps/)
2. Copy to `config/blueprints/automation/beurer_daylight_lamps/` in your Home Assistant
3. Restart Home Assistant or reload automations

## Automation Triggers & Conditions

Besides the device triggers, the integration adds its own triggers and conditions to the automation editor (search for "Beurer"):

| Type | Name | Fires / tests when |
|------|------|--------------------|
| Trigger | Lamp timer finished | the auto-off timer ran out |
| Trigger | Lamp timer cancelled | a running timer was cancelled on the lamp |
| Trigger | Lamp sleep timer finished | the radio/music sleep timer of a WL75/WL90 ran out |
| Trigger | Sunrise / Sunset simulation finished | a simulation started by `start_sunrise` / `start_sunset` completed |
| Trigger | Light therapy session finished | a session started with *Start light therapy* ended and turned the lamp off |
| Trigger | Daily light therapy goal reached | the *Daily goal reached* sensor turns on |
| Condition | Daily light therapy goal reached | the daily goal is reached |
| Condition | Lamp is connected | the lamp is connected via Bluetooth |

```yaml
triggers:
  - trigger: beurer_daylight_lamps.sunrise_finished
    target:
      entity_id: event.bedroom_lamp_lamp_event
conditions:
  - condition: beurer_daylight_lamps.is_therapy_goal_reached
    target:
      entity_id: binary_sensor.bedroom_lamp_daily_goal_reached
actions:
  - action: notify.mobile_app_phone
    data:
      message: "Good morning, the sunrise is done."
```

The event triggers use the **Lamp event** entity; you can also trigger on it directly with a state trigger and its `event_type` attribute.

## Assist (Voice) Tools

Conversation agents using the Assist API (e.g. an LLM agent) get these tools for lamps whose light entity is exposed to Assist:

- **start sunrise** / **start sunset** with duration and profile / end brightness
- **stop simulation**
- **get therapy status**: minutes today and this week, daily goal, progress and whether a simulation is running

So you can say "Start a 20 minute sunrise on the bedroom lamp" or "Did I reach my light goal today?".

## Example Automations

### Wake-up Light with Preset

```yaml
automation:
  - alias: "Wake-up light"
    triggers:
      - trigger: time
        at: "06:30:00"
    conditions:
      - condition: workday
        country: DE
    actions:
      - action: beurer_daylight_lamps.apply_preset
        target:
          entity_id: light.beurer_tl100
        data:
          preset: energize
```

### Gradual Wake-up

```yaml
automation:
  - alias: "Gradual wake-up light"
    triggers:
      - trigger: time
        at: "06:30:00"
    actions:
      - action: light.turn_on
        target:
          entity_id: light.beurer_tl100
        data:
          color_temp_kelvin: 2700
          brightness: 25
      - delay: "00:05:00"
      - action: light.turn_on
        target:
          entity_id: light.beurer_tl100
        data:
          color_temp_kelvin: 4000
          brightness: 128
      - delay: "00:05:00"
      - action: light.turn_on
        target:
          entity_id: light.beurer_tl100
        data:
          color_temp_kelvin: 5300
          brightness: 255
```

### Evening Mood Light

```yaml
automation:
  - alias: "Evening mood light"
    triggers:
      - trigger: sun
        event: sunset
    actions:
      - action: beurer_daylight_lamps.apply_preset
        target:
          entity_id: light.beurer_tl100
        data:
          preset: sunset
```

### Light Therapy Session

```yaml
automation:
  - alias: "Morning light therapy"
    triggers:
      - trigger: time
        at: "07:00:00"
    actions:
      - action: beurer_daylight_lamps.apply_preset
        target:
          entity_id: light.beurer_tl100
        data:
          preset: daylight_therapy
      - delay: "00:30:00"
      - action: light.turn_off
        target:
          entity_id: light.beurer_tl100
```

## Data Updates & Communication

### How Data is Updated

This integration uses **Bluetooth Low Energy (BLE)** for communication:

- **State Updates**: The lamp sends BLE notifications when its state changes. These are processed in real-time. After every command the new state is pushed to Home Assistant right away, without waiting for the next poll.
- **Command Serialization**: Commands to one lamp run one after another (per-device lock), and only one connection attempt runs at a time, so automations, entities and polling cannot interleave packets.
- **RSSI Updates**: Signal strength is updated whenever the lamp sends a Bluetooth advertisement (typically every few seconds).
- **Adaptive Polling**: Periodic refresh ensures state consistency with intervals that adapt to device state:
  - 30 seconds when light is on (responsive updates)
  - 5 minutes when light is off (save resources)
  - 60 seconds when device unavailable (only checks whether the lamp is in range)
- **Command Timing**: Commands are rate-limited to 100ms minimum between sends to prevent overwhelming the device.
- **Mode Changes**: Mode switches (white <-> RGB) wait 500ms, plus a 1 s settle time before the next color, brightness or effect command, so the firmware does not crash.

### Latency Expectations

| Operation | Typical Latency |
|-----------|-----------------|
| On/Off | 100-300ms |
| Brightness change | 100-200ms |
| Color change | 150-300ms |
| Effect change | 200-500ms |
| Status update | Real-time (push) |

## Known Limitations

> **Note**: These are design constraints, not bugs.

1. **Timer cancels on mode switch**: The auto-off timer works in both White and RGB mode, but is automatically cancelled when switching between modes. This is hardware behavior.

2. **Bluetooth LED always on**: The lamp glows faintly or shows its Bluetooth LED while it is connected to Home Assistant. On lamps without alarm and radio, turn the *Keep connected* switch off to release the connection while the lamp is dark; commands then take a few seconds longer.

3. **Single connection**: The lamp can only maintain one BLE connection at a time. You cannot use the Beurer LightUp app while connected to Home Assistant.

4. **Connection after reboot**: Connection may fail a few times after Home Assistant reboots while the Bluetooth stack initializes. The integration will auto-reconnect.

5. **Light exposure tracking resets daily**: The therapy/exposure tracking resets at local midnight. Sessions of the last 7 days are kept (also across restarts); older history is not retained.

6. **Simulation requires connection**: Sunrise/sunset simulations send one step per minute over Bluetooth. If the connection drops, the simulation keeps its schedule and retries each step, so steps that do not reach the lamp are skipped. After 8 failed steps in a row (sunrise) or 5 (sunset) it stops.

7. **Color temperature approximation**: The lamp has no adjustable white. Color temperatures below 5000K are approximated with RGB and may vary slightly from true Kelvin values; 5000K and above use the fixed native white LEDs (about 5300K on the TL100).

8. **White brightness capped at 99%** (TL/WL90 protocol): Some device firmware versions switch to red/RGB mode when white brightness is set to exactly 100%. The integration caps white brightness at 99% to work around this firmware bug. The visual difference is imperceptible. The WL75 uses its own protocol and is not capped.

9. **WL75 differences**: The WL75 has no Bluetooth speaker and no fade setting, so those entities are not created, and it has 2 alarm slots instead of 3.

## Diagnostics

To download diagnostic information for troubleshooting:

1. Go to **Settings** → **Devices & Services**
2. Click on the Beurer Daylight Lamps integration
3. Click the three dots menu → **Download diagnostics**

The diagnostic file contains device state, connection info, and configuration (MAC address is redacted).

## Troubleshooting

### Lamp not discovered

1. Ensure the lamp is powered on and not connected to another device (e.g., Beurer LightUp app)
2. Check that your Home Assistant host has Bluetooth enabled
3. Move the lamp closer to your Home Assistant host (within 10 meters)
4. Try restarting the lamp by unplugging and plugging it back in
5. Check **Settings** → **System** → **Repairs** for any connection issues

### Connection keeps dropping

1. Check **Settings** → **System** → **Repairs**: the integration warns there when the signal stays at -85 dBm or weaker for 10 minutes, or when the lamp reconnects 6 times within an hour. The notice clears itself once the link is stable.
2. Check the signal strength sensor (enable it under the device's disabled entities)
3. If RSSI is below -80 dBm, move the lamp closer or use a Bluetooth adapter with better range
4. Ensure no other devices are interfering with Bluetooth (e.g., USB 3.0 devices near the adapter)
5. **Recommended**: Use an ESPHome Bluetooth Proxy for better range and reliability

### Lamp responds slowly

1. The integration limits commands to prevent overwhelming the BLE device
2. Multiple rapid commands may be queued (100ms minimum between commands)
3. This is normal behavior to ensure reliable communication

### Entity shows unavailable

1. The lamp may have lost Bluetooth connection
2. Check **Settings** → **System** → **Repairs** for repair issues
3. Try using the "Reconnect" button entity
4. Try turning the lamp off and on again
5. The integration will automatically try to reconnect

### Effects not showing correctly

1. Some effects only work at specific brightness levels
2. Try setting brightness to 100% first, then apply the effect
3. The "Off" effect disables all effects and returns to static color

## Debugging

Enable debug logging in `configuration.yaml`:

```yaml
logger:
  default: warn
  logs:
    custom_components.beurer_daylight_lamps: debug
```

For detailed debugging and reverse engineering information, see [CONTRIBUTING.md](CONTRIBUTING.md).

## BLE Protocol

For developers interested in the BLE protocol or contributing new features, see:
- [docs/PROTOCOL.md](docs/PROTOCOL.md) - BLE protocol documentation
- [CONTRIBUTING.md](CONTRIBUTING.md) - Development and reverse engineering guide

## Credits

Based on work by:
- [sysofwan/ha-triones](https://github.com/sysofwan/ha-triones)
- [deadolus/ha-beurer](https://github.com/deadolus/ha-beurer)
- [jmac83/ha-beurer](https://github.com/jmac83/ha-beurer)
- [Bellamonte/beurer_daylight_lamps](https://github.com/Bellamonte/beurer_daylight_lamps)

Thanks to everyone who contributed fixes and features:
- [@mike-vention](https://github.com/mike-vention): light state sync, native white handling, low brightness rounding, command serialization and BLE reconnect lifecycle fixes (v1.37.0, #6, #7, #8), power button and *Keep connected* (v1.42.0)
- [@BigDi](https://github.com/BigDi): WL75 Wake-up Light support with its own BLE protocol, alarm switches and time sync (v1.37.0, #9)

Thanks to everyone who reported bugs with a clear analysis:
- [@rickkdotnet](https://github.com/rickkdotnet): therapy minutes with native white light (#17)
- [@n-st](https://github.com/n-st): actions with a target (#18)

## License

This project is licensed under the MIT License.
