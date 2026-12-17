# Arduino Uno Q UWB Shield Library

This library provides support for the Arduino Uno Q UWB Shield, enabling Ultra-Wideband (UWB) communication capabilities for Arduino Uno Q boards.

## Overview

The Arduino Uno Q UWB Shield adds secure ranging and positioning capabilities to your Uno Q projects through Ultra-Wideband technology. This library provides the necessary software interface to utilize these features.

## Features

- Two-way ranging (TWR) support
- TDoA support
- Apple Nearby Interaction API with 3rd party devices support 
- Distance measurement between UWB devices
- Session management for multiple connections
- Configurable device roles (Controller/Controlee/etc)
- Comprehensive error handling
- Easy-to-use Arduino API

## Getting Started

For a comprehensive introduction to UWB technology and how to use this library, please refer to our [UWB Primer](./UWB%20Primer.md) guide.

## Requirements

- [Arduino UNO Q](https://docs.arduino.cc/hardware/uno-q) with the UNO Q UWB Shield
- The Arduino UNO Q board package (`arduino:zephyr`) 1.1.0
- The [Arduino_RouterBridge](https://github.com/arduino-libraries/Arduino_RouterBridge) library 0.4.4 or later
- The [ArduinoBLE](https://github.com/arduino-libraries/ArduinoBLE) library (only for the `NearbyDemo_BLE` example)

Most examples need a second UWB device as counterpart: either another UNO Q with the UWB Shield, or an [Arduino Stella](https://docs.arduino.cc/hardware/stella) running the [StellaUWB](https://github.com/Truesense-it/StellaUWB) library.

## 3D-printable enclosure

An optional prototype enclosure and adjustable support for Arduino UNO Q with a Truesense DCU150 shield are available in [UnoQUWBShield-Enclosure](https://github.com/TruesenseUWB/UnoQUWBShield-Enclosure).

The enclosure designs are governed by their own prototype license, not the MIT license of this software repository.

## Installation

### Arduino IDE

1. Install the Arduino UNO Q board package version **1.1.0** from Boards Manager.
2. Download this repository as a source ZIP (**Code > Download ZIP** on GitHub).
3. Select **Sketch > Include Library > Add .ZIP Library...** and choose that ZIP.
4. From Library Manager, install **Arduino_RouterBridge 0.4.4**. Install
   **ArduinoBLE 2.1.0** as well to run `NearbyDemo_BLE`.

### Arduino CLI

Install the board package and example dependencies:

```sh
arduino-cli core install arduino:zephyr@1.1.0
arduino-cli lib install Arduino_RouterBridge@0.4.4 ArduinoBLE@2.1.0
arduino-cli config dump
```

Extract the repository into `libraries/UnoQUWBShield` under the sketchbook path
shown as `directories.user` by `config dump`. The resulting folder must directly
contain `library.properties`, `src/` and `examples/`.

### Arduino App Lab

Import the ZIP files from `extras/app_lab/packages/` directly into App Lab.
They already include UnoQUWBShield and declare their dependencies; do not install
the library separately for these applications.

## Examples

### Sketches

After installation, you can find these examples in the Arduino IDE under **File > Examples > UnoQUWBShield**.

| Example | What it shows | Counterpart |
|---|---|---|
| `UWB_RangingController` | Two-way ranging as the controller (initiator), which starts every ranging round | UNO Q running `UWB_RangingControlee`, or Stella running `UWB_RangingControlee` |
| `UWB_RangingControlee` | Two-way ranging as the controlee (responder), which answers the controller | UNO Q running `UWB_RangingController`, or Stella running `UWB_Tracker` |
| `UWB_OneToMany` | Multicast ranging: one controller measures the distance to up to four controlees in one session | Up to 4 Stella boards running `UWB_MulticastResponder`, each with its own address |
| `UWB_MultiSessionAnchor` | An anchor that tracks two tags at the same time, each in its own session | 2 tags: UNO Q or Stella running `UWB_MultiSessionTag1`. Change the second one to session ID `0x222222`, address `0x4444`, destination `0x3333` and preamble code 11. |
| `UWB_MultiSessionTag1` | Tag 1 of the multi-session setup | UNO Q running `UWB_MultiSessionAnchor` |
| `NearbyDemo_BLE` | Nearby Interaction with a phone, with Bluetooth® Low Energy handled on the MCU by ArduinoBLE | UWB-enabled iPhone or Android phone with a compatible app (see below) |

The Stella counterparts are examples of the StellaUWB library. The session parameters (session ID, addresses, preamble code) of each pair already match.

To run a sketch:

1. Upload the example to the UNO Q.
2. Upload the counterpart example to the second board.
3. Open the Serial Monitor (or the App Lab console) to see the measured distances.

> [!WARNING]
> `NearbyDemo_BLE` and the `NearbyDemo_App` application use the same Bluetooth® controller of the UNO Q. Stop `NearbyDemo_App` before uploading `NearbyDemo_BLE`, otherwise `BLE.begin()` never returns.

### Arduino App Lab applications

These applications consist of an MCU sketch and a Linux-side Python application. Import the ZIP files from [`extras/app_lab/packages/`](extras/app_lab/packages/) into Arduino App Lab. The packages are built for `arduino:zephyr` 1.1.0.

| Application | Runs on | What it does |
|---|---|---|
| [`NearbyDemo_App`](extras/app_lab/NearbyDemo_App/) | 1 UNO Q with UWB Shield | Nearby Interaction with a phone. Bluetooth® Low Energy runs on the Linux side; the board advertises as `TS_DCU150-XXXXXX` (last three bytes of its MAC address). |
| [`UWB_UltdoaPositioningServer_App`](extras/app_lab/UWB_UltdoaPositioningServer_App/) | 1 UNO Q (the UWB Shield is not used) | Positioning server: MQTT broker, RTLS engine and web dashboard on port 80 |
| [`UWB_UltdoaSyncAnchor_App`](extras/app_lab/UWB_UltdoaSyncAnchor_App/) | 1 UNO Q with UWB Shield | UL-TDoA sync anchor: the reference the other anchors synchronize to |
| [`UWB_UltdoaAnchor_App`](extras/app_lab/UWB_UltdoaAnchor_App/) | 1 UNO Q with UWB Shield per anchor | UL-TDoA anchor: forwards the received tag timestamps to the positioning server over MQTT |

**Phone apps for Nearby Interaction** (`NearbyDemo_App` and `NearbyDemo_BLE`): [NXP Trimensions AR](https://apps.apple.com/us/app/nxp-trimensions-ar/id1606143205) and [Qorvo Nearby Interaction](https://apps.apple.com/us/app/qorvo-nearby-interaction/id1615369084) (iOS), the [NXP Android demo](https://github.com/nxp-uwb/UWBJetpackExample) and the [Truesense Android demo](https://github.com/Truesense-it/TSUwbDemo-Android).

**Setting up a UL-TDoA positioning system:**

1. Run `UWB_UltdoaPositioningServer_App` on one UNO Q named `truesensertls`.
2. Open `http://<server-ip>/` and save all anchor IDs and XYZ positions.
3. Run `UWB_UltdoaSyncAnchor_App` on the reference anchor and
   `UWB_UltdoaAnchor_App` on the other anchors. Use the same Wi-Fi network.
   The broker is discovered at `truesensertls.local`; override `MQTT_HOST` in
   `bricks/board_net_identity/brick_compose.yaml` to use another address.
4. Start Arduino Stella tags running the StellaUWB `UWB_Ultdoatag` example.

The applications accept their first valid geometry at startup. Save changed
coordinates, then restart the anchor applications and MCUs to apply them.

### UL-TDoA session classes

Pass receiver geometry to the session constructor, then initialize and start it:

```cpp
UWBAnchorPosition positions[] = {
    {0x112233445566ULL, 0.0, 0.0, 1.8},
    {0x223344556677ULL, 7.0, 0.0, 1.8},
    {0x334455667788ULL, 7.0, 5.0, 1.8},
    {0x445566778899ULL, 0.0, 5.0, 1.8}
};
UWBAnchorGeometry geometry{positions, 4};
UWBUltdoaAnchor anchor(sessionId, srcAddr, geometry);
// Reference role: UWBUltdoaSyncAnchor anchor(sessionId, srcAddr, geometry);
UWB.registerRangingCallback(rangingHandler);
auto status = anchor.init();
if (status == uwb::Status::SUCCESS) status = anchor.start();
```

Geometry must include this anchor's source address and contain valid XYZ
coordinates in metres. Keep the position storage alive until `init()`, which
validates and copies it. Invalid geometry returns `uwb::Status::INVALID_PARAM`.

The callback receives `UWBRangingData`. For UL-TDoA, `tdoaMeasure()[0].rx_timestamp`
is expressed in the reference anchor's time domain, with result metadata in
`clock`. The app forwards this measurement directly to the positioning server using the
[MQTT measurement format](extras/app_lab/UWB_UltdoaPositioningServer_App/README.md).
Timestamps use reference-clock ticks of 15.65 ps. The MCU checks model validity
and expiry before emitting measurements.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE.txt) file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Support

For technical support and questions:
- Create an issue on GitHub
- Visit the [Arduino Forum](https://forum.arduino.cc/)

## Copyright

Copyright (c) 2025 Truesense Srl
