"""
cost_tracker.py — Lightweight in-process API call logger.

Drop this into ANY project that calls an LLM.
Works with Anthropic, OpenAI, Google Gemini, Mistral, Cohere, or any provider
that returns input_tokens + output_tokens in its response.

Usage:
    from cost_tracker import CostTracker
    tracker = CostTracker(project="my-app", log_path="cost_log.jsonl")

    # After any LLM call:
    tracker.record(
        model="claude-sonnet-4-20250514",
        input_tokens=1200,
        output_tokens=340,
        caller="step_7_semantic_mapping",   # optional label
        extra={"pipeline_id": "run-42"}     # optional metadata
    )

    # Print session summary anytime:
    tracker.summary()
"""

from __future__ import annotations
import json, time, os
from datetime import datetime, date
from pathlib import Path
from collections import defaultdict
from typing import Optional

from providers import calc_cost


class CostTracker:
    def __init__(
        self,
        project: str = "",
        log_path: str = "cost_log.jsonl",
        echo: bool = True,
    ):
        self.project   = project or Path.cwd().name
        self.log_path  = Path(log_path)
        self.echo      = echo
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

        # session accumulators
        self._session_cost  = 0.0
        self._session_in    = 0
        self._session_out   = 0
        self._session_calls = 0
        self._by_caller: dict[str, float] = defaultdict(float)
        self._by_model:  dict[str, float] = defaultdict(float)

    def record(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        caller: str = "api_call",
        extra: Optional[dict] = None,
    ) -> float:
        """
        Log one LLM call. Returns cost in USD.
        Appends a JSON line to cost_log.jsonl compatible with monitor.py.
        """
        cost, provider, model_key = calc_cost(model, input_tokens, output_tokens)

        event = {
            "timestamp":    datetime.utcnow().isoformat() + "Z",
            "project":      self.project,
            "caller":       caller,
            "provider":     provider,
            "model":        model,
            "model_key":    model_key,
            "cost_usd":     round(cost, 7),
            "usage": {
                "input_tokens":  input_tokens,
                "output_tokens": output_tokens,
            },
        }
        if extra:
            event["extra"] = extra

        # append to JSONL
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

        # update session totals
        self._session_cost  += cost
        self._session_in    += input_tokens
        self._session_out   += output_tokens
        self._session_calls += 1
        self._by_caller[caller]    += cost
        self._by_model[model_key]  += cost

        if self.echo:
            print(
                f"  [cost] {caller} → {provider}/{model_key} "
                f"in={input_tokens:,} out={output_tokens:,} "
                f"cost=${cost:.5f}  session=${self._session_cost:.5f}"
            )

        return cost

    def summary(self) -> None:
        print(f"\n  ── CostTracker session summary ({self.project}) ──")
        print(f"  Calls : {self._session_calls}")
        print(f"  Input : {self._session_in:,} tokens")
        print(f"  Output: {self._session_out:,} tokens")
        print(f"  Total : ${self._session_cost:.5f}")
        if self._by_caller:
            print("  By caller:")
            for c, v in sorted(self._by_caller.items(), key=lambda x: -x[1]):
                print(f"    {c:<35} ${v:.5f}")
        if self._by_model:
            print("  By model:")
            for m, v in sorted(self._by_model.items(), key=lambda x: -x[1]):
                print(f"    {m:<35} ${v:.5f}")

    # ── convenience helpers ────────────────────────────────────────────────

    @classmethod
    def from_openai_response(cls, resp, caller="", **kw) -> "CostTracker":
        """Pass an openai.ChatCompletion response to auto-extract tokens."""
        raise NotImplementedError("Use instance.record_openai(response, caller)")

    def record_openai(self, response, caller: str = "openai_call", extra: dict = None) -> float:
        """Auto-record from an openai SDK response object."""
        usage = response.usage
        return self.record(
            model=response.model,
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
            caller=caller,
            extra=extra,
        )

    def record_anthropic(self, response, caller: str = "anthropic_call", extra: dict = None) -> float:
        """Auto-record from an anthropic SDK response object."""
        return self.record(
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            caller=caller,
            extra=extra,
        )

    def record_google(self, response, model: str, caller: str = "google_call", extra: dict = None) -> float:
        """Auto-record from a google-generativeai SDK response object."""
        meta = response.usage_metadata
        return self.record(
            model=model,
            input_tokens=meta.prompt_token_count,
            output_tokens=meta.candidates_token_count,
            caller=caller,
            extra=extra,
        )
