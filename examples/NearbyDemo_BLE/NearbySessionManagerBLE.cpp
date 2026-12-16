// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl
//
// ArduinoBLE transport variant of UnoQUWBShield's NearbySessionManager.
// See NearbySessionManagerBLE.hpp for provenance.
//
// WHAT CHANGED vs UnoQUWBShield/src/uwbapps/NearbySessionManager.cpp
//   removed : Arduino_RouterBridge include, the four free bridge shims
//             (nearbyBridgeConnect/Disconnect/Rx/Ping), handleBridgeConnect,
//             handleBridgeDisconnect, handleBridgeRx, registerBridgeHandlers,
//             the Bridge.begin()/Bridge.provide() block and Bridge.notify().
//   added   : ArduinoBLE service/characteristic construction, BLE.begin(),
//             the three BLE event handlers, publishPayload(), BLE.poll().
//   kept    : hexNibble/hexToBytes/bytesToHex are DROPPED (they existed only to
//             marshal RPC strings; BLE carries raw bytes), everything else in
//             handleTLV / handleStopSession / find / addSession /
//             deleteSessionByPeer is byte-for-byte the original.
//
// LOCKING: the UnoQ original's SEMAPHORE_CREATE/TAKE/GIVE expand to {} — the
// FreeRTOS block at its .hpp:66-80 is inside #if 0. There is no locking in the
// shipping RouterBridge version. All session access here happens on the single
// thread that calls poll(), because ArduinoBLE dispatches its event handlers
// from inside BLE.poll(). No lock has been added; see the report.

#include "NearbySessionManagerBLE.hpp"

// ATT.mtu() is used only to explain a notify failure in the #EV line below.
#include "utility/ATT.h"

NearbySessionManagerBLE::NearbySessionManagerBLE()
    : nearbyService("48FE3E40-0817-4BB2-8633-3073689C2DBA"),
      accessoryConfigDataChar("95E8D9D5-D8EF-4721-9A4E-807375F53328", BLERead, 128),
      configService("6E400001-B5A3-F393-E0A9-E50E24DCCA9E"),
      rxCharacteristic("6E400002-B5A3-F393-E0A9-E50E24DCCA9E", BLEWrite | BLEWriteWithoutResponse, 128),
      txCharacteristic("6E400003-B5A3-F393-E0A9-E50E24DCCA9E", BLENotify, 128)
{
}

// ---------------------------------------------------------------- callbacks

void NearbySessionManagerBLE::onConnect(NearbyDeviceEventHandlerBLE connectHandler)
{
    clientConnectionHandler = connectHandler;
}

void NearbySessionManagerBLE::onDisconnect(NearbyDeviceEventHandlerBLE disconnectHandler)
{
    clientDisconnectionHandler = disconnectHandler;
}

void NearbySessionManagerBLE::onSessionStop(NearbyDeviceEventHandlerBLE sessionStopHandler)
{
    sessionStoppedHandler = sessionStopHandler;
}

void NearbySessionManagerBLE::onSessionStart(NearbyDeviceEventHandlerBLE sessionStartHandler)
{
    sessionStartedHandler = sessionStartHandler;
}

void NearbySessionManagerBLE::notifySessionStarted(const String &peerId)
{
    if (sessionStartedHandler)
        sessionStartedHandler(peerId);
}

void NearbySessionManagerBLE::notifySessionStopped(const String &peerId)
{
    if (sessionStoppedHandler)
        sessionStoppedHandler(peerId);
}

// --------------------------------------------------- advertising state machine
// Ported from Stella NearbySessionManager.cpp:77-112. BLE.setConnectable /
// advertise / stopAdvertise / millis() are all portable; nothing mbed-specific.

void NearbySessionManagerBLE::restartAdvertising()
{
    // ArduinoBLE stops advertising on connect, so it must be restarted
    // explicitly to accept further peers. Skipped while a teardown is settling.
    if (cleanupInProgress)
        return;

    BLE.setConnectable(true);
    BLE.advertise();

    nearbyLogEvent("advertising");
    Serial.print("on (");     Serial.print(numSessions);
    Serial.println(numSessions == 1 ? " phone)" : " phones)");
}

void NearbySessionManagerBLE::pauseAdvertisingForCleanup(unsigned long settleMs)
{
    cleanupInProgress = true;
    advertisingResumeAt = millis() + settleMs;
    BLE.setConnectable(false);
    BLE.stopAdvertise();

    nearbyLogEvent("advertising");
    Serial.print("paused (");  Serial.print(numSessions);
    Serial.println(numSessions == 1 ? " phone)" : " phones)");
}

