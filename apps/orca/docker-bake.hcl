target "docker-metadata-action" {}

variable "APP" {
  default = "orca"
}

variable "VERSION" {
  // Manual update: VERSION and both release asset hashes in Dockerfile must change together.
  // Do not add a version-only Renovate annotation.
  default = "1.4.299"
}

variable "OPENCODE_VERSION" {
  // Manual update: OPENCODE_VERSION and both release asset hashes in Dockerfile must change together.
  // Do not add a version-only Renovate annotation.
  default = "2.4.6"
}

variable "MISE_VERSION" {
  // renovate: datasource=github-releases depName=jdx/mise
  default = "v2026.12.18"
}

variable "SOURCE" {
  default = "https://github.com/stablyai/orca"
}

group "default" {
  targets = ["image-local"]
}

target "image" {
  inherits = ["docker-metadata-action"]
  args = {
    VERSION          = "${VERSION}"
    OPENCODE_VERSION = "${OPENCODE_VERSION}"
    MISE_VERSION     = "${MISE_VERSION}"
  }
  labels = {
    "org.opencontainers.image.source" = "${SOURCE}"
  }
}

target "image-local" {
  inherits = ["image"]
  output   = ["type=docker"]
  tags     = ["${APP}:${VERSION}"]
}

target "image-all" {
  inherits = ["image"]
  platforms = [
    "linux/amd64",
    "linux/arm64"
  ]
}
