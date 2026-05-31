# LLM Cost Monitor — Usage Guide

> Track, alert, and visualise LLM API spend across **any provider, any model, any project** — without owning the billing console.

---

## Project Structure

```
llm-cost-monitor/
│
├── src/                          ← core package
│   ├── providers.py              ← pricing registry for all LLM providers
│   ├── monitor.py                ← background daemon (real-time cost bar + alerts)
│   ├── cost_tracker.py           ← in-process logger (drop into your own project)
│   └── dashboard.py              ← on-demand CLI charts + CSV export
│
├── demo_session.py               ← smoke-test: writes fake events across 4 providers
│
├── .vscode/
│   └── tasks.json                ← VS Code task runner (auto-launch monitor, dashboard shortcuts)
│
├── requirements.txt              ← plyer (alerts) + plotext (charts)
├── README.md                     ← quick-start reference
├── USAGE_GUIDE.md                ← this file
└── .gitignore
```

### What each file does

| File | Role | When to touch it |
|---|---|---|
| `providers.py` | Stores USD/1M token prices for every provider and model. Resolves model strings by substring match. | Add a new provider or update prices |
| `monitor.py` | Tails `cost_log.jsonl` + Claude Code CLI logs every 3 s. Renders a live terminal bar. Fires desktop alerts at 90 % and 100 % of budget. Writes to SQLite every 15 s. | Run once per work session |
| `cost_tracker.py` | Tiny class you import into your own code. Call `.record()` after each LLM response — it writes a JSONL line the monitor picks up instantly. | Copy/import into every project that calls an LLM |
| `dashboard.py` | Reads the SQLite DB. Renders ASCII bar / line charts in the terminal via `plotext`. Exports CSV. | Run on demand to review spend |
| `demo_session.py` | Writes 8 fake events across Anthropic, OpenAI, Google, Mistral to test the monitor without real API calls. | First-time setup / CI smoke test |

---

## How the data flows

```
Your project code
      │
      │  tracker.record(model, input_tokens, output_tokens, caller)
      ▼
cost_log.jsonl  ──────────────────────────────────────┐
                                                       │  monitor.py polls every 3 s
Claude Code CLI                                        │  accumulates totals in memory
~/.claude/projects/**/*.jsonl  ───────────────────────┘
                                                       │
                                                       │  every 15 s (or Ctrl+C)
                                                       ▼
                                              ~/.llm_cost_monitor/usage.db  (SQLite)
                                                       │
                                                       │  dashboard.py reads on demand
                                                       ▼
                                              terminal charts / CSV report
```

---

## Installation

```bash
git clone https://github.com/varunmundas-de-stack/llm-cost-monitor
cd llm-cost-monitor

pip install plyer plotext       # plyer = desktop alerts, plotext = terminal charts
```

---

## Running the monitor

### Basic

```bash
python src/monitor.py
# uses $0.50 budget, project name = current folder, fallback pricing = claude-sonnet
```

### With options

```bash
python src/monitor.py --limit 1.00 --project my-pipeline --fallback gpt-4o
```

### All flags

| Flag | Default | Purpose |
|---|---|---|
| `--limit` | `0.50` | Daily budget in USD |
| `--fallback` | `claude-sonnet` | Pricing to use when model string is unrecognised |
| `--project` | folder name | Label shown in alerts and stored in DB |
| `--log` | `./cost_log.jsonl` | Path to the JSONL log your code writes |
| `--history` | — | Print last N days from DB and exit |
| `--days` | `30` | Days of history to show |
| `--providers` | — | List all known providers and their prices, then exit |

### Environment variable equivalents (useful for CI / `.env` files)

```bash
COST_LIMIT_USD=2.00
PROJECT_NAME=cpg-pipeline
COST_FALLBACK_MODEL=claude-sonnet
COST_LOG_PATH=./logs/cost_log.jsonl
USAGE_DB_PATH=~/.llm_cost_monitor/usage.db
MONITOR_POLL_SECS=5
```

---

## Integrating `cost_tracker.py` into your project

