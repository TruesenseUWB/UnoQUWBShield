/*
 * This example shows how to use the UnoQUWBShield library to measure the distance
 * between two boards with Two-Way Ranging (TWR), using this board as the controlee.
 *
 * The controlee, also called responder, answers the ranging rounds started by a
 * controller board. Both use session ID 0x11223344; this board has the address
 * 0x2222 and the controller 0x1111.
 * Each ranging notification is printed with its measurement type, followed by the
 * distance of every valid measurement.
 * The red LED of the UNO Q toggles every second to show that the sketch is running.
 *
 * Hardware setup:
 * - 1x Arduino UNO Q with UWB Shield running this sketch
 * - 1x controller, one of:
 *   - an Arduino UNO Q with UWB Shield running the UWB_RangingController example
 *   - an Arduino Stella running the UWB_Tracker example of the StellaUWB library
 *
 * Instructions:
 * 1. Upload this sketch to the UNO Q.
 * 2. Upload UWB_RangingController (UNO Q) or UWB_Tracker (Stella) to the
 *    controller board.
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

  //define the source (this device) and destination MAC addresses, using 2-bytes MACs
  uint8_t devAddr[]={0x22,0x22};
  uint8_t destination[]={0x11,0x11};
  UWBMacAddress srcAddr(UWBMacAddress::Size::SHORT,devAddr);
  UWBMacAddress dstAddr(UWBMacAddress::Size::SHORT,destination);

  delay(1000);
  
  // register the ranging notification handler before starting
  UWB.registerRangingCallback(rangingHandler);
  
  Serial.println("Starting UWB ...");
  UWB.begin(Serial); //start the UWB stack, use Serial for the log output
  
  //wait until the stack is initialised
  while(UWB.state()!=0)
    delay(10);

  Serial.println("Starting session ...");
  //setup a session with ID 0x11223344
  UWBRangingControlee myControlee(0x11223344, srcAddr, dstAddr);

  //prepare the session applying the default parameters
  myControlee.init();
  
  //start the session
  myControlee.start();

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
