# Arduino App Lab applications

Import the ZIP files in `extras/app_lab/packages/` directly into Arduino App Lab.
Each package contains the application, its local bricks and required library.
The sketch profiles pin Arduino Zephyr1.1.0, RouterBridge0.4.4 and RPClite0.3.1.

| Application | Purpose |
|---|---|
| `NearbyDemo_App` | Nearby Interaction with Bluetooth handled by Linux |
| `UWB_UltdoaAnchor_App` | UL-TDoA receiving anchor |
| `UWB_UltdoaSyncAnchor_App` | UL-TDoA reference anchor |
| `UWB_UltdoaPositioningServer_App` | MQTT broker, positioning server and dashboard |

For UL-TDoA, start the server and save the receiver geometry before starting the
anchors. Use the same Wi-Fi network for every board and name the server
`truesensertls`. See each application's README for setup.
