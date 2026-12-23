target "docker-metadata-action" {}

variable "APP" {
  default = "comfyui-xpu"
}

variable "VERSION" {
  // renovate: datasource=github-releases depName=Comfy-Org/ComfyUI
  default = "0.49.0"
}

variable "SOURCE" {
  default = "https://github.com/Comfy-Org/ComfyUI"
}

group "default" {
  targets = ["image-local"]
}

target "image" {
  inherits = ["docker-metadata-action"]
  args = {
    VERSION = "${VERSION}"
  }
  platforms = ["linux/amd64"]
  labels = {
    "org.opencontainers.image.source" = "${SOURCE}"
  }
}

target "image-local" {
  inherits = ["image"]
  output = ["type=docker"]
  tags = ["${APP}:${VERSION}-xpu"]
}

target "image-all" {
  inherits = ["image"]
}
