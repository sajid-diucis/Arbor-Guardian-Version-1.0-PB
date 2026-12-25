FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/response_coordination
COPY services/response_coordination/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/response_coordination/ ./
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8004"]
