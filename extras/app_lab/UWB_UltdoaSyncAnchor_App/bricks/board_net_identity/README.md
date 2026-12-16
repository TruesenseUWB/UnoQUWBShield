# Board Network Identity

Host-network helper that detects the board Wi-Fi identity and resolves the broker.

- `board_net_identity.py`: selects the interface, sends identity and broker data
  to `main` over HTTP, and handles watchdog restart requests.
- `broker_discovery.py`: sends IPv4 mDNS queries for `.local` names and uses
  ordinary DNS for other names; returns address, port, and resolution lifetime.
- `Dockerfile`: installs `dnspython==2.8.0` and copies both Python modules.
- `brick_compose.yaml`: uses host networking and configures `MQTT_HOST` and
  `MQTT_PORT` for this service.

For setup instructions, see [the app README](../../README.md).
