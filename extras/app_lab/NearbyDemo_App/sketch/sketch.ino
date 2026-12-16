#include <Arduino_RouterBridge.h>
extern "C" {
#include <zephyr/kernel.h>
}

#include <UnoQUWBShield.h>
/**
 * Nearby Interaction with 3rd Party Devices from Apple 
 * (see https://developer.apple.com/nearby-interaction/) 
 * 
 * The implementation also works with UWB-enabled Android devices by using different
 * command IDs
 * 
 * On Arduino UNO Q the BLE connection is managed on the Linux CPU side by a
 * RouterBridge Python brick. The sketch only handles UWB commands received via
 * Arduino_RouterBridge.
 * 
 * The BLE session is used to share the configuration parameters necessary to
 * setup the UWB ranging session
 * 
 * Examples of UWB-enabled apps working with this demo:
 * 
 * NXP Trimensions AR (https://apps.apple.com/us/app/nxp-trimensions-ar/id1606143205) 
 * Qorvo Nearby Interaction (https://apps.apple.com/us/app/qorvo-nearby-interaction/id1615369084)
 * NXP android demo (source code https://github.com/nxp-uwb/UWBJetpackExample)
 * Truesense Android demo (source code https://github.com/Truesense-it/TSUwbDemo-Android)
 * 
 */

// number of connected nearby clients
uint16_t numConnected = 0;

/**
 * @brief notification handler for ranging data
 * 
 * @param rangingData the received data
 */
void rangingHandler(UWBRangingData &rangingData) {
  Serial.print("GOT RANGING DATA - Type: "  );
  Serial.println(rangingData.measureType());

  //nearby interaction is based on Double-sided Two-way Ranging method
  if(rangingData.measureType()==(uint8_t)uwb::MeasurementType::TWO_WAY)
  {
    
    //get the TWR (Two-Way Ranging) measurements
    RangingMeasures twr=rangingData.twoWayRangingMeasure();
    //loop for the number of available measurements
    for(int j=0;j<rangingData.available();j++)
    {
      //if the measure is valid
      if(twr[j].status==0 && twr[j].distance!=0xFFFF)
      {
        //print the measure
        Serial.print("Distance: ");
        Serial.println(twr[j].distance);  
      }
    }
   
  }
  
}

/**
 * @brief callback invoked when a nearby client connects on the CPU-side BLE brick
 * 
 * @param peerId the CPU-side peer identifier
 */
void clientConnected(String peerId) {
  //init the UWB stack upon first connection
  //if (numConnected == 0)
  //  UWB.begin(Serial);  //start the UWB engine, use Serial stream interface for logging
  //increase the number of connected clients
  numConnected++;
  Serial.print("Client connected: ");
  Serial.println(peerId);
}

/**
 * @brief callback for nearby client disconnection
 * 
 * @param peerId the CPU-side peer identifier
 */
void clientDisconnected(String peerId) {
  //find the session related to the device and stop it
  NearbySession &sess = UWBNearbySessionManager.find(peerId);
  if (sess.sessionState() != notCreated)
    sess.stop();
  //decrease the number of connected clients
  if (numConnected > 0)
    numConnected--;
  //deinit the UWB stack if no clients are connected
  //if(numConnected==0)
  //  UWB.end();
  Serial.print("Client disconnected: ");
  Serial.println(peerId);
}

/**
 * @brief callback for when a UWB session with a client is started
 * 
 * @param peerId the CPU-side peer identifier
 */
void sessionStarted(String peerId)
{
  (void)peerId;
  Serial.println("Session started");
}

/**
 * @brief callback for when a UWB session with a client is terminated
 * 
 * @param peerId the CPU-side peer identifier
 */
void sessionStopped(String peerId)
{
  (void)peerId;
  Serial.println("Session stopped");
}
static void uwb_loop(void *p1, void *p2, void *p3) {
  (void)p1;
  (void)p2;
  (void)p3;
  
  //register the callback for ranging data
  UWB.registerRangingCallback(rangingHandler);
  UWB.begin(Serial);
  while(UWB.state()!=0)
    delay(100);
  
  //register the callback for client connection/disconnection events
  UWBNearbySessionManager.onConnect(clientConnected);
  UWBNearbySessionManager.onDisconnect(clientDisconnected);

  //register the callbacks for client session start and stop events
  UWBNearbySessionManager.onSessionStart(sessionStarted);
  UWBNearbySessionManager.onSessionStop(sessionStopped);

  //start RouterBridge and ask the CPU-side brick to advertise as TS_DCU150
  Bridge.begin();
  UWBNearbySessionManager.begin( "TS_DCU150");

  while (1){
    delay(100);
    UWBNearbySessionManager.poll();
  }
}
// The UWB thread is created in setup(): K_THREAD_DEFINE stops a sketch loaded
// in Dynamic link mode (arduino/ArduinoCore-zephyr#243).
K_THREAD_STACK_DEFINE(uwb_stack, 4096);
static struct k_thread uwb_thread;

void setup() {
  // Start the UWB thread 5 s after boot.
  k_thread_create(&uwb_thread, uwb_stack, K_THREAD_STACK_SIZEOF(uwb_stack),
                  uwb_loop, NULL, NULL, NULL, 8, 0, K_MSEC(5000));
 
  Serial.begin();

#if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
  pinMode(LED4_R, OUTPUT);
  digitalWrite(LED4_R, LOW);
#endif

  Serial.println("nearby interaction app start...");

  
  

}

void loop() {

  delay(100);
  #if defined(ARDUINO_UNO_Q)
  /* Only the UNO Q has an RGB LED. */
 
  digitalWrite(LED4_R, !digitalRead(LED4_R));
#endif
  
  
}
