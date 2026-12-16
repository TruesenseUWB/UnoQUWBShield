FROM python:3.11-slim

WORKDIR /app

COPY bricks/nearby_ble_host/requirements.txt /app/requirements.txt
RUN python3 -m pip install --no-cache-dir -r /app/requirements.txt

COPY bricks/nearby_ble_host/nearby_ble_host.py /app/nearby_ble_host.py

CMD ["python3", "/app/nearby_ble_host.py", "--proxy-url", "http://127.0.0.1:8765"]