Copy `src/cost_tracker.py` and `src/providers.py` into your project (or install this repo as a local package). Then instrument your LLM calls:

### Anthropic (Claude)

```python
import anthropic
from cost_tracker import CostTracker

client  = anthropic.Anthropic()
tracker = CostTracker(project="my-rag-app", log_path="cost_log.jsonl")

response = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Summarise this document..."}]
)

tracker.record_anthropic(response, caller="summariser")
```

Expected monitor output:
```
providers : anthropic=$0.0042
callers   : summariser=$0.0042
```

---

### OpenAI (GPT-4o, o3, etc.)

```python
from openai import OpenAI
from cost_tracker import CostTracker

client  = OpenAI()
tracker = CostTracker(project="code-review-bot", log_path="cost_log.jsonl")

response = client.chat.completions.create(
    model="gpt-4o",
    messages=[{"role": "user", "content": "Review this PR diff..."}]
)

tracker.record_openai(response, caller="pr_reviewer")
```

Expected monitor output:
```
providers : openai=$0.0031
callers   : pr_reviewer=$0.0031
```

---

### Google Gemini

```python
import google.generativeai as genai
from cost_tracker import CostTracker

genai.configure(api_key="YOUR_KEY")
model   = genai.GenerativeModel("gemini-2.0-flash")
tracker = CostTracker(project="data-extractor", log_path="cost_log.jsonl")

response = model.generate_content("Extract entities from this text...")

tracker.record_google(response, model="gemini-2.0-flash", caller="entity_extractor")
```

Expected monitor output:
```
providers : google=$0.0003
callers   : entity_extractor=$0.0003
```

---

### Mistral

```python
from mistralai.client import MistralClient
from cost_tracker import CostTracker

client  = MistralClient(api_key="YOUR_KEY")
tracker = CostTracker(project="translation-svc", log_path="cost_log.jsonl")

response = client.chat(
    model="mistral-large-latest",
    messages=[{"role": "user", "content": "Translate to French..."}]
)

# Mistral uses same schema as OpenAI — use record_openai helper
tracker.record_openai(response, caller="translator")
```

---

### Any other provider (manual record)

If the provider isn't natively supported, extract token counts manually:

```python
tracker.record(
    model="my-provider/my-model-v2",   # substring matched against providers.py
    input_tokens=response.usage.prompt_tokens,
    output_tokens=response.usage.completion_tokens,
    caller="my_pipeline_step",
    extra={"run_id": "abc123"}          # optional metadata stored in JSONL
)
```

---

### Multi-provider pipeline (e.g. router pattern)

```python
tracker = CostTracker(project="smart-router", log_path="cost_log.jsonl")

# Step 1: classify with cheap model
clf_resp = openai_client.chat.completions.create(model="gpt-4o-mini", ...)
tracker.record_openai(clf_resp, caller="classifier")

# Step 2: route complex queries to powerful model
if is_complex:
    ans_resp = anthropic_client.messages.create(model="claude-opus-4-20250514", ...)
    tracker.record_anthropic(ans_resp, caller="complex_answerer")
else:
    ans_resp = openai_client.chat.completions.create(model="gpt-4o-mini", ...)
    tracker.record_openai(ans_resp, caller="simple_answerer")

tracker.summary()   # prints session breakdown at end
```

Expected dashboard breakdown:
```
By Provider
  openai        $0.0008    35%   ███
  anthropic     $0.0015    65%   ██████

By Caller
  classifier      $0.0002   9%   █
  complex_answerer $0.0015  65%   ██████
  simple_answerer  $0.0006  26%   ███
```

---

## Running the dashboard

The dashboard is **on-demand only** — it never auto-refreshes. Run it any time the monitor is running (or after it has stopped).

### Interactive menu

```bash
python src/dashboard.py
```

