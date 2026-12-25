FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/care_pathway
COPY services/care_pathway/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/care_pathway/ ./
COPY services/voice_asr_pipeline/ /srv/voice_asr_pipeline/
COPY services/common/ /srv/common/
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8001"]
