target "docker-metadata-action" {}

variable "APP" {
  default = "stackchan"
}

variable "VERSION" {
  default = "0.3.0"
}

variable "SOURCE" {
  default = "https://github.com/joryirving/containers"
}

variable "TORCH_VERSION" {
  // CPU wheels on download.pytorch.org/whl/cpu; the Python base image in the
  // Dockerfile must stay on a minor with published wheels for this pin.
  // renovate: datasource=pypi depName=torch
  default = "2.15.0"
}

variable "TORCHAUDIO_VERSION" {
  // renovate: datasource=pypi depName=torchaudio
  default = "2.11.1"
}

group "default" {
  targets = ["image-local"]
}

target "image" {
  inherits = ["docker-metadata-action"]
  args = {
    VERSION = "${VERSION}"
    TORCH_VERSION = "${TORCH_VERSION}"
    TORCHAUDIO_VERSION = "${TORCHAUDIO_VERSION}"
  }
  labels = {
    "org.opencontainers.image.source" = "${SOURCE}"
  }
}

target "image-local" {
  inherits = ["image"]
  output = ["type=docker"]
  tags = ["${APP}:${VERSION}"]
}

target "image-all" {
  inherits = ["image"]
  platforms = [
    "linux/amd64",
    "linux/arm64"
  ]
}
