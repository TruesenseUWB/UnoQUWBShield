# Nearby BLE Host

Local custom container brick that starts the BLE GATT server for the Nearby
Interaction demo.

The brick talks to the host BlueZ service through the mounted system D-Bus
socket, advertises the Nearby accessory service, and forwards BLE client events
to the App Lab RouterBridge proxy on port `8765`.

The BLE name is based on the name requested by the sketch, then suffixed with
the last three bytes of the board MAC address.

The runtime entrypoint is `nearby_ble_host.py`; `__init__.py` is only a package
marker for App Lab brick discovery.