void NearbySessionManagerBLE::resumeAdvertisingIfReady()
{
    if (!cleanupInProgress)
        return;
    if ((long)(millis() - advertisingResumeAt) < 0)
        return;

    cleanupInProgress = false;
    if (numSessions < maxSessions)
    {
        BLE.setConnectable(true);
        BLE.advertise();

        nearbyLogEvent("advertising");
        Serial.print("resumed (");  Serial.print(numSessions);
        Serial.println(numSessions == 1 ? " phone)" : " phones)");
    }
}

// ------------------------------------------------------- BLE event handlers
// Replaces nearby_connect / nearby_disconnect / nearby_rx.

void NearbySessionManagerBLE::blePeripheralConnectHandler(BLEDevice central)
{
    NearbySessionManagerBLE &mgr = NearbySessionManagerBLE::instance();
    String peerId = peerIdOf(central);

    // Stella :127-131. A phone arriving mid-teardown would issue UCI commands
    // while another session is still streaming; refuse it and let it retry
    // once the settle window closes.
    if (mgr.cleanupInProgress)
    {
        nearbyLogEvent("rejected");
        Serial.print("peer=");  Serial.print(peerId);
        Serial.println("  (cleanup window)");
        central.disconnect();
        return;
    }

    NearbySession newSession(peerId);
    if (!mgr.addSession(newSession))
    {
        UWBHAL.Log_W("addSession failed (duplicate or max sessions)");
        return;
    }
    mgr.connectedPeers++;

    if (mgr.clientConnectionHandler)
        mgr.clientConnectionHandler(peerId);

    // Stella :142-145. Restart advertising so additional phones can connect.
    if (mgr.numSessions < maxSessions)
        mgr.restartAdvertising();
}

void NearbySessionManagerBLE::blePeripheralDisconnectHandler(BLEDevice central)
{
    NearbySessionManagerBLE &mgr = NearbySessionManagerBLE::instance();
    String peerId = peerIdOf(central);

    // Stella :177. Pause new connections BEFORE teardown starts.
    mgr.pauseAdvertisingForCleanup(kReconnectSettleMs);

    NearbySession &nearbySession = mgr.find(peerId);
    if (nearbySession.peer() == peerId && nearbySession.sessionState() != notCreated)
        mgr.handleStopSession(peerId);

    mgr.deleteSessionByPeer(peerId);

    // Stella :189. Re-arm the settle window now that teardown has completed, so
    // a slow or retried teardown does not consume it. handleStopSession() is
    // now bounded and guaranteed to return, so this always runs and
    // resumeAdvertisingIfReady() always clears cleanupInProgress later --
    // advertising is never left off permanently.
    mgr.advertisingResumeAt = millis() + kReconnectSettleMs;

    if (mgr.clientDisconnectionHandler)
        mgr.clientDisconnectionHandler(peerId);

    if (mgr.connectedPeers > 0)
        mgr.connectedPeers--;
}

void NearbySessionManagerBLE::rxCharacteristicWritten(BLEDevice central, BLECharacteristic characteristic)
{
    NearbySessionManagerBLE &mgr = NearbySessionManagerBLE::instance();

    const uint8_t *raw = characteristic.value();
    int len = characteristic.valueLength();
    if (raw == nullptr || len <= 0)
        return;

    std::vector<uint8_t> data(raw, raw + len);
    std::vector<uint8_t> response = mgr.handleTLV(peerIdOf(central), data);

    mgr.publishPayload(central, response);
}

