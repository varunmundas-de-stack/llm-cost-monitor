# llm-cost-monitor

> **Provider-agnostic · Model-agnostic · Project-agnostic**  
> Background daemon that watches your LLM API usage in real time, fires desktop alerts before you blow your budget, persists daily spend to SQLite, and renders on-demand terminal charts with CSV export.

---

## What it does

| Feature | Detail |
|---|---|
| **Real-time terminal bar** | Live cost / budget % updated every 3 s, overwrites in place |
| **Desktop alerts** | Toast popup at 90% and 100% of budget (Windows / macOS / Linux) |
| **Multi-source ingestion** | Reads `cost_log.jsonl` (direct API) + Claude Code CLI session logs simultaneously |
| **Multi-provider pricing** | Anthropic, OpenAI, Google Gemini, Mistral, Cohere, Meta (Llama) |
| **Breakdown by provider, model, caller** | See which function / pipeline step is burning the most |
| **SQLite history** | Daily usage upserted to `~/.llm_cost_monitor/usage.db` every 15 s |
| **On-demand dashboard** | ASCII bar / line charts in terminal via `plotext` |
| **CSV export** | One command to download full spend history |
| **No API key required** | Reads local log files only — works when you don't own the billing console |

---

## Project structure

```
llm-cost-monitor/
│
├── src/
│   ├── providers.py      ← pricing registry (add new providers here)
│   ├── monitor.py        ← background daemon (real-time bar + alerts + DB)
│   ├── cost_tracker.py   ← in-process logger (drop into your project)
│   └── dashboard.py      ← on-demand charts + CSV export
│
├── demo_session.py       ← smoke-test: fake events across 4 providers
├── .vscode/tasks.json    ← auto-launch monitor + all dashboard shortcuts
├── requirements.txt
├── README.md
└── USAGE_GUIDE.md        ← full per-provider integration guide
```

---

## Quick start

```bash
git clone https://github.com/varunmundas-de-stack/llm-cost-monitor
cd llm-cost-monitor

pip install plyer plotext      # plyer = desktop alerts, plotext = terminal charts

# Terminal 1 — start the monitor
python src/monitor.py --limit 0.50 --project my-app

# Terminal 2 — run your code / demo
python demo_session.py

# Terminal 3 — open dashboard any time
python src/dashboard.py
```

---

## Integrate into your project

### Option A — Manual record (any provider)

```python
from src.cost_tracker import CostTracker

tracker = CostTracker(project="my-app")

tracker.record(
    model="claude-sonnet-4-20250514",
    input_tokens=response.usage.input_tokens,
    output_tokens=response.usage.output_tokens,
    caller="step_7_semantic_mapping",
)
```

### Option B — SDK helpers

```python
tracker.record_anthropic(response, caller="step_7")        # Anthropic
tracker.record_openai(response, caller="classifier")        # OpenAI / Mistral
tracker.record_google(response, model="gemini-2.0-flash",  # Google Gemini
                      caller="extractor")
```

The tracker appends to `cost_log.jsonl` — the monitor tails it every 3 s.

---

## Monitor CLI

```
python src/monitor.py [options]

  --limit      Budget in USD              (default: 0.50, or COST_LIMIT_USD env)
  --fallback   Pricing model to assume    (default: claude-sonnet)
  --project    Label for alerts + DB      (default: current folder name)
  --log        Path to cost_log.jsonl     (default: ./cost_log.jsonl)
  --history    Print last N days and exit
  --days       Days of history            (default: 30)
  --providers  List all known providers and exit
```

---

## Dashboard CLI

```
python src/dashboard.py [options]

  --chart bar     Cost by provider (bar chart)
  --chart line    Daily cost trend (line chart)
  --chart model   Cost by model (bar chart)
  --chart caller  Cost by pipeline step (bar chart)
  --summary       Text summary table only
  --csv           Export full history to CSV
  --out FILE      CSV output path (default: llm_cost_report_YYYY-MM-DD.csv)
  --days N        Days of history (default: 30)
  --project NAME  Filter to one project
```

Or run without flags for the **interactive menu** (options 1–7).

---

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `COST_LIMIT_USD` | `0.50` | Default budget |
| `COST_LOG_PATH` | `./cost_log.jsonl` | Log file location |
| `COST_FALLBACK_MODEL` | `claude-sonnet` | Fallback pricing when model unknown |
| `PROJECT_NAME` | cwd folder name | Project label |
| `USAGE_DB_PATH` | `~/.llm_cost_monitor/usage.db` | SQLite DB location |
| `MONITOR_POLL_SECS` | `3` | Poll interval in seconds |

---

## Adding a new provider

Edit `src/providers.py` — one dict entry:

```python
"myprovider": {
    "my-model-fast":  {"input": 0.10, "output": 0.40},
    "my-model-large": {"input": 2.00, "output": 8.00},
},
```

No other changes needed. Pricing is resolved by longest substring match against the model string in each log event.

---

## Cost log schema (`cost_log.jsonl`)

Each line written by `cost_tracker.py`:

```json
{
  "timestamp":    "2026-06-01T10:23:45.123Z",
  "project":      "my-app",
  "caller":       "step_7_semantic_mapping",
  "provider":     "anthropic",
  "model":        "claude-sonnet-4-20250514",
  "model_key":    "claude-sonnet-4",
  "cost_usd":     0.0047821,
  "usage": {
    "input_tokens":  2341,
    "output_tokens":  487
  }
}
```

The monitor also reads Claude Code CLI's native `~/.claude/projects/**/*.jsonl` directly — zero changes to your Claude Code workflow.

---

## VS Code integration

Open the repo in VS Code — the monitor launches silently on folder open (prompts for budget). All dashboard views are available as tasks via `Ctrl+Shift+P` → `Tasks: Run Task`.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Monitor stuck at 0% | Timestamp timezone mismatch — ensure `demo_session.py` uses `datetime.now()` not `utcnow()` |
| Dashboard shows only 1 provider | Monitor flushes to DB every 15 s — wait, or `Ctrl+C` to force flush |
| `sqlite3.IntegrityError` on startup | Old DB has conflicting schema — delete `~/.llm_cost_monitor/` and restart |
| Status block scrolling instead of updating | Widen terminal — monitor auto-truncates to terminal width |

See `USAGE_GUIDE.md` for full per-provider integration examples and expected cost ranges.

---

## License

MIT
