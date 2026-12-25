FROM python:3.12-slim

WORKDIR /srv/referral_mcp
COPY services/referral_mcp/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/referral_mcp/ ./
CMD ["python", "-m", "server"]