// Mirrors nearby_ble_host.py:294-308, except that the TX half is now a
// per-peer ATT notify instead of txCharacteristic.writeValue().
//
// FEASIBILITY PROBE: writeValue() on a BLENotify characteristic broadcasts to
// every subscribed central. nearbyBleNotifyPeer() hand-builds an ATT
// HANDLE_VALUE_NOTIFY PDU and sends it to one connection handle via
// HCI.sendAclPkt. On this board that reaches the radio through
// HCIVirtualTransportRPC -> RouterBridge -> Linux hci0, which is the thing
// being tested. With one phone the observable behaviour must be unchanged.
void NearbySessionManagerBLE::publishPayload(BLEDevice peer, const std::vector<uint8_t> &payload)
{
    if (payload.empty())
        return;

    // accessoryConfigDataChar is a single shared GATT value, so it is written
    // only when at most one session is active. With two or more phones, a
    // concurrent write would let one phone read the other's configuration.
    // (Stella :427-434, last-writer-wins hazard.)
    if (payload[0] == 0x01)
    {
        bool skip = (numSessions > 1);
        if (!skip)
        {
            accessoryConfigDataChar.writeValue(payload.data() + 1, (int)payload.size() - 1);
        }
        else
        {
            UWBHAL.Log_W("Skipping shared accessoryConfigData write (numSessions=%d, last-writer-wins hazard)",
                         numSessions);
        }

        nearbyLogEvent("accessory-cfg");
        Serial.print(skip ? "skipped (" : "written (");
        Serial.print(numSessions);
        Serial.println(skip ? " phones, shared value)"
                             : (numSessions == 1 ? " phone)" : " phones)"));
    }

    // Resolve the TX value handle once, as Stella does at
    // NearbySessionManager.cpp:59. Not valid until addService() has run.
    if (txValueHandle == 0)
        txValueHandle = nearbyBleValueHandle(txCharacteristic);

    bool ok = nearbyBleNotifyPeer(peer, txValueHandle, payload.data(), (int)payload.size());

    nearbyLogEvent("notify");
    Serial.print("peer=");
    Serial.print(peer.address());
    Serial.print("  ");
    Serial.print((int)payload.size());
    Serial.print(" bytes  ");
    Serial.print(ok ? "OK" : "FAILED");

    // nearbyBleNotifyPeer() collapses several distinct failures into `false`.
    // Re-derive which one, so a silent failure is diagnosable from the log.
    if (!ok)
    {
        if (txValueHandle == 0)
        {
            Serial.print(" (no value handle)");
        }
        else
        {
            uint16_t connHandle = nearbyBlePeerConnHandle(peer);
            if (connHandle == 0xffff)
            {
                Serial.print(" (no connection handle)");
            }
            else
            {
                uint16_t mtu = ATT.mtu(connHandle);
                if (mtu < 4)
                    mtu = 23;

                if ((int)payload.size() > (int)mtu - 3)
                {
                    Serial.print(" (MTU overflow, mtu=");
                    Serial.print(mtu);
                    Serial.print(")");
                }
                else
                {
                    Serial.print(" (ACL send failed)");
                }
            }
        }
    }

    Serial.println();
}

// ------------------------------------------------- unchanged session/TLV code

