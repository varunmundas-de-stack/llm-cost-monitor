"""
providers.py — LLM Provider & Model Pricing Registry

Supports: Anthropic, OpenAI, Google (Gemini), Mistral, AWS Bedrock aliases, Azure OpenAI aliases.
Add new providers/models by extending PROVIDERS dict — no other file changes needed.

All prices in USD per 1,000,000 tokens.
"""

from __future__ import annotations
from typing import Optional

# ── Pricing table ─────────────────────────────────────────────────────────────
# Structure: PROVIDERS[provider][model_key] = {"input": float, "output": float}
# model_key is a lowercase substring matched against model strings at runtime.

PROVIDERS: dict[str, dict[str, dict]] = {
    "anthropic": {
        "claude-haiku-3-5":      {"input": 0.80,   "output": 4.00},
        "claude-haiku":          {"input": 0.80,   "output": 4.00},
        "claude-sonnet-4":       {"input": 3.00,   "output": 15.00},
        "claude-sonnet-3-7":     {"input": 3.00,   "output": 15.00},
        "claude-sonnet-3-5":     {"input": 3.00,   "output": 15.00},
        "claude-sonnet":         {"input": 3.00,   "output": 15.00},
        "claude-opus-4":         {"input": 15.00,  "output": 75.00},
        "claude-opus-3":         {"input": 15.00,  "output": 75.00},
        "claude-opus":           {"input": 15.00,  "output": 75.00},
    },
    "openai": {
        "gpt-4o-mini":           {"input": 0.15,   "output": 0.60},
        "gpt-4o":                {"input": 2.50,   "output": 10.00},
        "gpt-4-turbo":           {"input": 10.00,  "output": 30.00},
        "gpt-4":                 {"input": 30.00,  "output": 60.00},
        "gpt-3.5-turbo":         {"input": 0.50,   "output": 1.50},
        "o1-mini":               {"input": 1.10,   "output": 4.40},
        "o1":                    {"input": 15.00,  "output": 60.00},
        "o3-mini":               {"input": 1.10,   "output": 4.40},
        "o3":                    {"input": 10.00,  "output": 40.00},
    },
    "google": {
        "gemini-1.5-flash":      {"input": 0.075,  "output": 0.30},
        "gemini-1.5-pro":        {"input": 1.25,   "output": 5.00},
        "gemini-2.0-flash":      {"input": 0.10,   "output": 0.40},
        "gemini-2.5-pro":        {"input": 1.25,   "output": 10.00},
        "gemini-2.5-flash":      {"input": 0.15,   "output": 0.60},
        "gemini-ultra":          {"input": 7.00,   "output": 21.00},
    },
    "mistral": {
        "mistral-small":         {"input": 0.20,   "output": 0.60},
        "mistral-medium":        {"input": 2.70,   "output": 8.10},
        "mistral-large":         {"input": 2.00,   "output": 6.00},
        "codestral":             {"input": 0.20,   "output": 0.60},
        "mistral-7b":            {"input": 0.25,   "output": 0.25},
        "mixtral-8x7b":          {"input": 0.65,   "output": 0.65},
        "mixtral-8x22b":         {"input": 2.00,   "output": 6.00},
    },
    "cohere": {
        "command-r-plus":        {"input": 2.50,   "output": 10.00},
        "command-r":             {"input": 0.15,   "output": 0.60},
        "command":               {"input": 1.00,   "output": 2.00},
    },
    "meta": {
        "llama-3-70b":           {"input": 0.90,   "output": 0.90},
        "llama-3-8b":            {"input": 0.20,   "output": 0.20},
        "llama-3-1-405b":        {"input": 5.32,   "output": 16.00},
        "llama-3-1-70b":         {"input": 0.72,   "output": 0.72},
        "llama-3-2":             {"input": 0.20,   "output": 0.60},
    },
}

# ── Aliases: map common short names to provider lookups ──────────────────────
# Used when event logs contain abbreviated model names (e.g. "haiku", "gpt4o")
ALIASES: dict[str, tuple[str, str]] = {
    "haiku":        ("anthropic", "claude-haiku"),
    "sonnet":       ("anthropic", "claude-sonnet"),
    "opus":         ("anthropic", "claude-opus"),
    "gpt4o":        ("openai",    "gpt-4o"),
    "gpt4o-mini":   ("openai",    "gpt-4o-mini"),
    "gpt4":         ("openai",    "gpt-4"),
    "gpt35":        ("openai",    "gpt-3.5-turbo"),
    "flash":        ("google",    "gemini-2.0-flash"),
    "gemini-flash": ("google",    "gemini-2.0-flash"),
    "gemini-pro":   ("google",    "gemini-2.5-pro"),
}

# ── Fallback pricing when model is unknown ────────────────────────────────────
FALLBACK_PRICE = {"input": 3.00, "output": 15.00}   # sonnet-equivalent


def resolve(model_str: str) -> tuple[str, str, dict]:
    """
    Resolve a model string to (provider, model_key, price_dict).
    Matching priority:
      1. Exact alias match
      2. Substring match from longest key first within each provider
      3. Fallback
    """
    if not model_str:
        return ("unknown", "unknown", FALLBACK_PRICE)

    m = model_str.lower().strip()

    # 1. Alias lookup
    if m in ALIASES:
        prov, key = ALIASES[m]
        price = _lookup(prov, key)
        if price:
            return (prov, key, price)

    # 2. Substring match (longest key wins → most specific)
    for provider, models in PROVIDERS.items():
        for key in sorted(models, key=len, reverse=True):
            if key in m:
                return (provider, key, models[key])

    # 3. Fallback
    return ("unknown", model_str, FALLBACK_PRICE)


def _lookup(provider: str, key: str) -> Optional[dict]:
    models = PROVIDERS.get(provider, {})
    for k in sorted(models, key=len, reverse=True):
        if k in key or key in k:
            return models[k]
    return None


def calc_cost(model_str: str, input_tokens: int, output_tokens: int) -> tuple[float, str, str]:
    """
    Returns (cost_usd, provider, model_key).
    Convenience wrapper used by monitor and cost_tracker.
    """
    provider, key, price = resolve(model_str)
    cost = (input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000
    return (cost, provider, key)


def list_providers() -> None:
    """Pretty-print all known providers and their models."""
    for prov, models in PROVIDERS.items():
        print(f"\n  [{prov.upper()}]")
        for key, p in models.items():
            print(f"    {key:<30}  in=${p['input']:.3f}  out=${p['output']:.3f}")
