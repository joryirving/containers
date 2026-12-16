# syntax=docker/dockerfile:1

FROM docker.io/library/golang:1.27-alpine@sha256:cf40e1b34de12ac6ed54971f02603801f1ae6071e4cf469d34af8b5f7ac5be3b AS builder
ARG TARGETOS
ARG TARGETARCH
ARG VERSION

WORKDIR /src
COPY main.go ./main.go
RUN CGO_ENABLED=0 GOOS=${TARGETOS} GOARCH=${TARGETARCH} go build \
    -trimpath \
    -ldflags="-s -w -X main.version=${VERSION}" \
    -o /amdgpu-exporter ./main.go

FROM gcr.io/distroless/static-debian13:nonroot@sha256:8ce6dd87e9823c5b48dcfb2c8604714ccb351ce59607327bcc4957448da279b5

COPY --from=builder /amdgpu-exporter /amdgpu-exporter

# Reading other containers' /proc/<pid>/fdinfo requires root on the host
# procfs. The pod drops all capabilities and runs read-only.
USER 0:0
EXPOSE 9494

ENTRYPOINT ["/amdgpu-exporter"]
