# syntax=docker/dockerfile:1

ARG TARGETARCH
ARG VERSION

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

COPY --chown=65534:65534 server.py request_contract.py /app/

USER 65534:65534

EXPOSE 8000

ENTRYPOINT ["python", "/app/server.py"]
