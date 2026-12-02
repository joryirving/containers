"""Speech-provider endpoint and credential resolution."""

from urllib.parse import urlsplit

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"

DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}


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
