"""Legacy JSON completion transport, independent of application orchestration."""
import json
import math
from collections.abc import Callable, Mapping
from urllib.request import Request, urlopen


def complete_json(messages: list[dict], temperature: float = 0.2, *,
                  environment: Mapping[str, str], api_url: str, encode: Callable,
                  open_url: Callable = urlopen, report: Callable = print) -> object | None:
    api_key = environment.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return None
    payload = {
        "model": environment.get("DEEPSEEK_MODEL", "deepseek-chat"),
        "messages": messages, "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    # "thinking" is a DeepSeek-specific field; other OpenAI-compatible gateways
    # (e.g. Gemini) may reject unknown fields, so it is only sent when enabled.
    deepseek_only = ("generativelanguage.googleapis.com" not in api_url and "api.openai.com" not in api_url)
    if environment.get("MODEL_SEND_THINKING_FIELD", "1") != "0" and deepseek_only:
        payload["thinking"] = {"type": "disabled"}
    # OpenAI reasoning models (e.g. gpt-6-luna): MODEL_REASONING_EFFORT=none keeps temperature usable.
    effort = environment.get("MODEL_REASONING_EFFORT", "").strip()
    if effort:
        payload["reasoning_effort"] = effort
        # With reasoning switched on, OpenAI reasoning models accept only their default temperature,
        # so the field is left out and the request records show that no temperature was sent.
        if effort != "none":
            payload.pop("temperature", None)
    request = Request(api_url, data=encode(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST")
    try:
        timeout = float(environment.get("DEEPSEEK_TIMEOUT_SECONDS", "20"))
        if not math.isfinite(timeout) or not 0 < timeout <= 300:
            raise ValueError("DEEPSEEK_TIMEOUT_SECONDS must be between 0 and 300 seconds")
        with open_url(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
        return json.loads(_strip_fence(content))
    except Exception as exc:
        report(f"DeepSeek unavailable: {type(exc).__name__}: {exc}")
        return None


def _strip_fence(content: str) -> str:
    """Some gateways wrap JSON in ```json fences; remove them before parsing."""
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()
