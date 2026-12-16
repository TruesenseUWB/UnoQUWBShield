# UL-TDoA reference anchor

This application uses `UWBUltdoaSyncAnchor` as the reference anchor of the
positioning system.

1. Start `UWB_UltdoaPositioningServer_App` on the board named `truesensertls`.
2. Save all anchor IDs and XYZ positions in its dashboard.
3. Run this app on the reference anchor and `UWB_UltdoaAnchor_App` on the other
   anchors. Start a compatible transmitting tag.

All boards must share the same Wi-Fi network. The broker is discovered at
`truesensertls.local`; set `MQTT_HOST` in
`bricks/board_net_identity/brick_compose.yaml` to use another address.

The app accepts its first valid geometry at startup. Save changed coordinates,
then restart the anchor application and MCU to apply them.

MQTT `uwb/synchronized` contains only `anchor_id`, `tag_id`, `sync_id`,
`frame_number` and `rx_timestamp` (reference-clock ticks of 15.65 ps).
The MCU checks model validity and expiry before emitting measurements.

Import the supplied ZIP into App Lab. It includes the library and pins Arduino
Zephyr1.1.0, RouterBridge0.4.4 and RPClite0.3.1.
