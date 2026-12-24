FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/gateway_stage1
COPY services/common/ /srv/common/
COPY services/gateway_stage1/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/gateway_stage1/ ./
CMD ["python", "-m", "stage1_worker"]
