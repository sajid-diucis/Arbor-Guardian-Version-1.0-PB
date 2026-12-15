FROM python:3.12-slim

WORKDIR /srv/gateway_safety_gate
COPY services/gateway_safety_gate/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/gateway_safety_gate/ ./
CMD ["python", "-m", "local_safety_gate"]
