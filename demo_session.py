"""
demo_session.py — Simulate LLM API calls to test the monitor without spending money.

Writes fake cost_log.jsonl events across multiple providers so you can watch
monitor.py respond in real time — budget warnings, provider breakdown, etc.

Usage:
  # Terminal 1: start monitor
  python src/monitor.py --limit 0.10 --project demo

  # Terminal 2: run simulation
  python demo_session.py
"""

import json, time, random
from datetime import datetime
from pathlib import Path

LOG_FILE = Path("cost_log.jsonl")

SCENARIOS = [
    # (provider, model, caller, inp_range, out_range)
    ("anthropic", "claude-haiku-3-5-20241022",   "classifier",          (500,  1200),  (50,  200)),
    ("anthropic", "claude-sonnet-4-20250514",     "semantic_mapping",   (2000, 5000),  (300, 800)),
    ("anthropic", "claude-opus-4-20250514",       "complex_reasoning",  (4000, 8000),  (500, 1500)),
    ("openai",    "gpt-4o-mini",                  "embeddings_prep",    (800,  2000),  (100, 300)),
    ("openai",    "gpt-4o",                       "code_generation",    (3000, 6000),  (400, 1200)),
    ("google",    "gemini-2.0-flash",             "data_extraction",    (1000, 3000),  (200, 600)),
    ("google",    "gemini-2.5-pro",               "summarization",      (5000, 10000), (600, 2000)),
    ("mistral",   "mistral-large-latest",         "translation",        (1500, 4000),  (250, 700)),
]


def fake_event(provider, model, caller, inp_range, out_range):
    inp = random.randint(*inp_range)
    out = random.randint(*out_range)
    return {
        #"timestamp": datetime.utcnow().isoformat() + "Z",
        "timestamp": datetime.now().isoformat() + "Z",
        "project":   "demo",
        "caller":    caller,
        "provider":  provider,
        "model":     model,
        "usage": {
            "input_tokens":  inp,
            "output_tokens": out,
        },
    }


def run():
    print(f"Writing fake LLM events to {LOG_FILE} ...")
    print("Watch the monitor update in Terminal 1.\n")

    total = 0
    for i, scenario in enumerate(SCENARIOS):
        ev = fake_event(*scenario)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")

        inp   = ev["usage"]["input_tokens"]
        out   = ev["usage"]["output_tokens"]
        total += 1
        print(f"  [{i+1:02d}] {ev['provider']}/{ev['model'][:30]:<32}  "
              f"caller={ev['caller']:<22}  in={inp:,}  out={out:,}")

        delay = random.uniform(1.5, 4.0)
        time.sleep(delay)

    print(f"\nDone — wrote {total} fake events to {LOG_FILE}")
    print("Check monitor.py output for live cost breakdown by provider and caller.")


if __name__ == "__main__":
    run()
