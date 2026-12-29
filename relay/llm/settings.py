"""Optional provider settings. Local is the default and requires no key."""
from urllib.parse import urlparse

PROVIDERS = {
    "Gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-flash-latest"),
    "Groq": ("https://api.groq.com/openai/v1", "llama-3.1-8b-instant"),
    "OpenAI": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "Custom": ("", ""),
}


def save_provider(store, provider, key="", url="", model=""):
    from relay.memory.secrets import save_secret, get_secret
    provider = str(provider).strip()
    if provider == "local":
        store.set_pref("ai_provider", "local")
        store.set_pref("agent_screen_consent", "0")
        return True, "Built-in offline AI selected."
    if provider not in PROVIDERS:
        return False, "Choose an AI provider."
    default_url, default_model = PROVIDERS[provider]
    url = (url.strip() if provider == "Custom" else default_url).rstrip("/")
    model = model.strip() or default_model
    key = key.strip()
    if not key or len(key) > 2048 or not model or len(model) > 160:
        return False, "Enter the provider key and model."
    try:
        parsed = urlparse(url)
        if (parsed.scheme != "https" and not (parsed.scheme == "http" and
                parsed.hostname in ("localhost", "127.0.0.1", "::1"))) or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            return False, "Use an HTTPS API URL or a local loopback endpoint."
    except ValueError:
        return False, "Enter a valid API URL."
    # Dedicated secrets prevent accidental cross-provider fallback/racing.
    try:
        save_secret("relay_optional_ai_key", key)
        if get_secret("relay_optional_ai_key", "") != key:
            return False, "Windows could not securely save the key."
    except Exception:
        return False, "Windows could not securely save the key."
    store.set_pref("optional_ai_url", url)
    store.set_pref("optional_ai_model", model)
    store.set_pref("ai_provider", provider)
    # Choosing the external provider allows AI questions; screen sharing requires
    # separate existing spoken consent. Never upload images to an optional provider.
    store.set_pref("agent_screen_consent", "0")
    return True, "AI provider saved. Key stored securely."


def optional_route(store):
    from relay.envfile import offline_forced
    if offline_forced():return None
    from relay.llm.client import Route
    from relay.memory.secrets import get_secret
    provider = store.get_pref("ai_provider", default="local")
    if provider not in PROVIDERS:
        return None
    url = store.get_pref("optional_ai_url", default="")
    model = store.get_pref("optional_ai_model", default="")
    key = get_secret("relay_optional_ai_key", "")
    if url and model and key:
        return Route("optional-provider", url, key, model, timeout=45)
    return None
