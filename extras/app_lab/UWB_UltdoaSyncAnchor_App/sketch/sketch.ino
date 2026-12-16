#include <Arduino_RouterBridge.h>
extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>
#include <stdio.h>
#include <atomic>
#include <cmath>

static const char MQTT_TOPIC_KEEPALIVE[] = "tdoa/keepalive";
static const char UWB_MAC_BRIDGE_NAME[] = "uwb_mac_addr";
static const char UWB_SKETCH_WATCHDOG_BRIDGE_NAME[] = "uwb_sketch_watchdog";
static const bool DEBUG_TDOA_MEASURES = false;
static const unsigned long KEEPALIVE_INTERVAL_MS = 10000;
static const unsigned long WATCHDOG_INTERVAL_MS = 10000;
static const unsigned long RX_BLINK_MS = 50;
static uint8_t UWB_DEV_ADDR[6] = {0, 0, 0, 0, 0, 0};
static uint8_t UWB_DEV_ADDR_ROTATED[8] = {0, 0, 0, 0, 0, 0, 0, 0};
volatile bool app_ready = false;
std::atomic<bool> uwb_mac_ready{false};
static UWBAnchorPosition anchorPositions[UWB_MAX_ANCHORS];
static UWBAnchorGeometry geometry{anchorPositions, 0};
#if defined(ARDUINO_UNO_Q)
volatile bool rx_led_on = false;
volatile unsigned long rx_led_on_since = 0;
#endif
unsigned long last_keepalive_at = 0;
unsigned long last_watchdog_at = 0;
uint32_t watchdog_cnt = 0;

static uint64_t anchorIdFromDevAddr(const uint8_t *devAddr, size_t length) {
  uint64_t id = 0;
  for (size_t i = 0; i < length; i++)
    id = (id << 8) | devAddr[i];
  return id;
}

static bool parseHexNibble(char c, uint8_t &value) {
  if (c >= '0' && c <= '9') {
    value = (uint8_t)(c - '0');
    return true;
  }
  if (c >= 'a' && c <= 'f') {
    value = (uint8_t)(10 + c - 'a');
    return true;
  }
  if (c >= 'A' && c <= 'F') {
    value = (uint8_t)(10 + c - 'A');
    return true;
  }
  return false;
}

static bool parseMacText(const String &macText, uint8_t *out, size_t outLen) {
  if (outLen != 6 || macText.length() != 17)
    return false;

  for (size_t i = 0; i < outLen; i++) {
    const int base = (int)(i * 3);
    uint8_t hi = 0;
    uint8_t lo = 0;
    if (!parseHexNibble(macText[base], hi) || !parseHexNibble(macText[base + 1], lo))
      return false;
    if (i < outLen - 1 && macText[base + 2] != ':')
      return false;
    out[i] = (uint8_t)((hi << 4) | lo);
  }

  return true;
}

bool uwbMacAddr(String macText, MsgPack::bin_t<uint8_t> wire) {
  if (uwb_mac_ready.load(std::memory_order_acquire)) return true;
  uint8_t parsed[6];
  if (!parseMacText(macText, parsed, sizeof(parsed)) || wire.empty()) return false;
  const size_t count = wire[0];
  if (count < 2 || count > UWB_MAX_ANCHORS || wire.size() != 1 + count * 32)
    return false;
  static_assert(sizeof(double) == 8, "Geometry requires binary64 coordinates");
  UWBAnchorPosition decoded[UWB_MAX_ANCHORS]{};
  bool foundSelf = false;
  for (size_t i = 0; i < count; ++i) {
    uint64_t bits[4]{};
    for (size_t j = 0; j < 32; ++j)
      bits[j / 8] |= uint64_t(wire[1 + i * 32 + j]) << (8 * (j % 8));
    decoded[i].id = bits[0];
    memcpy(&decoded[i].x_m, &bits[1], 8);
    memcpy(&decoded[i].y_m, &bits[2], 8);
    memcpy(&decoded[i].z_m, &bits[3], 8);
    if (!decoded[i].id || !std::isfinite(decoded[i].x_m) || !std::isfinite(decoded[i].y_m)
        || !std::isfinite(decoded[i].z_m) || std::fabs(decoded[i].x_m) > 1000000
        || std::fabs(decoded[i].y_m) > 1000000 || std::fabs(decoded[i].z_m) > 1000000)
      return false;
    for (size_t j = 0; j < i; ++j)
      if (decoded[j].id == decoded[i].id) return false;
    foundSelf |= decoded[i].id == anchorIdFromDevAddr(parsed, sizeof(parsed));
  }
  if (!foundSelf) return false;
  for (size_t i = 0; i < count; ++i) anchorPositions[i] = decoded[i];
  geometry.count = count;
  for (size_t i = 0; i < sizeof(UWB_DEV_ADDR); ++i) UWB_DEV_ADDR[i] = parsed[i];
  uwb_mac_ready.store(true, std::memory_order_release);
  return true;
}

static void printTdoaMeasures(UWBRangingData &rangingData) {
  Serial.print("available: ");
  Serial.println(rangingData.available());
  if (rangingData.available()) {
    RangingMesrTdoas tdoa = rangingData.tdoaMeasure();
    for (int j = 0; j < rangingData.available(); j++) {
      Serial.print("seq: ");
      Serial.println(rangingData.seqCtr());
      Serial.print("frameno: ");
      Serial.println(tdoa[j].frame_number);
      Serial.print("rx ts: ");
      Serial.println(tdoa[j].rx_timestamp);
      Serial.print("txId: ");
      Serial.println(tdoa[j].ul_tdoa_device_id);
      Serial.print("nLos: ");
      Serial.println(tdoa[j].nlos);
    }
  }
}

