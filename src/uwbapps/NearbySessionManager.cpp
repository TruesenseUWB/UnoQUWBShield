// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl

#include "NearbySessionManager.hpp"

namespace {

uint8_t hexNibble(char c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return 0;
}

std::vector<uint8_t> hexToBytes(const String &hex)
{
    std::vector<uint8_t> bytes;
    bytes.reserve(hex.length() / 2);

    for (size_t i = 0; i + 1 < hex.length(); i += 2)
        bytes.push_back((hexNibble(hex[i]) << 4) | hexNibble(hex[i + 1]));

    return bytes;
}

String bytesToHex(const std::vector<uint8_t> &bytes)
{
    static const char digits[] = "0123456789abcdef";
    String hex;
    hex.reserve(bytes.size() * 2);

    for (uint8_t byte : bytes)
    {
        hex += digits[(byte >> 4) & 0x0F];
        hex += digits[byte & 0x0F];
    }

    return hex;
}

bool nearbyBridgeConnect(String peerId)
{
    return NearbySessionManager::instance().handleBridgeConnect(peerId);
}

bool nearbyBridgeDisconnect(String peerId)
{
    return NearbySessionManager::instance().handleBridgeDisconnect(peerId);
}

String nearbyBridgeRx(String peerId, String dataHex)
{
    return NearbySessionManager::instance().handleBridgeRx(peerId, dataHex);
}

bool nearbyBridgePing(void)
{
    return true;
}

}

NearbySessionManager::NearbySessionManager() {
    SEMAPHORE_CREATE();
}

void NearbySessionManager::onConnect(NearbyDeviceEventHandler connectHandler)
{
    clientConnectionHandler = connectHandler;
}

void NearbySessionManager::onDisconnect(NearbyDeviceEventHandler disconnectHandler)
{
    clientDisconnectionHandler = disconnectHandler;
}

void NearbySessionManager::onSessionStop(NearbyDeviceEventHandler sessionStopHandler)
{
    sessionStoppedHandler = sessionStopHandler;
}

void NearbySessionManager::onSessionStart(NearbyDeviceEventHandler sessionStartHandler)
{
    sessionStartedHandler = sessionStartHandler;
}

bool NearbySessionManager::handleBridgeConnect(String peerId)
{
    NearbySession newSession(peerId);
    addSession(newSession);

    if (clientConnectionHandler)
        clientConnectionHandler(peerId);

    return true;
}

bool NearbySessionManager::handleBridgeDisconnect(String peerId)
{
    NearbySession &nearbySession = find(peerId);
    if (nearbySession.peer() == peerId && nearbySession.sessionState() != notCreated)
        handleStopSession(peerId);

    if (clientDisconnectionHandler)
        clientDisconnectionHandler(peerId);

    deleteSessionByPeer(peerId);
    return true;
}

String NearbySessionManager::handleBridgeRx(String peerId, String dataHex)
{
    std::vector<uint8_t> response = handleTLV(peerId, hexToBytes(dataHex));
    return bytesToHex(response);
}

void NearbySessionManager::notifySessionStarted(const String &peerId)
{
    if (sessionStartedHandler)
        sessionStartedHandler(peerId);
}

void NearbySessionManager::notifySessionStopped(const String &peerId)
{
    if (sessionStoppedHandler)
        sessionStoppedHandler(peerId);
}

bool NearbySessionManager::handleStopSession(const String &peerId)
{
    bool status = true;
    uwb::Status operation = uwb::Status::SUCCESS;
    NearbySession &nearbySession = find(peerId);

    SEMAPHORE_TAKE();
    delay(2000);
    while (nearbySession.sessionState() != notCreated)
    {
        switch (nearbySession.sessionState())
        {
        case notStarted:
            UWBHAL.Log_D("Deleting session: %04X", nearbySession.sessionHandle());
            nearbySession.stop();
            operation = nearbySession.deInit();

            if (operation == uwb::Status::SUCCESS || operation == uwb::Status::SESSION_NOT_EXIST)
            {
                nearbySession.sessionState(notCreated);
                status = true;
            }
            else
            {
                status = false;
            }
            break;

        case Started:
            UWBHAL.Log_D("Stopping session: %04X", nearbySession.sessionHandle());
            operation = nearbySession.stop();
            UWBHAL.Log_D("Stopped session with status: %04X", operation);

            if (operation == uwb::Status::SUCCESS || operation == uwb::Status::SESSION_NOT_EXIST)
            {
                nearbySession.sessionState(notStarted);
                status = true;
            }
            else
            {
                status = false;
            }
            break;

        default:
            UWBHAL.Log_E("Stop session wrong state: %d", nearbySession.sessionState());
            status = false;
            break;
        }
    }
    SEMAPHORE_GIVE();
    notifySessionStopped(peerId);
    return status;
}

bool NearbySessionManager::deleteSessionByPeer(const String &peerId)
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

std::vector<uint8_t> NearbySessionManager::handleTLV(const String &peerId, const std::vector<uint8_t> &data)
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

void NearbySessionManager::begin(const String &deviceName)
{
    bridgeDeviceName = deviceName;

    if (!Bridge)
        Bridge.begin();

    registerBridgeHandlers();
}

bool NearbySessionManager::registerBridgeHandlers(void)
{
    if (!bridgeInitialized)
    {
        if (!bridgeConnectRegistered)
            bridgeConnectRegistered = Bridge.provide("nearby_connect", nearbyBridgeConnect);
        if (!bridgeDisconnectRegistered)
            bridgeDisconnectRegistered = Bridge.provide("nearby_disconnect", nearbyBridgeDisconnect);
        if (!bridgeRxRegistered)
            bridgeRxRegistered = Bridge.provide("nearby_rx", nearbyBridgeRx);
        if (!bridgePingRegistered)
            bridgePingRegistered = Bridge.provide("nearby_ping", nearbyBridgePing);
        if (!bridgeConnectAliasRegistered)
            bridgeConnectAliasRegistered = Bridge.provide("nearby/connect", nearbyBridgeConnect);
        if (!bridgeDisconnectAliasRegistered)
            bridgeDisconnectAliasRegistered = Bridge.provide("nearby/disconnect", nearbyBridgeDisconnect);
        if (!bridgeRxAliasRegistered)
            bridgeRxAliasRegistered = Bridge.provide("nearby/rx", nearbyBridgeRx);
        if (!bridgePingAliasRegistered)
            bridgePingAliasRegistered = Bridge.provide("nearby/ping", nearbyBridgePing);

        bridgeInitialized = bridgeConnectRegistered
            && bridgeDisconnectRegistered
            && bridgeRxRegistered
            && bridgePingRegistered;
        if (!bridgeInitialized)
        {
            UWBHAL.Log_E(
                "Nearby bridge registration failed connect=%d disconnect=%d rx=%d ping=%d",
                bridgeConnectRegistered,
                bridgeDisconnectRegistered,
                bridgeRxRegistered,
                bridgePingRegistered);
            return false;
        }
    }

    Bridge.notify("nearby_begin", bridgeDeviceName);
    return true;
}

void NearbySessionManager::poll(void)
{
    if (!bridgeInitialized && Bridge)
        registerBridgeHandlers();
}

NearbySession &NearbySessionManager::find(const String &peerId)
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

bool NearbySessionManager::addSession(NearbySession &sess)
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

NearbySessionManager &NearbySessionManager::instance()
{
    static NearbySessionManager instance;
    return instance;
}

NearbySessionManager &UWBNearbySessionManager = NearbySessionManager::instance();
