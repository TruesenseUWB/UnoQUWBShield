# Truesense RTLS Dashboard

This application runs the positioning server, MQTT broker and web dashboard on
an Arduino UNO Q. The UWB Shield is not required on the server board.

1. Name the server board `truesensertls` and start this application.
2. Open `http://<server-ip>/` and save all anchor IDs and XYZ positions.
3. Start the anchor applications and a compatible transmitting tag.

Geometry is published on `uwb/anchors/config`. Measurements arrive on
`uwb/synchronized`; the server computes positions and applies optional smoothing.
The dashboard manages geometry, positioning settings and localization output.
Configuration and broker data are persisted in the application's data volumes.

Each measurement contains exactly these five fields:

```json
{"anchor_id":"223344556677","tag_id":"aabbccddeeff","sync_id":"112233445566","frame_number":1,"rx_timestamp":1234567890123456}
```

`sync_id` identifies the reference clock. `rx_timestamp` is an unsigned 64-bit
integer in that clock's domain, at **15.65 ps per tick**; `frame_number` is an
unsigned 32-bit integer. The MCU checks model validity and the 5000 ms model
expiry before emitting measurements.

Endpoints:
- Dashboard: `http://<server-ip>/`
- MQTT: `<server-ip>:1883`
- Health: `http://<server-ip>/health`

The local MQTT broker allows anonymous access. Protect the deployment network
or configure authentication as appropriate.

Import the supplied ZIP into App Lab. The sketch profile pins Arduino
Zephyr1.1.0 and RouterBridge0.4.4.
