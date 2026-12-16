/**
 * Nearby Interaction on the Arduino UNO Q -- BLE on the MCU via ArduinoBLE.
 *
 * WHAT THIS IS
 * ------------
 * An alternative transport for the Nearby demo. The shipped NearbyDemo_App
 * runs the GATT server on the Linux side (host_service/nearby_ble_host.py via
 * BlueZ/bless, proxied over RouterBridge); this sketch runs it on the MCU with
 * ArduinoBLE instead. Both paths remain in the library -- this one does not
 * replace the other.
 *
 * The 5 GATT UUIDs and their properties are byte-identical to the Python host
 * service and to the Stella/Portenta implementations, so the same phone apps
 * work unchanged:
 *
 *   48FE3E40-0817-4BB2-8633-3073689C2DBA  nearby service
 *   95E8D9D5-D8EF-4721-9A4E-807375F53328  accessory config   (read)
 *   6E400001-B5A3-F393-E0A9-E50E24DCCA9E  config service
 *   6E400002-B5A3-F393-E0A9-E50E24DCCA9E  RX  (write | write w/o response)
 *   6E400003-B5A3-F393-E0A9-E50E24DCCA9E  TX  (notify)
 *
 * ===========================================================================
 *  STOP THE PYTHON HOST SERVICE FIRST
 * ===========================================================================
 *  nearby_ble_host.py owns hci0. ArduinoBLE on the UNO Q reaches the radio
 *  through HCIVirtualTransportRPC, which calls HCI.begin("hci0") over
 *  RouterBridge. If that service is still running, BLE.begin() never returns.
 *
 *  Before flashing:
 *      stop the NearbyDemo_App App Lab package, or
 *      pkill -f nearby_ble_host.py
 *  and confirm hci0 is free (hciconfig / bluetoothctl list).
 * ===========================================================================
 *
 * WHY THE SOURCES LIVE IN THIS FOLDER
 * -----------------------------------
 * NearbySessionManagerBLE.* and NearbyBlePeerNotify.* sit here rather than in
 * src/ because library.properties sets precompiled=true: Arduino links the
 * prebuilt libUWBShieldApiZephyr.a and never compiles .cpp files under src/,
 * so a definition placed there never reaches the linker. The trade-off is that
 * these four files are not shared -- a second BLE-using example would have to
 * duplicate them.
 *
 * DEPENDENCY
 * ----------
 * Requires the ArduinoBLE library (tested with 2.1.0).
 *
 * MULTI-PHONE
 * -----------
 * Several phones can range simultaneously. Each gets its own TX notify: a
 * plain writeValue() on a notify characteristic broadcasts to every subscribed
 * central, so NearbyBlePeerNotify sends the ATT PDU to one connection handle.
 *
 * CAVEAT -- shared accessory config. The accessory-config characteristic is a
 * single GATT value. With two or more phones connected it is NOT written, to
 * avoid one phone reading another's configuration; the log shows
 * "accessory-cfg  skipped". The same limitation exists in the Stella version.
 *
 * KNOWN GAP
 * ---------
 * UnoQUWBShield has no scheduleSpiRecovery/pollRecovery (those are StellaUWB
 * only), so a failed teardown is logged and nothing more -- there is no
 * deferred HAL reset on this board.
 *
 * LOG FORMAT
 * ----------
 *   [ 42.5s] peer=72:dc:cf:c3:13:25  ranging=61  gap=198ms  rate=5.0/s  gap_avg=199ms  gap_max=210ms  dist=35cm
 *   [ 42.5s] peer=56:33:2d:bf:86:98  ranging=61  gap=396ms  rate=5.0/s  gap_avg=201ms  gap_max=396ms  dist=19cm
 *   [ 42.5s] ble=up  phones=2
 *   [ 22.8s] * connected      peer=5b:5c:02:09:d8:43
 *
 * One data row per connected peer, then a summary. Counters are per session,
 * so the intervals are that session's own and dist is that phone's distance.
 *
 *   gap      interval between the last two notifications -- ONE sample
 *   rate     notifications/s, from the count delta over the row interval
 *   gap_avg  mean interval since the previous row
 *   gap_max  largest interval since the previous row
 *
 * Reading them together:
 *
 *   rate      did the stream actually slow down? Counted, not inferred from
 *             the intervals, so it is an independent check on them.
 *   gap_avg   the same fact expressed as an interval; it should track
 *             1000/rate. If it does not, the samples are not covering the
 *             window and neither number should be trusted.
 *   gap_max   against gap_avg, says whether a slowdown was uniform:
 *               ~= gap_avg      evenly spaced -- a real interval change
 *               ~= 2 x gap_avg  one late arrival, the rest on schedule
 *
 * gap is what the log used to print on its own. The second row above shows
 * why one sample is not enough: it reads 396 ms while the stream itself
 * never left 5/s. "-" means no samples yet this row.
 *
 * Data rows carry no marker, events are prefixed "* ".
 *
 * Tested phone apps: NXP Trimensions AR, Qorvo Nearby Interaction,
 * Truesense / NXP Android demos.
 */

