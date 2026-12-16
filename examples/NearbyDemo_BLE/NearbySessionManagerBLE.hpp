// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl
//
// ArduinoBLE transport variant of UnoQUWBShield's NearbySessionManager.
//
// Derived from:
//   UnoQUWBShield/src/uwbapps/NearbySessionManager.{hpp,cpp}   (session + TLV logic)
//   PortentaUWBShield/src/uwbapps/NearbySessionManager.cpp     (ArduinoBLE bring-up)
//
// The class is deliberately named NearbySessionManagerBLE, NOT
// NearbySessionManager: UnoQUWBShield.h:8 unconditionally includes
// uwbapps/NearbySessionManager.hpp, so the library's RouterBridge class is
// always in scope in any sketch that includes <UnoQUWBShield.h>. The two must
// not collide.
//
// Sessions remain keyed by a String peerId, exactly as in the UnoQ original.
// Under BLE the peerId is the central's BLE address. Keeping the key type
// unchanged is what allows handleTLV(), handleStopSession(), find(),
// addSession() and deleteSessionByPeer() to be carried over untouched.

#ifndef NEARBYSESSIONMANAGERBLE_HPP
#define NEARBYSESSIONMANAGERBLE_HPP

#include <Arduino.h>
#include <ArduinoBLE.h>
#include <vector>

#include <UnoQUWBShield.h>

#include "NearbyBlePeerNotify.hpp"

typedef void (*NearbyDeviceEventHandlerBLE)(String peerId);

// ---------------------------------------------------------------- log format
// Shared by the sketch and this class so every line lands in the same columns.
//
//   [ 42.5s] peer=72:dc:cf:c3:13:25  ranging=61  gap=198ms  rate=5.0/s  gap_avg=199ms  gap_max=210ms  dist=35cm
//   [ 42.5s] ble=up  phones=2
//   [ 22.8s] * connected      peer=5b:5c:02:09:d8:43
//
// One data row per connected peer, then a summary. What the interval columns
// mean, and how to read them against each other, is in the sketch header --
// this block only fixes the columns they print in.
//
// Data rows carry no marker; events are prefixed "* ". Grep '\* ' for events,
// 'ranging=' for the per-peer rows. Seconds are right-aligned to four whole
// digits so the columns stay put past 100 s and 1000 s.

inline void nearbyLogStamp()
{
    unsigned long ms = millis();
    unsigned long whole = ms / 1000UL;
    unsigned long tenth = (ms % 1000UL) / 100UL;

    Serial.print("[");
    if (whole < 1000UL) Serial.print(" ");
    if (whole < 100UL)  Serial.print(" ");
    if (whole < 10UL)   Serial.print(" ");
    Serial.print(whole);
    Serial.print(".");
    Serial.print(tenth);
    Serial.print("s] ");
}

inline void nearbyLogEvent(const char *name)
{
    nearbyLogStamp();
    Serial.print("* ");
    Serial.print(name);
    for (int i = (int)strlen(name); i < 14; i++)
        Serial.print(" ");
}

class NearbySessionManagerBLE : public UWBSessionManager_ {
public:
    NearbySessionManagerBLE();

    void onConnect(NearbyDeviceEventHandlerBLE connectHandler);
    void onDisconnect(NearbyDeviceEventHandlerBLE disconnectHandler);
    void onSessionStop(NearbyDeviceEventHandlerBLE sessionStopHandler);
    void onSessionStart(NearbyDeviceEventHandlerBLE sessionStartHandler);

    // --- transport-independent, carried over verbatim from the UnoQ original ---
    bool handleStopSession(const String &peerId);
    std::vector<uint8_t> handleTLV(const String &peerId, const std::vector<uint8_t> &data);
    bool deleteSessionByPeer(const String &peerId);
    NearbySession &find(const String &peerId);
    bool addSession(NearbySession &sess);

    // --- transport ---
    void begin(const char *deviceName);
    void poll(void);

