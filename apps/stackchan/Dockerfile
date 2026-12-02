# syntax=docker/dockerfile:1

ARG TARGETARCH
ARG VERSION
ARG SILERO_VAD_REVISION=6478567951ae5c9979ad7b234185b5515f4be7a1

FROM docker.io/library/python:3.13-slim@sha256:f82c96458eedc847b233e582eb31336f4954b39cae020b6dcf5b3ed0e5cbcd74

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Keep the CPU-only ML wheels in the image rather than downloading them at startup.
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.7.1 torchaudio==2.7.1 && \
    python -m pip install --no-cache-dir -r /app/requirements.txt

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && \
    git clone https://github.com/snakers4/silero-vad.git /opt/silero-vad && \
    cd /opt/silero-vad && git checkout --detach "${SILERO_VAD_REVISION}" && \
    apt-get purge -y --auto-remove git && rm -rf /var/lib/apt/lists/* && \
    rm -rf .git && chown -R 65534:65534 /opt/silero-vad

COPY --chown=65534:65534 server.py request_contract.py /app/

USER 65534:65534

EXPOSE 8000

ENTRYPOINT ["python", "/app/server.py"]