// BOUNDED TEARDOWN -- replaces the unconditional delay(2000).
// Ported from Stella NearbySessionManager.cpp:205-330.
//
// Each teardown state gets its own wall-clock deadline, re-armed whenever the
// state advances, so a slow but successful stop() cannot consume the budget
// deInit() needs -- which would stop the session without deinitialising it and
// leak the firmware slot. Every state is therefore guaranteed at least one
// attempt. The per-state attempt cap covers the case where the HAL returns
// immediately. Whichever limit trips first forces notCreated so the loop exits.
//
// Stella :213-215, quoted because the sizing rationale is not obvious:
//   kStopBudgetMs is not a fine-grained tuning knob: UWB_CMD_TIMEOUT is 2000 ms,
//   so any value below that means "allow one blocking attempt per state, then
//   bail". It is checked between UCI calls and cannot interrupt one in flight.
//
// WHAT THIS DOES NOT FIX: a single UCI call already in flight can still block
// for up to 2 s. The advertising pause -- not this budget -- is what protects
// the second phone.
bool NearbySessionManagerBLE::handleStopSession(const String &peerId)
{
    bool status = true;
    uwb::Status operation = uwb::Status::SUCCESS;
    NearbySession &nearbySession = find(peerId);

    const unsigned long kStopBudgetMs = 400;   // Stella :216
    const int kMaxStopRetries = 3;             // Stella :217
    unsigned long stateDeadline = millis() + kStopBudgetMs;
    int attempts = 0;
    // True once the Started branch has stopped this session in this call, which
    // makes the stop() in the notStarted branch redundant. Every UCI command
    // issued while another session is streaming is a chance to hit the HAL
    // SPI-write fault, so it is skipped in that case only. (Stella :220-223)
    bool alreadyStopped = false;
    const unsigned long fieldStartMs = millis();

    while (nearbySession.sessionState() != notCreated)
    {
        // Primary guard: per-state deadline, checked before issuing another UCI command.
        if ((long)(millis() - stateDeadline) >= 0)
        {
            UWBHAL.Log_E("teardown state budget %lums exceeded state=%d lastStatus=%d, forcing notCreated",
                         kStopBudgetMs, nearbySession.sessionState(), (int)operation);
            nearbySession.sessionState(notCreated);
            status = false;
            break;
        }

        switch (nearbySession.sessionState())
        {
        case notStarted:
            UWBHAL.Log_D("Deleting session: %04X", nearbySession.sessionHandle());
            if (!alreadyStopped)
            {
                uwb::Status preStop = nearbySession.stop();
                UWBHAL.Log_D("pre-deInit stop status=%d", (int)preStop);
            }
            operation = nearbySession.deInit();
            UWBHAL.Log_D("deInit status=%d", (int)operation);

            if (operation == uwb::Status::SUCCESS || operation == uwb::Status::SESSION_NOT_EXIST)
            {
                nearbySession.sessionState(notCreated);
                status = true;
                attempts = 0;
            }
            else if (++attempts >= kMaxStopRetries)
            {
                UWBHAL.Log_E("deInit attempt cap (%d) hit state=notStarted lastStatus=%d, forcing notCreated",
                             kMaxStopRetries, (int)operation);
                nearbySession.sessionState(notCreated);
                status = false;
            }
            else
            {
                status = false;
                delay(50); // let a transient SPI fault clear; avoid flooding the bus
            }
            break;

        case Started:
            UWBHAL.Log_D("Stopping session: %04X", nearbySession.sessionHandle());
            operation = nearbySession.stop();
            UWBHAL.Log_D("Stopped session with status: %d", (int)operation);

            if (operation == uwb::Status::SUCCESS || operation == uwb::Status::SESSION_NOT_EXIST)
            {
                nearbySession.sessionState(notStarted);
                status = true;
                attempts = 0;
                // Set on SUCCESS and on SESSION_NOT_EXIST: both mean the session
                // is no longer running, so the stop() in the notStarted branch
                // would be a pointless third UCI command.
                alreadyStopped = true;
                stateDeadline = millis() + kStopBudgetMs; // re-arm for deInit
            }
            else if (++attempts >= kMaxStopRetries)
            {
                UWBHAL.Log_E("stop attempt cap (%d) hit state=Started lastStatus=%d, forcing notCreated",
                             kMaxStopRetries, (int)operation);
                nearbySession.sessionState(notCreated);
                status = false;
            }
            else
            {
                status = false;
                delay(50);
            }
            break;

        default:
            UWBHAL.Log_E("Stop session wrong state: %d, forcing notCreated", nearbySession.sessionState());
            status = false;
            nearbySession.sessionState(notCreated);
            break;
        }
    }

    // NOTE: Stella follows this with UWB.scheduleSpiRecovery() when status is
    // false. That API is StellaUWB-only (UWB.hpp:98,165) and absent from
    // UnoQUWBShield, so there is no deferred-recovery path here. A failed
    // teardown is logged and nothing more.
    nearbyLogEvent("teardown");
    Serial.print("peer=");        Serial.print(peerId);
    Serial.print("  ");           Serial.print(millis() - fieldStartMs);
    Serial.print("ms  retries="); Serial.print(attempts);
    Serial.print("  state=");     Serial.print((int)nearbySession.sessionState());
    Serial.println(status ? "  OK" : "  FAILED");

    notifySessionStopped(peerId);
    return status;
}

bool NearbySessionManagerBLE::deleteSessionByPeer(const String &peerId)
{
    for (int i = 0; i < numSessions; ++i)
    {
        NearbySession *session = (NearbySession *)sessions[i];
        if (session->peer() != peerId)
            continue;

        delete session;
        for (int j = i; j < numSessions - 1; ++j)
            sessions[j] = sessions[j + 1];

        numSessions--;
        sessions[numSessions] = nullptr;
        return true;
    }

    return false;
}

