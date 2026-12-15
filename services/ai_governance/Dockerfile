FROM python:3.12-slim

WORKDIR /srv/ai_governance
COPY services/ai_governance/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/ai_governance/ ./
CMD ["python", "-m", "governance_api"]
