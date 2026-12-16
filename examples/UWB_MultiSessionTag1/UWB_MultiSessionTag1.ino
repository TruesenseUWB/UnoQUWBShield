/*
 * This example shows how to use the UnoQUWBShield library to join one session of
 * a multi-session ranging system as tag 1.
 *
 * This board joins session 1 of a board running the UWB_MultiSessionAnchor example.
 * Its configuration must match session 1 of the anchor:
 * - Session ID: 0x111111
 * - Tag address: 0x2222
 * - Anchor address: 0x1111
 * - Preamble code: 10
 * Each ranging notification is printed with its measurement type, followed by the
 * distance of every valid measurement.
 * The red LED of the UNO Q toggles every second to show that the sketch is running.
 *
 * Hardware setup:
 * - 1x Arduino UNO Q with UWB Shield running this sketch
 * - 1x Arduino UNO Q with UWB Shield running UWB_MultiSessionAnchor
 * An Arduino Stella running the UWB_MultiSessionTag1 example of the StellaUWB
 * library can take the place of this tag, so a single UNO Q is enough as anchor.
 *
 * Instructions:
 * 1. Upload this sketch to the tag board.
 * 2. Upload UWB_MultiSessionAnchor to the anchor board.
 * 3. Open the Serial Monitor (or the App Lab console) to see the distance.
 *
 * This example code is in the public domain.
 */

extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>

// handler for ranging notifications
void rangingHandler(UWBRangingData &rangingData) {
  Serial.print("GOT RANGING DATA - Type: ");
  Serial.println(rangingData.measureType());

  if(rangingData.measureType()==(uint8_t)uwb::MeasurementType::TWO_WAY)
  {
    RangingMeasures twr=rangingData.twoWayRangingMeasure();
    for(int j=0;j<rangingData.available();j++)
    {
      if(twr[j].status==0 && twr[j].distance!=0xFFFF)
      {
        Serial.print("Distance: ");
        Serial.println(twr[j].distance);
      }
    }
  }
}

static void uwb_loop(void *p1, void *p2, void *p3) {
  (void)p1;
  (void)p2;
  (void)p3;

  //define the source (this device) and destination MAC addresses, using 2-bytes MACs
  uint8_t devAddr[] = {0x22, 0x22};
  uint8_t destination[] = {0x11, 0x11};
  UWBMacAddress srcAddr(UWBMacAddress::Size::SHORT, devAddr);
  UWBMacAddress dstAddr(UWBMacAddress::Size::SHORT, destination);

  delay(1000);

  // register the ranging notification handler before starting
  UWB.registerRangingCallback(rangingHandler);

  Serial.println("Starting UWB ...");
  UWB.begin(Serial); //start the UWB stack, use Serial for the log output

  //wait until the stack is initialised
  while(UWB.state()!=0)
    delay(10);

  Serial.println("Starting session ...");
  //setup a session with ID 0x111111, using preamble code 10
  UWBRangingController myTag(0x111111, srcAddr, dstAddr);
  myTag.rangingParams.macAddrMode((uint8_t)uwb::MacAddressMode::SHORT);
  myTag.appParams.stsSegments(1);
  myTag.appParams.preambleCodeIndex(10);

  //prepare the session applying the configured parameters
  myTag.init();

  //start the session
  myTag.start();

  while (1)
    delay(10);
}
// The UWB thread is created in setup(): K_THREAD_DEFINE stops a sketch loaded
// in Dynamic link mode (arduino/ArduinoCore-zephyr#243).
K_THREAD_STACK_DEFINE(uwb_stack, 8192);
static struct k_thread uwb_thread;

void setup()
{
  // Start the UWB thread 5 s after boot, without waiting for the Serial Monitor.
  k_thread_create(&uwb_thread, uwb_stack, K_THREAD_STACK_SIZEOF(uwb_stack),
                  uwb_loop, NULL, NULL, NULL, 8, 0, K_MSEC(5000));
  Serial.begin(115200);
  while (!Serial);

#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  pinMode(LED4_R, OUTPUT);
  digitalWrite(LED4_R, LOW);
#endif
}

void loop()
{
#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  digitalWrite(LED4_R, !digitalRead(LED4_R));
#endif
  delay(1000);
}