#include <ArduinoBLE.h>

extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>
#include "NearbySessionManagerBLE.hpp"

#define DEVICE_NAME "TS_DCU150"

// --- per-session ranging counters -------------------------------------------
//
// These were single shared globals. With two phones that was wrong: the row
// showed whichever phone sent the last notification, so dist oscillated
// between two real distances and looked like noise, and gap_ms measured the
// interval between interleaved streams (~89 ms) rather than one session's true
// rate (~198 ms).
//
// Keyed on sessionHandle, because that is the only peer identity the ranging
// notification carries (UWBRangingData::sessionHandle(), UWBRangingData.hpp:78).
// The handle -> BLE address lookup is deliberately NOT done here: this callback
// runs on the HAL notification thread, and walking sessions[] would race
// deleteSessionByPeer() on the BLE side. The lookup happens at print time on
// uwb_loop instead; see the data-row block in uwb_loop().
//
// Fixed array, no allocation, one writer (this callback) and one reader (the
// print). Slots are scalars, so a torn read can only misprint one row once.

#define MAX_TRACKED_PEERS 5   // matches UWBSessionManager_::maxSessions

// gapMs alone could not tell three things apart: real notification loss (rate
// halves), a single late arrival (rate unchanged, one sample high), and iOS
// renegotiating the interval (rate and mean move together). It holds ONE
// delta -- the last two notifications before the row printed -- so any of the
// three can make it read 396 ms. The accumulators below give the mean and the
// worst case over the whole second, and the row derives the rate separately
// from the notification count so the two are independent measurements of the
// same stream.
//
// gapSum/gapCount/gapMax are written on the HAL thread and zeroed by the row
// on uwb_loop. The += is not atomic against that zeroing, so a reset landing
// between the HAL's read and write loses one sample into the next window. That
// cannot manufacture or mask any of the three signatures -- they are shapes
// held across many rows, not single values -- and it is the same read-side
// reset already used by statsResetForPeer(). No lock.

struct PeerStats {
    volatile uint32_t handle;    // 0 = free slot
    volatile uint32_t ntf;
    volatile uint32_t lastMs;
    volatile uint32_t gapMs;     // most recent interval, one sample
    volatile uint32_t gapSum;    // \ drained and zeroed by the row,
    volatile uint32_t gapCount;  //  > so they cover exactly one print
    volatile uint32_t gapMax;    // /  interval
    volatile uint16_t distCm;

    // Read side only (uwb_loop): the previous row's notification count and
    // the time it was taken. The rate is their delta, computed from ntf rather
    // than from the gap values so it stays an independent measurement.
    uint32_t ntfPrev;
    uint32_t rowMs;
};

static PeerStats g_stats[MAX_TRACKED_PEERS];
static volatile uint32_t g_measCount = 0;

// Find the slot for this session handle, claiming a free one if needed.
static PeerStats *statsFor(uint32_t handle)
{
    for (int i = 0; i < MAX_TRACKED_PEERS; i++)
        if (g_stats[i].handle == handle)
            return &g_stats[i];

    for (int i = 0; i < MAX_TRACKED_PEERS; i++)
    {
        if (g_stats[i].handle == 0)
        {
            g_stats[i].handle = handle;
            g_stats[i].ntf = 0;
            g_stats[i].lastMs = 0;
            g_stats[i].gapMs = 0;
            g_stats[i].gapSum = 0;
            g_stats[i].gapCount = 0;
            g_stats[i].gapMax = 0;
            g_stats[i].distCm = 0;
            // ntfPrev/rowMs are not touched here: they belong to uwb_loop, and
            // a slot is only ever claimed once (nothing sets handle back to 0),
            // so their static zero-initialisation still holds at this point.
            return &g_stats[i];
        }
    }
    return nullptr;   // more sessions than slots; drop the extra
}

// Read-side lookup, called on uwb_loop.
static PeerStats *statsPeek(uint32_t handle)
{
    for (int i = 0; i < MAX_TRACKED_PEERS; i++)
        if (g_stats[i].handle == handle)
            return &g_stats[i];
    return nullptr;
}

