# ESPHome Bluetooth Proxy for Beurer Lamps

How to build an ESPHome Bluetooth proxy that can connect to a Beurer TL100 (and the other lamps of this integration). The main [README](../README.md#bluetooth-proxy-support) has the short version.

## The Problem

When an ESPHome Bluetooth proxy tries to connect to the TL100, the connection fails with:

```
ESP_GATTC_DISCONNECT_EVT, reason 0x3e
```

Error `0x3e` = `BLE_HCI_CONN_FAILED_ESTABLISH`: the BLE link layer connection could not be established.

## Root Cause

After debugging with btsnoop logs, a comparison with the BlueZ stack of a Raspberry Pi and several ESP32 variants:

**The Beurer TL100 does NOT support BLE 5.0 PHY negotiation.**

When the ESP32 tries to negotiate BLE 5.0 features (2M PHY, Coded PHY, etc.), the TL100 does not answer properly and the connection fails at the link layer.

## The Solution

Disable BLE 5.0 features in the ESP-IDF sdkconfig:

```yaml
esp32:
  framework:
    type: esp-idf
    version: recommended
    sdkconfig_options:
      CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n
      CONFIG_BT_BLE_42_FEATURES_SUPPORTED: y
```

This makes the ESP32 use BLE 4.2 only, which the TL100 supports.

## Hardware Compatibility

| ESP32 Variant | Architecture | Cores | TL100 Compatible | Notes |
|---------------|--------------|-------|------------------|-------|
| **ESP32-S3** | Xtensa LX7 | Dual | ✅ **Yes** | Recommended |
| ESP32-WROOM-32 | Xtensa LX6 | Dual | ⚠️ Untested | Should work (BLE 4.2 only) |
| ESP32-C3 | RISC-V | Single | ❌ **No** | Fails even with BLE 5.0 disabled |
| ESP32-C6 | RISC-V | Single | ❌ **No** | Fails even with BLE 5.0 disabled |

### ESP32-C3 and ESP32-C6

In our tests, ESP32-C3 and ESP32-C6 proxies could not hold a stable connection to the TL100 (error `0x3e`), even with BLE 5.0 disabled.

The likely reason is WiFi/BLE coexistence on the single-core RISC-V chips: both radios compete for the core, and the timing of the BLE connection suffers.

The built-in Bluetooth of the Home Assistant host (e.g. a Raspberry Pi) works fine with the TL100. The problem only affects ESPHome proxies on C3/C6.

### The proxy must make active connections

The proxy must support **active GATT connections** (`bluetooth_proxy: active: true`). Devices that only scan passively cannot control the lamp:

- ❌ **Shelly devices with Bluetooth**: scan passively, no GATT connections
- ❌ **Passive BLE scanners**: cannot open a connection
- ✅ **ESPHome Bluetooth Proxy** with `bluetooth_proxy: active: true`

## Working Configuration (ESP32-S3)

A complete template is in [`btproxy-beurer-example.yaml`](btproxy-beurer-example.yaml): copy it and add a `secrets.yaml`. The parts that matter:

```yaml
esp32:
  board: esp32-s3-devkitc-1
  variant: esp32s3
  framework:
    type: esp-idf
    version: recommended
    sdkconfig_options:
      # CRITICAL: Disable BLE 5.0 for TL100 compatibility
      CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n
      CONFIG_BT_BLE_42_FEATURES_SUPPORTED: y

      # WiFi/BLE Coexistence
      CONFIG_SW_COEXIST_ENABLE: y
      CONFIG_SW_COEXIST_PREFERENCE_BT: y

      # BLE Connection Parameters
      CONFIG_BT_ACL_CONNECTIONS: "3"
      CONFIG_BT_GATT_MAX_SR_PROFILES: "8"

      # Pin BT to Core 0
      CONFIG_BT_BLUEDROID_PINNED_TO_CORE: "0"

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: none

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

## TL100 Device Information

- **Address type:** public (`0x00`), not random, so no IRK is needed
- **Bonding:** not required (connects without pairing)
- **GATT:** standard BLE services plus a proprietary Beurer service with a write characteristic (`8b00ace7-eb0b-49b0-bbe9-9aee0a26e1a3`) and a notify characteristic (`0734594a-a8e7-4b1a-a6b1-cd5243059a57`)

The commands and notifications are documented in [docs/PROTOCOL.md](../docs/PROTOCOL.md).

## Debugging Tips

### Check if BLE 5.0 is the issue

1. Watch the ESPHome logs for `0x3e` errors
2. Repeated `ESP_GATTC_DISCONNECT_EVT, reason 0x3e` most likely means the BLE 5.0 PHY issue
3. Add `CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n` and rebuild

### Verify the connection works

A successful connection looks like:
```
[I][esp32_ble_client:111]: [0] [AA:BB:CC:DD:EE:FF] 0x00 Connecting
[I][esp32_ble_client:318]: [0] [AA:BB:CC:DD:EE:FF] Connection open
[I][esp32_ble_client:422]: [0] [AA:BB:CC:DD:EE:FF] Service discovery complete
[D][esp32_ble_client:197]: ESP_GATTC_WRITE_CHAR_EVT
[D][esp32_ble_client:197]: ESP_GATTC_NOTIFY_EVT
```

A failed connection looks like:
```
[I][esp32_ble_client:111]: [0] [AA:BB:CC:DD:EE:FF] 0x00 Connecting
[D][esp32_ble_client:354]: ESP_GATTC_DISCONNECT_EVT, reason 0x3e
```

## What We Tried (and didn't work)

1. **Adjusting connection intervals** (7.5ms → 30-50ms → 10ms): no effect
2. **Adding an IRK for address resolution**: not needed (the TL100 uses a public address)
3. **NimBLE stack parameters**: no effect on C3/C6
4. **Different scan parameters**: no effect
5. **WiFi/BLE coexistence tuning**: helped stability but did not fix `0x3e`

## Files

- [`btproxy-beurer-example.yaml`](btproxy-beurer-example.yaml): template for an ESP32-S3 proxy. Copy it and add your `secrets.yaml`.

## References

- [ESPHome Bluetooth Proxy](https://esphome.io/components/bluetooth_proxy.html)
- [ESP-IDF BLE Documentation](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-reference/bluetooth/index.html)
- [BLE Error Codes](https://www.bluetooth.com/specifications/specs/core-specification-5-3/) (Vol 1, Part F)
- [Beurer TL100 Manual](https://www.manualslib.com/manual/3743846/Beurer-Tl-100.html)

## Credits

Debugging performed in December 2025 with:
- btsnoop HCI log analysis of the Beurer LightUp Android app
- Raspberry Pi BlueZ stack comparison
- ESPHome 2025.12.0
- ESP-IDF 5.x

---

**TL;DR:** Use an ESP32-S3 with `CONFIG_BT_BLE_50_FEATURES_SUPPORTED: n` for the Beurer TL100.
