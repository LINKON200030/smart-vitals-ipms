# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
# One image for all four Python services (api, ingest, dashboard, patient-device); compose picks the command.
FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONPATH=/srv/src:/srv PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN grep -v -E "^(jupyter|pytest)" requirements.txt > runtime.txt && pip install -r runtime.txt
COPY src ./src
COPY app ./app
COPY ingest ./ingest
COPY dashboard ./dashboard
COPY simulator ./simulator
COPY models ./models
COPY .streamlit ./.streamlit
RUN useradd --create-home appuser && chown -R appuser /srv
USER appuser
