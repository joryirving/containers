"""Speech-provider endpoint, credential, and runtime option resolution."""

import math
from urllib.parse import urlsplit

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_INVOKE_TIMEOUT = 60.0
DEFAULT_VAD_SEGMENT_SILENCE_THRESHOLD = 0.05
DEFAULT_DEBUG = False

DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def same_origin(first, second):
    a, b = urlsplit(first), urlsplit(second)
    return _origin(a) == _origin(b)


def _origin(url):
    scheme = url.scheme.lower()
    return scheme, url.hostname, url.port or DEFAULT_PORTS.get(scheme)


def resolve_provider_key(api_key, provider_key, provider_base_url, chat_base_url, provider):
    """Use an explicit key; inherit the chat key only for the same origin."""
    if provider_key is not None:
        return provider_key
    if same_origin(provider_base_url, chat_base_url):
        return api_key
    raise SystemExit(
        f"{provider}_API_KEY must be set when {provider}_BASE_URL ({provider_base_url}) "
        f"differs from the chat backend ({chat_base_url}); set an explicit key, or a "
        "placeholder such as 'none' for an unauthenticated endpoint"
    )


def parse_optional_positive_int(raw, name):
    """Parse an optional strictly positive base-10 integer; unset or empty returns None."""
    if raw is None or raw == "":
        return None
    stripped = raw.strip()
    if not stripped or "_" in stripped:
        raise SystemExit(f"{name} must be a positive integer, got {raw!r}")
    try:
        value = int(stripped)
    except ValueError:
        raise SystemExit(f"{name} must be a positive integer, got {raw!r}")
    if value <= 0:
        raise SystemExit(f"{name} must be a positive integer, got {raw!r}")
    return value


def parse_positive_float(raw, name, default):
    """Parse an optional finite strictly positive number; unset or empty returns default."""
    if raw is None or raw == "":
        return default
    stripped = raw.strip()
    if not stripped or "_" in stripped:
        raise SystemExit(f"{name} must be a finite positive number, got {raw!r}")
    try:
        value = float(stripped)
    except ValueError:
        raise SystemExit(f"{name} must be a finite positive number, got {raw!r}")
    if not math.isfinite(value) or value <= 0:
        raise SystemExit(f"{name} must be a finite positive number, got {raw!r}")
    return value


def parse_bool(raw, name, default=False):
    """Parse an optional boolean environment variable; reject unrecognized values."""
    if raw is None or raw == "":
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise SystemExit(
        f"{name} must be a boolean (true/false/1/0/yes/no/on/off), got {raw!r}"
    )
