target "docker-metadata-action" {}

variable "APP" {
  default = "orca"
}

variable "VERSION" {
  default = "v1.4.324"
}

variable "CHECKSUMS_SHA256" {
  default = "9682a7a2cead18550eb0115a82be6ef3aea59385993cbe914cbf53f2aeb0935a"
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