// Zero a peer's counters when its session starts, so a phone that disconnects
// and comes back begins from scratch instead of resuming the previous
// session's totals. Slots are keyed on sessionHandle and the handle survives a
// reconnect, so without this statsFor() finds the stale slot and keeps
// counting -- measured: 249 before the drop, 260 straight after.
//
// THREAD: uwb_loop. sessionStarted() is reached from handleTLV() <-
// rxCharacteristicWritten() <- BLE.poll(), all on this thread. Never the HAL
// notification thread.
//
// Only the counter fields are touched, never `handle`, so slot ownership stays
// single-writer (claimed by statsFor() on the HAL side). If no slot exists yet,
// nothing is done: statsFor() will claim one already zeroed.
//
// Zeroing ntfPrev/rowMs is what stops the first row of a new session reporting
// a rate computed against the old session's count; the row's rowMs == 0 guard
// then prints "-" until there is an interval to divide by.
static void statsResetForPeer(const String &peerId)
{
    int n = UWBNearbySessionManagerBLE.sessionCount();
    for (int i = 0; i < n; i++)
    {
        String p;
        uint32_t handle = 0;
        if (!UWBNearbySessionManagerBLE.sessionInfoAt(i, p, handle))
            continue;
        if (p != peerId)
            continue;

        PeerStats *st = statsPeek(handle);
        if (st != nullptr)
        {
            st->ntf = 0;
            st->lastMs = 0;
            st->gapMs = 0;
            st->gapSum = 0;
            st->gapCount = 0;
            st->gapMax = 0;
            st->distCm = 0;
            st->ntfPrev = 0;
            st->rowMs = 0;
        }
        return;
    }
}

// Bring-up steps with no extra fields. Formatting helpers live in
// NearbySessionManagerBLE.hpp so the sketch and the manager share columns.
static void ev(const char *step)
{
    nearbyLogEvent(step);
    Serial.println();
}

// Events that carry a peer address.
static void evPeer(const char *step, const String &peerId)
{
    nearbyLogEvent(step);
    Serial.print("peer=");
    Serial.println(peerId);
}

// ---------------------------------------------------------------- UWB side

void rangingHandler(UWBRangingData &rangingData)
{
    PeerStats *st = statsFor(rangingData.sessionHandle());
    if (st == nullptr)
        return;

    uint32_t now = millis();
    if (st->lastMs == 0)
    {
        st->gapMs = 0;                  // first notification: no interval yet,
    }                                   // and nothing to accumulate
    else
    {
        uint32_t gap = now - st->lastMs;
        st->gapMs = gap;
        st->gapSum += gap;
        st->gapCount++;
        if (gap > st->gapMax)
            st->gapMax = gap;
    }
    st->lastMs = now;
    st->ntf++;

    if (rangingData.measureType() != (uint8_t)uwb::MeasurementType::TWO_WAY)
        return;

    RangingMeasures twr = rangingData.twoWayRangingMeasure();
    for (int j = 0; j < rangingData.available(); j++)
    {
        if (twr[j].status == 0 && twr[j].distance != 0xFFFF)
        {
            st->distCm = twr[j].distance;
            g_measCount++;
        }
    }
}

// ------------------------------------------------------- Nearby callbacks

void clientConnected(String peerId)    { evPeer("connected",     peerId); }
void clientDisconnected(String peerId) { evPeer("disconnected",  peerId); }
void sessionStarted(String peerId)     { statsResetForPeer(peerId); evPeer("session start", peerId); }
void sessionStopped(String peerId)     { evPeer("session stop",  peerId); }

// ------------------------------------------------------------- UWB thread

