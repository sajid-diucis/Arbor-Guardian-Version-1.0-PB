FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/ai_governance
COPY services/common/ /srv/common/
COPY services/crypto_shredding.py /srv/crypto_shredding.py
COPY services/gateway_stage1/bayesian_model.py /srv/gateway_stage1/bayesian_model.py
COPY services/care_coordination/ /srv/care_coordination/
COPY services/medgemma_pipeline/ /srv/medgemma_pipeline/
COPY services/ai_governance/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/ai_governance/ ./
CMD ["python", "-m", "governance_api"]