std::vector<uint8_t> NearbySessionManagerBLE::handleTLV(const String &peerId, const std::vector<uint8_t> &data)
{
    std::vector<uint8_t> response;

    if (data.empty())
    {
        UWBHAL.Log_W("handleTLV data is empty");
        return response;
    }

    NearbySession &nearbySession = find(peerId);
    uint8_t *rawData = const_cast<uint8_t *>(data.data());

    switch (data[0])
    {
    case kMsg_ConfigureAndStart:
        nearbySession.sessionState(notStarted);
        if (nearbySession.deviceType() == Android)
        {
            if (nearbySession.startAndroid(rawData) == uwb::Status::SUCCESS)
            {
                response.push_back(kRsp_UwbDidStart);
                notifySessionStarted(peerId);
            }
            else
            {
                UWBHAL.Log_E("Could not start Android Nearby Session");
            }
        }
        else if (nearbySession.deviceType() == iOS)
        {
            UWBHAL.Log_Array_D("shareable data", rawData, data.size());

            if (nearbySession.startIOS(rawData) == uwb::Status::SUCCESS)
            {
                response.push_back(kRsp_UwbDidStart);
                notifySessionStarted(peerId);
            }
            else
            {
                UWBHAL.Log_E("Could not start IOS Nearby Session");
            }
        }
        else
        {
            UWBHAL.Log_E("Unknown platform detected");
        }
        break;

    case kMsg_Initialize_iOS:
        if (nearbySession.configIOS() == uwb::Status::SUCCESS)
        {
            uint8_t *config = nearbySession.config();
            response.assign(config, config + nearbySession.configLen());
        }
        break;

    case kMsg_Initialize_Android:
        if (nearbySession.configAndroid() == uwb::Status::SUCCESS)
        {
            uint8_t *config = nearbySession.config();
            response.assign(config, config + nearbySession.configLen());
        }
        else
        {
            UWBHAL.Log_E("Android config fail");
        }
        break;

    case kMsg_Stop:
        UWBHAL.Log_I("Received stop message");
        if (!handleStopSession(peerId))
            UWBHAL.Log_E("Stop session failed");
        response.push_back(kRsp_UwbDidStop);
        break;

    default:
        UWBHAL.Log_W("Unknown command, skipping");
        break;
    }

    return response;
}

bool NearbySessionManagerBLE::sessionInfoAt(int index, String &peerOut, uint32_t &handleOut)
{
    if (index < 0 || index >= numSessions)
        return false;

    NearbySession *sess = (NearbySession *)sessions[index];
    if (sess == nullptr)
        return false;

    peerOut = sess->peer();
    handleOut = sess->sessionHandle();
    return true;
}

NearbySession &NearbySessionManagerBLE::find(const String &peerId)
{
    NearbySession *tempSession;
    for (int i = 0; i < numSessions; i++)
    {
        tempSession = (NearbySession *)sessions[i];
        if (tempSession->peer() == peerId)
            return *(NearbySession *)sessions[i];
    }
    return emptyNearbySession;
}

bool NearbySessionManagerBLE::addSession(NearbySession &sess)
{
    if (find(sess.peer()).peer() == sess.peer())
        return true;

    if (numSessions >= maxSessions)
        return false;

    NearbySession *newSess = new NearbySession();
    newSess->sessionID(sess.sessionID());
    newSess->sessionType(sess.sessionType());
    newSess->peer(sess.peer());

    sessions[numSessions++] = newSess;
    return true;
}

// --------------------------------------------------------------- transport

void NearbySessionManagerBLE::begin(const char *deviceName)
{
    if (bleInitialized)
        return;

    while (!BLE.begin())
        UWBHAL.Log_E("starting Bluetooth Low Energy module failed!");

    BLE.setAdvertisedService(configService);

    configService.addCharacteristic(rxCharacteristic);
    configService.addCharacteristic(txCharacteristic);
    BLE.addService(configService);

    nearbyService.addCharacteristic(accessoryConfigDataChar);
    BLE.addService(nearbyService);

    BLE.setEventHandler(BLEConnected, blePeripheralConnectHandler);
    BLE.setEventHandler(BLEDisconnected, blePeripheralDisconnectHandler);
    rxCharacteristic.setEventHandler(BLEWritten, rxCharacteristicWritten);

    BLE.setLocalName(deviceName);
    BLE.setDeviceName(deviceName);

    bleInitialized = true;
}

void NearbySessionManagerBLE::poll(void)
{
    if (!bleInitialized)
        return;

    if (!advertising)
    {
        BLE.advertise();
        advertising = true;
    }

    // Stella :544. NOTE: Stella also calls UWB.pollRecovery() here; that API is
    // StellaUWB-only and absent from UnoQUWBShield, so it is not ported.
    resumeAdvertisingIfReady();

    BLE.poll();
}

NearbySessionManagerBLE &NearbySessionManagerBLE::instance()
{
    static NearbySessionManagerBLE inst;
    return inst;
}

NearbySessionManagerBLE &UWBNearbySessionManagerBLE = NearbySessionManagerBLE::instance();
