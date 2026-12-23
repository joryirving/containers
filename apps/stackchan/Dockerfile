# syntax=docker/dockerfile:1

ARG TARGETARCH
ARG VERSION

FROM docker.io/library/python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ARG TORCH_VERSION
ARG TORCHAUDIO_VERSION
ARG SILERO_VAD_REVISION=6478567951ae5c9979ad7b234185b5515f4be7a1

ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# CPU-only wheels; TorchAudio 2.11 supports PyTorch 2.11 and later.
COPY requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch=="${TORCH_VERSION}" torchaudio=="${TORCHAUDIO_VERSION}" && \
    python -m pip install --no-cache-dir -r /app/requirements.txt

# AIAvatarKit loads Silero through torch.hub; pin the checkout so startup stays offline.
ADD --checksum=sha256:fe39c448405a41b06b54da13b88dcbcc4d8028463d978e476843e031233fedf4 \
    https://codeload.github.com/snakers4/silero-vad/tar.gz/${SILERO_VAD_REVISION} /tmp/silero-vad.tar.gz
RUN mkdir -p /opt/silero-vad && \
    tar -xzf /tmp/silero-vad.tar.gz -C /opt/silero-vad --strip-components=1 && \
    rm /tmp/silero-vad.tar.gz

# SQLite state and the (disabled) recorder directory live on the /data volume.
RUN install -d -o 65534 -g 65534 /data

COPY --chown=65534:65534 server.py server_config.py request_contract.py tts_guard.py runtime_config.py pipeline.py /app/

USER 65534:65534

EXPOSE 8000

ENTRYPOINT ["python", "/app/server.py"]
