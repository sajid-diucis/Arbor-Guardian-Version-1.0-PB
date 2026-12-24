FROM python:3.12-slim

ENV PYTHONPATH=/srv
WORKDIR /srv/cloud_fast_track
COPY services/common/ /srv/common/
COPY services/cloud_fast_track/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY services/cloud_fast_track/ ./
CMD ["python", "-m", "fast_track_api"]
