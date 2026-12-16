# UWB Nearby Demo

This Arduino App Lab package combines the UNO Q MCU Nearby Interaction sketch
with a Linux-side RouterBridge proxy and a BLE host brick.

BLE advertising runs on the UNO Q Linux host through the `local:nearby_ble_host`
brick. The brick mounts the host system D-Bus socket so it can talk to BlueZ,
then forwards client events and payloads to the App Lab Python proxy on port
`8765`. The proxy sends those events to the MCU sketch through
`Arduino_RouterBridge`.

The advertised BLE name uses `TS_DCU150` plus the last three bytes of the board
MAC address, for example `TS_DCU150-A1B2C3`.
