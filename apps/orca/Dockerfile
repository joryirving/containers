# syntax=docker/dockerfile:1

FROM docker.io/library/node:26-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389

ARG VERSION
ARG OPENCODE_VERSION
ARG MISE_VERSION
ARG TARGETARCH

USER root

RUN apt-get update && apt-get install -y --no-install-recommends \
        bash build-essential ca-certificates catatonit curl git git-lfs \
        libatomic1 libffi-dev libjpeg-dev libsqlite3-dev libssl-dev \
        minisign openssh-client pkg-config procps python3 python3-dev python3-pip \
        python3-venv python3-yaml ripgrep tzdata unzip xz-utils zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# Pin the official release asset digests; update both checksums with VERSION.
RUN case "${TARGETARCH}" in \
        amd64) ORCA_ARCH=x64; SHA256=76dd881e536d2d4ea5355f6ed7299538424cd43b6ce6bd13c7386117ea0eb53d ;; \
        arm64) ORCA_ARCH=arm64; SHA256=78f36bedf39d794a088212443734495bc136cab009bf1ae4fe5c9456080bb252 ;; \
        *) echo "unsupported arch ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && curl -fsSL "https://github.com/stablyai/orca/releases/download/v${VERSION}/orca-server-linux-${ORCA_ARCH}.tar.gz" -o /tmp/orca.tar.gz \
    && printf '%s  /tmp/orca.tar.gz\n' "${SHA256}" | sha256sum --check --strict \
    && mkdir -p /opt/orca-server \
    && tar -xzf /tmp/orca.tar.gz -C /opt/orca-server --strip-components=1 \
    && rm /tmp/orca.tar.gz

RUN case "${TARGETARCH}" in \
        amd64) OPENCODE_TARGET=linux-x64-baseline; MISE_ARCH=linux-x64 ;; \
        arm64) OPENCODE_TARGET=linux-arm64; MISE_ARCH=linux-arm64 ;; \
        *) exit 1 ;; \
    esac \
    && OPENCODE_INTEGRITY="$(npm view --registry=https://registry.npmjs.org "@opencode/cli-${OPENCODE_TARGET}@${OPENCODE_VERSION}" dist.integrity)" \
    && curl -fsSL "https://registry.npmjs.org/@opencode/cli-${OPENCODE_TARGET}/-/cli-${OPENCODE_TARGET}-${OPENCODE_VERSION}.tgz" -o /tmp/opencode.tgz \
    && node -e 'const fs = require("node:fs"); const crypto = require("node:crypto"); const actual = "sha512-" + crypto.createHash("sha512").update(fs.readFileSync("/tmp/opencode.tgz")).digest("base64"); if (actual !== process.argv[1]) { console.error("OpenCode integrity mismatch"); process.exit(1); }' "${OPENCODE_INTEGRITY}" \
    && tar -xzOf /tmp/opencode.tgz package/bin/opencode > /usr/local/bin/opencode \
    && chmod 0755 /usr/local/bin/opencode \
    && MISE_BASE="https://github.com/jdx/mise/releases/download/${MISE_VERSION}" \
    && MISE_ASSET="mise-${MISE_VERSION}-${MISE_ARCH}.tar.xz" \
    && curl -fsSL "${MISE_BASE}/${MISE_ASSET}" -o /tmp/mise.tar.xz \
    && curl -fsSL "${MISE_BASE}/SHASUMS256.txt" -o /tmp/mise-checksums \
    && curl -fsSL "${MISE_BASE}/SHASUMS256.txt.minisig" -o /tmp/mise-checksums.minisig \
    && minisign -Vm /tmp/mise-checksums -P RWTC3g8W3z4RZK3V3qv7fa1QY4JEWyBtqIHW+85QlJpZc5yG+uNYNBSZ \
    && MISE_CHECKSUM="$(awk -v asset="${MISE_ASSET}" '$2 == asset || $2 == "./" asset || $2 == "*" asset || $2 == "*./" asset { print $1; n++ } END { if (n != 1) exit 1 }' /tmp/mise-checksums)" \
    && printf '%s  /tmp/mise.tar.xz\n' "${MISE_CHECKSUM}" | sha256sum --check --strict \
    && tar -xJf /tmp/mise.tar.xz -C /tmp \
    && install /tmp/mise/bin/mise /usr/local/bin/mise \
    && rm -rf /tmp/opencode.tgz /tmp/mise /tmp/mise.tar.xz /tmp/mise-checksums /tmp/mise-checksums.minisig

ENV HOME=/home/node \
    ORCA_USER_DATA_PATH=/home/node/.local/share/orca \
    MISE_DATA_DIR=/home/node/.local/share/mise \
    MISE_CACHE_DIR=/home/node/.cache/mise \
    MISE_STATE_DIR=/home/node/.local/state/mise \
    PATH=/home/node/.local/share/mise/shims:/opt/mise/shims:/opt/orca-server/bin:/usr/local/bin:/usr/bin:/bin

COPY mise.toml /etc/mise/config.toml
COPY mise.lock /etc/mise/mise.lock
COPY .mise/locks /etc/mise/.mise/locks

RUN mkdir -p /opt/mise /tmp/mise-cache /tmp/mise-state /workspace \
    && cd /etc/mise \
    && MISE_DATA_DIR=/opt/mise MISE_CACHE_DIR=/tmp/mise-cache MISE_STATE_DIR=/tmp/mise-state mise trust \
    && MISE_DATA_DIR=/opt/mise MISE_CACHE_DIR=/tmp/mise-cache MISE_STATE_DIR=/tmp/mise-state mise install --locked \
    && MISE_DATA_DIR=/opt/mise MISE_CACHE_DIR=/tmp/mise-cache MISE_STATE_DIR=/tmp/mise-state mise reshim \
    && rm -rf /tmp/mise-cache /tmp/mise-state \
    && chown -R 1000:1000 /home/node /workspace

USER 1000:1000
WORKDIR /workspace
RUN orca-ide --version && opencode --version && kubectl version --client && flux version --client

EXPOSE 6768

ENTRYPOINT ["/usr/bin/catatonit", "--", "/opt/orca-server/bin/orca-ide"]
CMD ["serve", "--bind", "0.0.0.0", "--port", "6768", "--no-pairing", "--refuse-public"]
