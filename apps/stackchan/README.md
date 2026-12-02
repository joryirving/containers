# stackchan

Rootless AIAvatarKit voice server image for the StackChan integration in
`joryirving/home-ops`. PyTorch CPU wheels and application dependencies are
installed at image build time, not at container startup.

The server expects runtime environment configuration for OpenClaw, Whisper, and
BlueTTS. It listens on port 8000 and serves `/healthz` and `/ws`.

Build locally with `docker buildx bake -f docker-bake.hcl image-local`.
