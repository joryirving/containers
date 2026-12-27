# syntax=docker/dockerfile:1

FROM docker.io/library/debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979

RUN apt-get update && apt-get install -y --no-install-recommends \
        bash ca-certificates catatonit curl git libatomic1 libstdc++6 openssh-client procps \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 node \
    && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash node \
    && install -d -o node -g node /workspace

ARG VERSION
ARG CHECKSUMS_SHA256
ARG TARGETARCH

RUN set -eu; \
    case "${TARGETARCH}" in \
        amd64) arch=x64 ;; \
        arm64) arch=arm64 ;; \
        *) exit 1 ;; \
    esac; \
    cd /tmp; \
    base="https://github.com/stablyai/orca/releases/download/${VERSION}"; \
    archive="orca-server-linux-${arch}.tar.gz"; \
    curl -fsSL "${base}/orca-server-sha256sums.txt" -o checksums; \
    printf '%s  checksums\n' "${CHECKSUMS_SHA256}" | sha256sum --check --strict; \
    curl -fsSL "${base}/${archive}" -o "${archive}"; \
    sha256sum --check --strict --ignore-missing checksums; \
    mkdir -p /opt/orca-server; \
    tar -xzf "${archive}" -C /opt/orca-server --strip-components=1 --no-same-owner; \
    rm checksums "${archive}"

ENV HOME=/home/node \
    ORCA_USER_DATA_PATH=/home/node/.local/share/orca \
    PATH=/home/node/.local/bin:/opt/orca-server/bin:/usr/local/bin:/usr/bin:/bin

USER 1000:1000
WORKDIR /workspace
RUN orca-ide --version

EXPOSE 6768
ENTRYPOINT ["/usr/bin/catatonit", "--", "/opt/orca-server/bin/orca-ide"]
CMD ["serve", "--bind", "0.0.0.0", "--port", "6768", "--no-pairing", "--refuse-public"]
