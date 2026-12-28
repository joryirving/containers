target "docker-metadata-action" {}

variable "APP" {
  default = "orca"
}

variable "VERSION" {
  default = "v1.4.325"
}

variable "CHECKSUMS_SHA256" {
  default = "7567a9cfa76878143b986175ac9c9ca0833762851a5eb038e0406660fd4fc9d0"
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
    CHECKSUMS_SHA256 = "${CHECKSUMS_SHA256}"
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