```
╔══════════════════════════════════════════════════╗
║  LLM Cost Dashboard v2.0.0                       ║
║  Last 30 days  ·  Total: $1.65756                ║
╚══════════════════════════════════════════════════╝
  1  Bar chart — cost by provider
  2  Line chart — daily cost trend
  3  Bar chart — cost by model
  4  Bar chart — cost by caller / pipeline step
  5  Summary table
  6  Export CSV
  7  Change date range
  q  Quit
```

### Direct (non-interactive)

```bash
python src/dashboard.py --chart bar       # provider bar chart
python src/dashboard.py --chart line      # daily trend line chart
python src/dashboard.py --chart model     # by model
python src/dashboard.py --chart caller    # by pipeline step / caller
python src/dashboard.py --summary         # text table only
python src/dashboard.py --csv             # export CSV (auto-named by date)
python src/dashboard.py --csv --out spend_june.csv
python src/dashboard.py --days 7          # any command, last 7 days only
python src/dashboard.py --project my-app  # filter to one project
```

---

## Using with Claude Code CLI (no code changes needed)

The monitor watches `~/.claude/projects/**/*.jsonl` automatically. No instrumentation required.

```bash
# Just start the monitor before your Claude Code session
python src/monitor.py --limit 1.00 --project claude-code

# Open VS Code / run claude commands as normal
# Monitor picks up spend in real time
```

Alerts fire at 90 % and 100 % of your limit via desktop toast (Windows/macOS/Linux) with terminal bell fallback.

---

## Adding a new LLM provider

Edit `src/providers.py` — one dict entry is all that's needed:

```python
PROVIDERS = {
    ...
    "myprovider": {
        "my-model-fast":  {"input": 0.10, "output": 0.40},
        "my-model-large": {"input": 2.00, "output": 8.00},
    },
}
```

The monitor resolves model strings by **longest substring match** — so `"my-model-fast-20250601"` in a log event will match `"my-model-fast"` automatically.

---

## What to expect per provider

| Provider | Cheapest model | Approx cost for 10k input + 1k output |
|---|---|---|
| Anthropic | claude-haiku-3-5 | ~$0.012 |
| OpenAI | gpt-4o-mini | ~$0.002 |
| Google | gemini-2.0-flash | ~$0.001 |
| Mistral | mistral-small | ~$0.002 |
| Cohere | command-r | ~$0.002 |
| Meta (Llama via API) | llama-3-8b | ~$0.002 |
| Anthropic | claude-opus-4 | ~$0.225 |
| OpenAI | gpt-4 | ~$0.360 |

> Claude Code CLI defaults to **Opus** — this is why 3 questions can cost $0.12+. Force Sonnet via `~/.claude/settings.json` → `"model": "claude-sonnet-4-20250514"` and use `.claudeignore` to reduce workspace context.

---

## VS Code integration

All dashboard and monitor commands are available as VS Code tasks (`Ctrl+Shift+P` → `Tasks: Run Task`):

- `LLM Cost Monitor (background)` — auto-launches on folder open, prompts for budget
- `Dashboard — interactive menu`
- `Dashboard — cost by provider (bar)`
- `Dashboard — daily trend (line)`
- `Dashboard — cost by model`
- `Dashboard — cost by caller`
- `Dashboard — export CSV (30 days)`
- `Dashboard — summary table`
- `Run Demo Session`
- `List All Providers & Pricing`

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Monitor shows 0% after demo runs | Timestamp timezone mismatch (UTC vs local) | `demo_session.py` uses `datetime.now()` — ensure you're on latest version |
| Dashboard shows only 1 provider | DB not yet flushed — monitor writes every 15 s | Wait 15 s after demo finishes, or `Ctrl+C` the monitor |
| `sqlite3.IntegrityError` on startup | Old DB has conflicting schema | `Remove-Item -Recurse -Force "$env:USERPROFILE\.llm_cost_monitor"` |
| Monitor status block scrolls instead of updating | Terminal too narrow — lines wrap | Widen terminal or monitor auto-truncates to terminal width |
| No desktop alert on macOS | `plyer` not installed | `pip install plyer` |
| `providers.py not found` error | Running monitor from wrong directory | Always run from repo root: `python src/monitor.py` |
