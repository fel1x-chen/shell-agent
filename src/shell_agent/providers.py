"""Model selection and credentials for Chat Completions providers."""

from dataclasses import dataclass
from hashlib import sha256
import os
from urllib.parse import urlsplit

from pydantic import ValidationError

if os.name == "nt":
    from keyring.backends.Windows import WinVaultKeyring, pywintypes
    from keyring.errors import KeyringError

    CREDENTIAL_ERRORS = (pywintypes.error, KeyringError)
else:
    CREDENTIAL_ERRORS = ()


@dataclass(frozen=True)
class Provider:
    label: str
    url: str
    variable: str
    models: tuple[str, ...]


PROVIDERS = {
    "deepseek": Provider("DeepSeek", "https://api.deepseek.com", "DEEPSEEK_API_KEY",
                         ("deepseek-flash", "deepseek-pro")),
    "openai": Provider("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY",
                       ("gpt-5.5", "gpt-5.4-mini", "gpt-5.4", "gpt-4.1-mini", "gpt-4o-mini")),
    "anthropic": Provider("Anthropic", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY",
                          ("claude-sonnet-4-6", "claude-haiku-4-5")),
    "gemini": Provider("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
                       ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")),
    "groq": Provider("Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY",
                     ("llama-3.3-70b-versatile", "llama-3.1-8b-instant")),
    "mistral": Provider("Mistral", "https://api.mistral.ai/openai/v1", "MISTRAL_API_KEY",
                        ("mistral-small-latest", "mistral-large-latest")),
    "zai": Provider("Z.AI", "https://api.z.ai/api/paas/v4", "ZAI_API_KEY", ("glm-5.4", "glm-4.7")),
    "openrouter": Provider("OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
                           ("openai/gpt-5.4-mini", "openai/gpt-4.1-mini")),
    "ollama": Provider("Ollama", "http://localhost:11434/v1", "", ("qwen3:8b",)),
    "lmstudio": Provider("LM Studio", "http://localhost:1234/v1", "", ("qwen2.5-7b-instruct",)),
    "custom": Provider("OpenAI-compatible", "", "SHELL_AGENT_API_KEY", ()),
}
DEEPSEEK_MODEL = PROVIDERS["deepseek"].models[0]


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    base_url: str

    @property
    def service(self):
        return PROVIDERS[self.provider]

    @property
    def credential(self):
        if self.provider == "deepseek":
            return "Shell Agent V2", "DeepSeek API key"
        suffix = self.provider
        if self.provider == "custom":
            suffix += "/" + sha256(self.base_url.encode()).hexdigest()
        return f"Shell Agent V2 / {suffix}", f"{self.service.label} API key"

    def environment_key(self):
        if not self.service.variable:
            return self.provider
        if self.provider == "custom" and os.environ.get("SHELL_AGENT_BASE_URL", "").rstrip("/") != self.base_url:
            return None
        return os.getenv(self.service.variable)

    def require_key(self, supplied=None):
        if supplied:
            return supplied
        if supplied == "":
            raise ValueError("An empty API key cannot be used.")
        key = self.environment_key()
        if key is None and os.name == "nt":
            try:
                key = WinVaultKeyring().get_password(*self.credential)
            except CREDENTIAL_ERRORS:
                raise ValueError(f"Windows Credential Manager is unavailable. Set {self.service.variable}.") from None
        if not key:
            hint = " and SHELL_AGENT_BASE_URL for the same endpoint" if self.provider == "custom" else ""
            raise ValueError(f"Set {self.service.variable}{hint} to use {self.service.label}.")
        return key

    def connection(self, key):
        if os.environ.get("OPENAI_CUSTOM_HEADERS"):
            raise ValueError("Unset OPENAI_CUSTOM_HEADERS to avoid forwarding extra credentials.")
        options = dict(api_key=self.require_key(key), base_url=self.base_url, timeout=45, max_retries=0)
        if self.provider != "openai":
            options.update(organization="", project="")
        return options

    def options(self, messages, *, structured=True):
        options = dict(model=self.name, messages=messages)
        if structured and self.provider not in ("anthropic", "custom"):
            options["response_format"] = {"type": "json_object"}
        if self.provider == "deepseek":
            options["extra_body"] = {"thinking": {"type": "disabled"}}
        if self.provider == "anthropic":
            options["max_tokens"] = 4096
        return options


def select_model(model=None, provider="deepseek", base_url=None):
    if isinstance(model, Model):
        return model
    service = PROVIDERS[provider]
    if provider == "custom":
        url = (base_url or os.environ.get("SHELL_AGENT_BASE_URL", "")).strip().rstrip("/")
        parsed = urlsplit(url)
        local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
        if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment
                or "\\" in url or any(c.isspace() for c in url) or parsed.port == 0
                or not (parsed.scheme == "https" or local and parsed.scheme == "http")):
            raise ValueError("Use an HTTPS base URL without credentials or query parameters. HTTP is local only.")
    else:
        if base_url is not None:
            raise ValueError("--base-url requires --provider custom.")
        url = service.url
    if model is None and service.models:
        model = service.models[0]
    name = (model or "").strip()
    if not name or any(c.isspace() or not c.isprintable() for c in name):
        raise ValueError("Enter a model ID without spaces.")
    if provider == "deepseek" and not name.startswith("deepseek-"):
        raise ValueError("--model must name a DeepSeek model. Choose a different service with --provider.")
    return Model(provider, name, url)


def provider_error(action, error):
    if isinstance(error, ValidationError):
        return f"{action} failed. The model returned an invalid response format. Try again or switch models."
    status = getattr(error, "status_code", None)
    advice = {
        400: "Check that the model supports Chat Completions and the requested output format.",
        401: "Check the API key for the selected provider.",
        403: "Check the provider account and model permissions.",
        404: "Check the model ID and base URL.",
        429: "Check the provider quota or wait before retrying.",
    }.get(status, "Check the model connection or try again.")
    return f"{action} failed ({status or type(error).__name__}). {advice}"
