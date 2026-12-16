// SPDX-License-Identifier: MIT
// Copyright (c) 2025 Truesense Srl

#ifndef NEARBYSESSIONMANAGER_HPP
#define NEARBYSESSIONMANAGER_HPP

#include <Arduino.h>
#include <Arduino_RouterBridge.h>
#include <vector>

#include "NearbySession.hpp"
#include "UWBSessionManager.hpp"
#include "hal/uwb_hal.hpp"

typedef void (*NearbyDeviceEventHandler)(String peerId);

class NearbySessionManager : public UWBSessionManager_ {
public:
    NearbySessionManager();

    void onConnect(NearbyDeviceEventHandler connectHandler);
    void onDisconnect(NearbyDeviceEventHandler disconnectHandler);
    void onSessionStop(NearbyDeviceEventHandler sessionStopHandler);
    void onSessionStart(NearbyDeviceEventHandler sessionStartHandler);

    bool handleStopSession(const String &peerId);
    std::vector<uint8_t> handleTLV(const String &peerId, const std::vector<uint8_t> &data);
    bool deleteSessionByPeer(const String &peerId);
    bool handleBridgeConnect(String peerId);
    bool handleBridgeDisconnect(String peerId);
    String handleBridgeRx(String peerId, String dataHex);

    void begin(const String &deviceName);
    void poll(void);
    bool registerBridgeHandlers(void);

    NearbySession &find(const String &peerId);
    bool addSession(NearbySession &sess);

    static NearbySessionManager& instance();

private:
    NearbySessionManager(NearbySessionManager const &) = delete;
    void operator=(NearbySessionManager const &) = delete;

    void notifySessionStarted(const String &peerId);
    void notifySessionStopped(const String &peerId);

    NearbySession emptyNearbySession;
    NearbyDeviceEventHandler clientConnectionHandler = nullptr;
    NearbyDeviceEventHandler clientDisconnectionHandler = nullptr;
    NearbyDeviceEventHandler sessionStoppedHandler = nullptr;
    NearbyDeviceEventHandler sessionStartedHandler = nullptr;
    bool bridgeInitialized = false;
    bool bridgeConnectRegistered = false;
    bool bridgeDisconnectRegistered = false;
    bool bridgeRxRegistered = false;
    bool bridgePingRegistered = false;
    bool bridgeConnectAliasRegistered = false;
    bool bridgeDisconnectAliasRegistered = false;
    bool bridgeRxAliasRegistered = false;
    bool bridgePingAliasRegistered = false;
    String bridgeDeviceName;

private:
#if 0
    SemaphoreHandle_t sess_sem = NULL;
    #define SEMAPHORE_CREATE()  { if (sess_sem == NULL) { sess_sem = xSemaphoreCreateBinary(); xSemaphoreGive(sess_sem); } }
    #define SEMAPHORE_TAKE()    { if (inISR()) { xSemaphoreTakeFromISR(sess_sem, &pxHigherPriorityTaskWoken); } else { xSemaphoreTake(sess_sem, 100);} }
    #define SEMAPHORE_GIVE()    { if (inISR()) { xSemaphoreGiveFromISR(sess_sem, &pxHigherPriorityTaskWoken); } else { xSemaphoreGive(sess_sem);} }
    BaseType_t pxHigherPriorityTaskWoken;
    static int inISR(void)
    {
        return (SCB->ICSR & SCB_ICSR_VECTACTIVE_Msk) != 0 ;
    }
#else
    #define SEMAPHORE_CREATE()  {}
    #define SEMAPHORE_TAKE()    {}
    #define SEMAPHORE_GIVE()    {}
#endif
};

extern NearbySessionManager &UWBNearbySessionManager;

#endif
