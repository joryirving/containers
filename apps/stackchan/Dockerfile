# syntax=docker/dockerfile:1

ARG TARGETARCH
ARG VERSION
ARG SILERO_VAD_REVISION=6478567951ae5c9979ad7b234185b5515f4be7a1

FROM docker.io/library/python:3.13-slim@sha256:f82c96458eedc847b233e582eb31336f4954b39cae020b6dcf5b3ed0e5cbcd74

# Global ARGs are not in scope after FROM; redeclare the one used below.
ARG SILERO_VAD_REVISION

ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# CPU-only ML wheels are part of the image; startup must not install packages.
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.7.1 torchaudio==2.7.1 && \
    python -m pip install --no-cache-dir -r /app/requirements.txt

# AIAvatarKit loads Silero through torch.hub; pin the checkout so startup stays offline.
ADD --checksum=sha256:fe39c448405a41b06b54da13b88dcbcc4d8028463d978e476843e031233fedf4 \
    https://codeload.github.com/snakers4/silero-vad/tar.gz/${SILERO_VAD_REVISION} /tmp/silero-vad.tar.gz
RUN mkdir -p /opt/silero-vad && \
    tar -xzf /tmp/silero-vad.tar.gz -C /opt/silero-vad --strip-components=1 && \
    rm /tmp/silero-vad.tar.gz

# Rootless AIAvatarKit writes its SQLite state and recorder directory here.
RUN install -d -o 65534 -g 65534 /data

COPY --chown=65534:65534 server.py request_contract.py /app/

USER 65534:65534

EXPOSE 8000

ENTRYPOINT ["python", "/app/server.py"]