static void uwb_loop(void *p1, void *p2, void *p3)
{
    (void)p1;
    (void)p2;
    (void)p3;

    Serial.println();
    Serial.println("# =========================================================");
    Serial.println("# UNO Q Nearby Interaction -- ArduinoBLE transport");
    Serial.println("# STOP nearby_ble_host.py before running: it holds hci0");
    Serial.println("# data rows: ranging / gap / rate / gap_avg / gap_max / dist");
    Serial.println("# events:    prefixed with *");
    Serial.println("# =========================================================");

    ev("uwb begin");
    UWB.registerRangingCallback(rangingHandler);
    UWB.begin(Serial);
    while (UWB.state() != 0)
        delay(10);
    ev("uwb ready");

    UWBNearbySessionManagerBLE.onConnect(clientConnected);
    UWBNearbySessionManagerBLE.onDisconnect(clientDisconnected);
    UWBNearbySessionManagerBLE.onSessionStart(sessionStarted);
    UWBNearbySessionManagerBLE.onSessionStop(sessionStopped);

    ev("ble begin");
    UWBNearbySessionManagerBLE.begin(DEVICE_NAME);
    ev("ble ready");
    nearbyLogEvent("advertising");
    Serial.println("as " DEVICE_NAME);

    uint32_t lastRow = 0;

    for (;;)
    {
        UWBNearbySessionManagerBLE.poll();

        uint32_t now = millis();
        if (now - lastRow >= 1000)
        {
            lastRow = now;

            // One row per connected peer, then a summary. Both the session walk
            // and the stats lookup happen here, on uwb_loop -- never in the
            // ranging callback.
            int n = UWBNearbySessionManagerBLE.sessionCount();
            for (int i = 0; i < n; i++)
            {
                String peerId;
                uint32_t handle = 0;
                if (!UWBNearbySessionManagerBLE.sessionInfoAt(i, peerId, handle))
                    continue;

                PeerStats *st = statsPeek(handle);

                // Take the rate from the notification count and the mean from
                // the gap accumulators, then drain them. Two independent
                // measurements of one stream: if rate stays put while gap_avg
                // doubles (or the reverse) the gap samples are not describing
                // the stream, which is exactly what we are trying to find out.
                uint32_t ntfNow = st ? st->ntf      : 0;
                uint32_t gCount = st ? st->gapCount : 0;
                uint32_t gSum   = st ? st->gapSum   : 0;
                uint32_t gMax   = st ? st->gapMax   : 0;

                uint32_t rate10   = 0;      // notifications/s, scaled by 10
                bool     haveRate = false;

                if (st != nullptr)
                {
                    // rowMs == 0 on the first row of a session; the count guard
                    // catches a statsResetForPeer() that landed since the last
                    // row and would otherwise underflow the subtraction.
                    uint32_t dtMs = now - st->rowMs;
                    if (st->rowMs != 0 && dtMs != 0 && ntfNow >= st->ntfPrev)
                    {
                        // x10 for one decimal; 4/s and 5/s must not round
                        // together. Rounded to nearest, not truncated.
                        rate10 = ((ntfNow - st->ntfPrev) * 10000UL + dtMs / 2) / dtMs;
                        haveRate = true;
                    }
                    st->ntfPrev = ntfNow;
                    st->rowMs   = now;

                    st->gapSum   = 0;
                    st->gapCount = 0;
                    st->gapMax   = 0;
                }

                nearbyLogStamp();
                Serial.print("peer=");      Serial.print(peerId);
                Serial.print("  ranging="); Serial.print(ntfNow);
                Serial.print("  gap=");     Serial.print(st ? st->gapMs : 0);
                Serial.print("ms");

                Serial.print("  rate=");
                if (haveRate)
                {
                    Serial.print(rate10 / 10);
                    Serial.print(".");
                    Serial.print(rate10 % 10);
                    Serial.print("/s");
                }
                else
                {
                    Serial.print("-");
                }

                Serial.print("  gap_avg=");
                if (gCount != 0)
                {
                    Serial.print(gSum / gCount);   // integer mean, ms
                    Serial.print("ms");
                }
                else
                {
                    Serial.print("-");
                }

                Serial.print("  gap_max=");
                if (gCount != 0)
                {
                    Serial.print(gMax);
                    Serial.print("ms");
                }
                else
                {
                    Serial.print("-");
                }

                Serial.print("  dist=");    Serial.print(st ? st->distCm : 0);
                Serial.println("cm");
            }

            nearbyLogStamp();
            Serial.print("ble=");      Serial.print(UWBNearbySessionManagerBLE.bleUp() ? "up" : "down");
            Serial.print("  phones="); Serial.println(UWBNearbySessionManagerBLE.peerCount());
        }

        delay(5);
    }
}

// The UWB thread is created in setup(): K_THREAD_DEFINE stops a sketch loaded
// in Dynamic link mode (arduino/ArduinoCore-zephyr#243).
K_THREAD_STACK_DEFINE(uwb_stack, 8192);
static struct k_thread uwb_thread;

// ------------------------------------------------------------ Arduino side

void setup()
{
    // Start the UWB thread 5 s after boot.
    k_thread_create(&uwb_thread, uwb_stack, K_THREAD_STACK_SIZEOF(uwb_stack),
                    uwb_loop, NULL, NULL, NULL, 8, 0, K_MSEC(5000));
    Serial.begin();
    // Everything runs on the uwb_loop thread above, matching the UNO Q
    // examples. Keeping BLE.poll() and the session list on one thread is what
    // removes the need for a lock.
}

void loop()
{
    delay(1000);
}
