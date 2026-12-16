/*
 * This example shows how to use the UnoQUWBShield library to track two tags at the
 * same time, each in its own UWB session.
 *
 * This board is the anchor and runs two sessions:
 * - Session 1 (ID 0x111111): anchor 0x1111, tag 1 0x2222, preamble code 10
 * - Session 2 (ID 0x222222): anchor 0x3333, tag 2 0x4444, preamble code 11
 * Using a different preamble code per session keeps the sessions from interfering.
 * Each ranging notification is printed with its session handle and measurement
 * type, followed by the distance of every valid measurement.
 * The red LED of the UNO Q toggles every second to show that the sketch is running.
 *
 * Hardware setup:
 * - 1x Arduino UNO Q with UWB Shield running this sketch
 * - 2x tags, each one of:
 *   - an Arduino UNO Q with UWB Shield running the UWB_MultiSessionTag1 example
 *   - an Arduino Stella running the UWB_MultiSessionTag1 example of the
 *     StellaUWB library
 *
 * Instructions:
 * 1. Upload this sketch to the anchor board.
 * 2. Upload UWB_MultiSessionTag1 to the first tag. It is already set up for
 *    session 1.
 * 3. Upload a copy of UWB_MultiSessionTag1 to the second tag, changed to session
 *    ID 0x222222, devAddr 0x44 0x44, destination 0x33 0x33 and preamble code 11.
 * 4. Open the Serial Monitor (or the App Lab console) to see the distances.
 *
 * This example code is in the public domain.
 */

extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>

// handler for ranging notifications
void rangingHandler(UWBRangingData &rangingData) {
  Serial.print("GOT RANGING DATA - Session: 0x");
  Serial.print(rangingData.sessionHandle(), HEX);
  Serial.print(" - Type: ");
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

  delay(1000);

  // register the ranging notification handler before starting
  UWB.registerRangingCallback(rangingHandler);

  Serial.println("Starting UWB ...");
  UWB.begin(Serial); //start the UWB stack, use Serial for the log output

  //wait until the stack is initialised
  while(UWB.state()!=0)
    delay(10);

  // ============ SESSION 1 SETUP ============
  Serial.println("Starting session 1 ...");

  //define MAC addresses for session 1
  uint8_t anchor1Addr[] = {0x11, 0x11};
  uint8_t tag1Addr[] = {0x22, 0x22};
  UWBMacAddress anchor1Mac(UWBMacAddress::Size::SHORT, anchor1Addr);
  UWBMacAddress tag1Mac(UWBMacAddress::Size::SHORT, tag1Addr);

  //setup session 1 with ID 0x111111, using preamble code 10
  UWBRangingControlee session1(0x111111, anchor1Mac, tag1Mac);
  session1.appParams.noOfControlees(1);
  session1.appParams.preambleCodeIndex(10);
  session1.appParams.channel(9);

  //prepare and start session 1
  session1.init();
  session1.start();

  // ============ SESSION 2 SETUP ============
  Serial.println("Starting session 2 ...");

  //define MAC addresses for session 2
  uint8_t anchor2Addr[] = {0x33, 0x33};
  uint8_t tag2Addr[] = {0x44, 0x44};
  UWBMacAddress anchor2Mac(UWBMacAddress::Size::SHORT, anchor2Addr);
  UWBMacAddress tag2Mac(UWBMacAddress::Size::SHORT, tag2Addr);

  //setup session 2 with ID 0x222222, using preamble code 11 (different from session 1!)
  UWBRangingControlee session2(0x222222, anchor2Mac, tag2Mac);
  session2.appParams.noOfControlees(1);
  session2.appParams.preambleCodeIndex(11);
  session2.appParams.channel(9);

  //prepare and start session 2
  session2.init();
  session2.start();

  Serial.println("Multi-session anchor ready!");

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
