/*
 * This example shows how to use the UnoQUWBShield library to measure the distance
 * to several boards at once with multicast Two-Way Ranging (TWR).
 *
 * This board is the controller, with the address 0x1111. It ranges with up to four
 * controlees in session 0x11223344, identified by the addresses 0x2222, 0x3333,
 * 0x4444 and 0x5555. Addresses without a responding board are simply skipped.
 * Each ranging notification is printed with its measurement type, followed by the
 * distance of every valid measurement.
 * The red LED of the UNO Q toggles every second to show that the sketch is running.
 *
 * Hardware setup:
 * - 1x Arduino UNO Q with UWB Shield running this sketch
 * - Up to 4x Arduino Stella running the UWB_MulticastResponder example of the
 *   StellaUWB library
 *
 * Instructions:
 * 1. Upload this sketch to the UNO Q.
 * 2. Upload UWB_MulticastResponder to each Stella. It uses the address 0x2222;
 *    change devAddr on every additional Stella to 0x3333, 0x4444 or 0x5555.
 * 3. Open the Serial Monitor (or the App Lab console) to see the distances.
 *
 * This example code is in the public domain.
 */

extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>

// handler for ranging notifications
void rangingHandler(UWBRangingData &rangingData) {
  Serial.print("GOT RANGING DATA - Type: "  );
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

  // Define the source (this device) MAC address using 2-bytes MAC
  uint8_t devAddr[]={0x11,0x11};
  UWBMacAddress srcAddr(UWBMacAddress::Size::SHORT,devAddr);

  // Define multiple destination MAC addresses (controlees)
  uint8_t destination1[]={0x22,0x22};
  uint8_t destination2[]={0x33,0x33};
  uint8_t destination3[]={0x44,0x44};
  uint8_t destination4[]={0x55,0x55};

  UWBMacAddress dstAddr1(UWBMacAddress::Size::SHORT,destination1);
  UWBMacAddress dstAddr2(UWBMacAddress::Size::SHORT,destination2);
  UWBMacAddress dstAddr3(UWBMacAddress::Size::SHORT,destination3);
  UWBMacAddress dstAddr4(UWBMacAddress::Size::SHORT,destination4);

  // Create a list of destination addresses
  UWBMacAddressList dest(UWBMacAddress::Size::SHORT);
  dest.add(dstAddr1);
  dest.add(dstAddr2);
  dest.add(dstAddr3);
  dest.add(dstAddr4);

  delay(1000);

  // register the ranging notification handler before starting
  UWB.registerRangingCallback(rangingHandler);

  Serial.println("Starting UWB ...");
  UWB.begin(Serial); //start the UWB stack, use Serial for the log output

  //wait until the stack is initialised
  while(UWB.state()!=0)
    delay(10);

  Serial.println("Starting multicast session ...");
  //setup a multicast session with ID 0x11223344
  UWBRangingController myController(0x11223344, srcAddr, dest);

  //prepare the session applying the default parameters
  myController.init();

  //start the session
  myController.start();

  while (1)
    delay(10);
}
// The UWB thread is created in setup(): K_THREAD_DEFINE stops a sketch loaded
// in Dynamic link mode (arduino/ArduinoCore-zephyr#243).
K_THREAD_STACK_DEFINE(uwb_stack, 8192);
static struct k_thread uwb_thread;

void setup() {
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

void loop() {
#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  digitalWrite(LED4_R, !digitalRead(LED4_R));
#endif
  delay(1000);
}
