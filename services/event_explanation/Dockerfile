FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/event_explanation
COPY services/common/ /srv/common/
COPY services/event_explanation/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/event_explanation/ ./
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002"]