    bool bleUp(void) const { return bleInitialized; }
    bool bleConnected(void) const { return connectedPeers > 0; }
    int  peerCount(void) const { return connectedPeers; }

    // Read-only enumeration of live sessions, for the sketch's per-peer data
    // rows. MUST be called from the uwb_loop thread only -- the same thread
    // that runs poll(), and therefore the only thread that mutates sessions[].
    // Never call these from the ranging callback: that runs on the HAL
    // notification thread and would race deleteSessionByPeer().
    int  sessionCount(void) const { return numSessions; }
    bool sessionInfoAt(int index, String &peerOut, uint32_t &handleOut);

    static NearbySessionManagerBLE &instance();

private:
    NearbySessionManagerBLE(NearbySessionManagerBLE const &) = delete;
    void operator=(NearbySessionManagerBLE const &) = delete;

    void notifySessionStarted(const String &peerId);
    void notifySessionStopped(const String &peerId);

    // Replaces the RouterBridge return-value path. Mirrors exactly what
    // nearby_ble_host.py:294-308 did with the value returned by nearby_rx:
    //   if payload[0] == 0x01 -> accessory config char = payload[1:]
    //   always                -> TX notify to THIS peer only
    void publishPayload(BLEDevice peer, const std::vector<uint8_t> &payload);

    static String peerIdOf(BLEDevice dev) { return dev.address(); }

    // --- advertising state machine, ported from Stella NearbySessionManager.cpp:77-112 ---
    // ArduinoBLE stops advertising on connect, so it must be restarted
    // explicitly for a second phone to find us. The pause exists because a
    // phone arriving mid-teardown would issue UCI commands while another
    // session is still streaming -- Stella :222-223 names that as a chance to
    // hit the HAL SPI-write fault.
    void restartAdvertising();
    void pauseAdvertisingForCleanup(unsigned long settleMs);
    void resumeAdvertisingIfReady();

    // --- ArduinoBLE event handlers (static: ArduinoBLE takes free functions) ---
    static void blePeripheralConnectHandler(BLEDevice central);
    static void blePeripheralDisconnectHandler(BLEDevice central);
    static void rxCharacteristicWritten(BLEDevice central, BLECharacteristic characteristic);

    NearbySession emptyNearbySession;

    NearbyDeviceEventHandlerBLE clientConnectionHandler = nullptr;
    NearbyDeviceEventHandlerBLE clientDisconnectionHandler = nullptr;
    NearbyDeviceEventHandlerBLE sessionStoppedHandler = nullptr;
    NearbyDeviceEventHandlerBLE sessionStartedHandler = nullptr;

    bool bleInitialized = false;
    bool advertising = false;
    int  connectedPeers = 0;

    // Cached ATT value handle for txCharacteristic, resolved lazily on first
    // notify. Same approach as Stella NearbySessionManager.cpp:59.
    uint16_t txValueHandle = 0;

    // Advertising state. Touched only from BLE event handlers and poll(), all
    // of which run on uwb_loop -- verified against Stella, where every touch of
    // these two is likewise BLE-context only. No lock needed.
    bool          cleanupInProgress = false;
    unsigned long advertisingResumeAt = 0;

    // Stella NearbySessionManager.hpp:175
    static const unsigned long kReconnectSettleMs = 1500;

    // Nearby GATT layout. UUIDs and properties are byte-identical to
    // PortentaUWBShield NearbySessionManager.cpp:262-266 and to
    // nearby_ble_host.py:40-45.
    BLEService       nearbyService;            // 48FE3E40-...
    BLECharacteristic accessoryConfigDataChar; // 95E8D9D5-...  BLERead
    BLEService       configService;            // 6E400001-...
    BLECharacteristic rxCharacteristic;        // 6E400002-...  BLEWrite | BLEWriteWithoutResponse
    BLECharacteristic txCharacteristic;        // 6E400003-...  BLENotify
};

extern NearbySessionManagerBLE &UWBNearbySessionManagerBLE;

#endif
