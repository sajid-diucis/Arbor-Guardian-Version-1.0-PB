FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv

COPY services/ingestion_adapter.py /srv/ingestion_adapter.py
COPY services/common/ /srv/common/
COPY services/ingestion_adapter/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

EXPOSE 8000
CMD ["uvicorn", "ingestion_adapter:create_runtime_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