static void notifyTdoaMeasure(UWBRangingData &rangingData, const uwb::tdoa_mesr &measure) {
  const auto *clock = &rangingData.clock;
  if (!clock->valid) return;
  char payload[512];
  const int length = snprintf(payload, sizeof(payload),
      "{\"anchor_id\":\"%012llx\",\"tag_id\":\"%012llx\",\"sync_id\":\"%012llx\","
      "\"frame_number\":%lu,\"rx_timestamp\":%llu}",
      (unsigned long long)anchorIdFromDevAddr(UWB_DEV_ADDR, sizeof(UWB_DEV_ADDR)),
      (unsigned long long)measure.ul_tdoa_device_id,
      (unsigned long long)clock->reference_id,
      (unsigned long)measure.frame_number,
      (unsigned long long)measure.rx_timestamp);
  if (length > 0 && (size_t)length < sizeof(payload))
    Bridge.notify("uwb_tdoa", String(payload));
}

void rangingHandler(UWBRangingData &rangingData) {
#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  digitalWrite(LED4_R, LOW);
  rx_led_on_since = millis();
  rx_led_on = true;
#endif

  if (rangingData.measureType() == (uint8_t)uwb::MeasurementType::ONE_WAY) {
    if (DEBUG_TDOA_MEASURES)
      printTdoaMeasures(rangingData);
    if (rangingData.available()) {
      RangingMesrTdoas tdoa = rangingData.tdoaMeasure();
      for (int j = 0; j < rangingData.available(); j++)
        notifyTdoaMeasure(rangingData, tdoa[j]);
    }
  }
}

static void uwb_loop(void *p1, void *p2, void *p3) {
  (void)p1;
  (void)p2;
  (void)p3;
  while (!app_ready)
    delay(10);

  while (!uwb_mac_ready) {
    Serial.println("Waiting for bridge MAC and geometry ...");
    delay(250);
  }

  delay(1000);

  UWB.registerRangingCallback(rangingHandler);

  Serial.println("Starting UWB ...");
  UWB.begin(Serial);

  // Wait until the UWB stack is initialized.
  while(UWB.state()!=0)
    delay(10);

  Serial.println("Starting UL-TDoA anchor session ...");

  for (int i = 0; i < 6; i++) {
      UWB_DEV_ADDR_ROTATED[i] = UWB_DEV_ADDR[5-i];
  }

  UWBMacAddress srcAddr(UWBMacAddress::Size::LONG, UWB_DEV_ADDR_ROTATED);
  UWBUltdoaSyncAnchor mySyncAnchor(0x11223344, srcAddr, geometry);
  uwb::Status status = mySyncAnchor.init();
  if (status == uwb::Status::SUCCESS) status = mySyncAnchor.start();
  if (status != uwb::Status::SUCCESS) {
    Serial.print("Could not start UL-TDoA session: ");
    Serial.println((unsigned)status);
  }

  while (1)
    delay(10);
}
// The UWB thread is created in setup(): K_THREAD_DEFINE stops a sketch loaded
// in Dynamic link mode (arduino/ArduinoCore-zephyr#243).
K_THREAD_STACK_DEFINE(uwb_stack, 4096);
static struct k_thread uwb_thread;

void setup() {
  // Start the UWB thread right away; uwb_loop() waits for app_ready.
  k_thread_create(&uwb_thread, uwb_stack, K_THREAD_STACK_SIZEOF(uwb_stack),
                  uwb_loop, NULL, NULL, NULL, 8, 0, K_NO_WAIT);
  Serial.begin(115200);
  while (!Serial);
  Bridge.begin();
  while(!Bridge.is_started()) {
    Serial.println("waiting for bridge");
    delay(50);
  }
  Bridge.provide(UWB_MAC_BRIDGE_NAME, uwbMacAddr);
  Bridge.notify("uwb_keepalive_topic", MQTT_TOPIC_KEEPALIVE);
  last_keepalive_at = millis();
  last_watchdog_at = millis();
  app_ready = true;

#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  pinMode(LED4_R, OUTPUT);
  digitalWrite(LED4_R, HIGH);
#endif
}

void loop() {
  unsigned long now = millis();

#if defined(ARDUINO_UNO_Q)
  // Subtracting timestamps keeps the comparison correct when millis() rolls over.
  if (rx_led_on && millis() - rx_led_on_since >= RX_BLINK_MS) {
    digitalWrite(LED4_R, HIGH);
    rx_led_on = false;
  }
#endif

  if (now - last_keepalive_at >= KEEPALIVE_INTERVAL_MS) {
    Bridge.notify("uwb_keepalive_topic", MQTT_TOPIC_KEEPALIVE);
    last_keepalive_at = now;
  }

  if (now - last_watchdog_at >= WATCHDOG_INTERVAL_MS) {
    Bridge.notify(UWB_SKETCH_WATCHDOG_BRIDGE_NAME, String(++watchdog_cnt));
    last_watchdog_at = now;
  }

  delay(10);
}
