FROM python:3.11-slim

RUN pip install --no-cache-dir dnspython==2.8.0

WORKDIR /app

COPY bricks/board_net_identity/board_net_identity.py bricks/board_net_identity/broker_discovery.py /app/

CMD ["python3", "/app/board_net_identity.py", "--proxy-url", "http://127.0.0.1:8765"]
