# MQTT broker

Mosquitto listens on port1883 and stores retained messages in the `mqtt_data`
volume. The data directory must be writable by Mosquitto UID1000.

This local deployment allows anonymous access. Protect the network or configure
authentication as appropriate. Do not remove the data volume if its retained
configuration must survive application updates.
