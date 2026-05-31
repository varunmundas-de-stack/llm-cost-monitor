"""
monitor.py — Universal LLM Cost Monitor (background daemon)

Provider-agnostic: Anthropic, OpenAI, Google, Mistral, Cohere, etc.
Project-agnostic: reads any cost_log.jsonl + Claude Code CLI session logs.
Model-agnostic:   pricing resolved dynamically from providers.py.

Usage:
  python monitor.py                              # $0.50 limit, auto-detect project
  python monitor.py --limit 1.00                 # custom budget
  python monitor.py --limit 0.25 --fallback opus # assume opus if model unknown
  python monitor.py --project myapp             # label for alerts
  python monitor.py --log path/to/cost_log.jsonl # custom log file
  python monitor.py --history                   # show last 30 days
  python monitor.py --history --days 7          # show last 7 days
  python monitor.py --providers                 # list all known providers/prices

Auto-launch from VS Code: see .vscode/tasks.json
"""

from __future__ import annotations
import os, sys, json, time, glob, argparse, sqlite3
from datetime import datetime, date
from pathlib import Path
from collections import defaultdict

VERSION = "2.0.0"
USAGE_DB   = Path(os.getenv("USAGE_DB_PATH", Path.home() / ".llm_cost_monitor" / "usage.db"))
POLL_SECS  = int(os.getenv("MONITOR_POLL_SECS", "3"))
ALERT_COOLDOWN = 1800   # 30 min between repeat "over budget" alerts

# Claude Code CLI session log dirs (platform-aware)
CLI_LOG_DIRS = [
    Path.home() / ".claude" / "projects",
    Path(os.environ.get("APPDATA", Path.home())) / "Claude" / "projects",
]

# ── Lazy import providers (keeps this file standalone-ish for quick run) ──────
try:
    from providers import calc_cost, list_providers
except ImportError:
    def calc_cost(model, inp, out):
        # bare fallback: sonnet prices
        return ((inp * 3.0 + out * 15.0) / 1_000_000, "unknown", model)
    def list_providers():
        print("providers.py not found — using sonnet fallback pricing.")


# ── Desktop / terminal notifications ──────────────────────────────────────────
def notify(title: str, msg: str) -> None:
    try:
        from plyer import notification
        notification.notify(title=title, message=msg, timeout=9)
        return
    except Exception:
        pass
    # Windows native toast (no extra deps)
    try:
        import subprocess
        ps = (
            f'Add-Type -AssemblyName System.Windows.Forms;'
            f'$n=[System.Windows.Forms.NotifyIcon]::new();'
            f'$n.Icon=[System.Drawing.SystemIcons]::Information;'
            f'$n.Visible=$true;'
            f'$n.ShowBalloonTip(8000,"{title}","{msg}",'
            f'[System.Windows.Forms.ToolTipIcon]::Warning);'
            f'Start-Sleep 9; $n.Visible=$false'
        )
        subprocess.Popen(["powershell", "-WindowStyle", "Hidden", "-Command", ps])
        return
    except Exception:
        pass
    # macOS osascript
    try:
        import subprocess
        subprocess.Popen(["osascript", "-e",
            f'display notification "{msg}" with title "{title}"'])
        return
    except Exception:
        pass
    # Final fallback: terminal bell + colour
    print(f"\a\033[1;31m{'='*55}\n[ALERT] {title}\n        {msg}\n{'='*55}\033[0m")


# ── SQLite persistence ─────────────────────────────────────────────────────────
def db_init() -> sqlite3.Connection:
    USAGE_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(USAGE_DB))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS daily_usage (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at     TEXT NOT NULL,
            date          TEXT NOT NULL,
            project       TEXT NOT NULL,
            caller        TEXT NOT NULL,
            provider      TEXT DEFAULT 'unknown',
            model         TEXT NOT NULL,
            input_tokens  INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            cost_usd      REAL DEFAULT 0.0
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_date     ON daily_usage(date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_project  ON daily_usage(project)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider ON daily_usage(provider)")
    # unique index enables upsert per (date, project, caller)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_upsert
        ON daily_usage(date, project, caller)
    """)
    conn.commit()
    return conn


def db_log_session(conn: sqlite3.Connection, tracker: "CostTracker") -> None:
    """Upsert today's session — safe to call every poll cycle."""
    today = date.today().isoformat()
    now   = datetime.utcnow().isoformat()
    rows  = []
    for caller, cost in tracker.by_caller.items():
        # pick dominant model and provider for this caller
        best_model    = max(tracker.by_model,    key=tracker.by_model.get,    default="unknown")
        best_provider = max(tracker.by_provider, key=tracker.by_provider.get, default="unknown")
        rows.append((now, today, tracker.project, caller, best_provider, best_model,
                     tracker.total_input, tracker.total_output, round(cost, 7)))
    if not rows:
        rows.append((now, today, tracker.project, "session", "unknown", tracker.fallback_model,
                     tracker.total_input, tracker.total_output, round(tracker.total_cost, 7)))
    conn.executemany("""
        INSERT INTO daily_usage
          (logged_at, date, project, caller, provider, model, input_tokens, output_tokens, cost_usd)
        VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(date, project, caller) DO UPDATE SET
          logged_at     = excluded.logged_at,
          provider      = excluded.provider,
          model         = excluded.model,
          input_tokens  = excluded.input_tokens,
          output_tokens = excluded.output_tokens,
          cost_usd      = excluded.cost_usd
    """, rows)
    conn.commit()


def db_print_history(conn: sqlite3.Connection, project: str = None, days: int = 30) -> None:
    where  = "WHERE date >= date('now', ?)"
    params = [f"-{days} days"]
    if project:
        where  += " AND project = ?"
        params.append(project)
    rows = conn.execute(f"""
        SELECT date, project, provider, caller, model,
               SUM(input_tokens), SUM(output_tokens), SUM(cost_usd)
        FROM daily_usage {where}
        GROUP BY date, project, caller
        ORDER BY date DESC, cost_usd DESC
    """, params).fetchall()

    if not rows:
        print("  No history found.")
        return

    hdr = f"  {'Date':<12} {'Project':<16} {'Provider':<12} {'Caller':<22} {'Model':<14} {'In':>8} {'Out':>8} {'Cost USD':>10}"
    print(f"\n{hdr}")
    print("  " + "─" * len(hdr))
    for r in rows:
        print(f"  {r[0]:<12} {r[1]:<16} {r[2]:<12} {r[3]:<22} {r[4]:<14} {r[5]:>8,} {r[6]:>8,} ${r[7]:>9.5f}")
    total = sum(r[7] for r in rows)
    print(f"\n  {'Total (last ' + str(days) + ' days)':<85} ${total:>9.5f}")


# ── Core tracker ──────────────────────────────────────────────────────────────
class CostTracker:
    def __init__(self, limit: float, fallback_model: str, project: str):
        self.limit          = limit
        self.fallback_model = fallback_model
        self.project        = project
        self.offsets: dict[str, int] = {}

        self._date          = date.today()
        self.total_cost     = 0.0
        self.total_input    = 0
        self.total_output   = 0
        self.total_calls    = 0
        self.by_caller:   dict[str, float] = defaultdict(float)
        self.by_model:    dict[str, float] = defaultdict(float)
        self.by_provider: dict[str, float] = defaultdict(float)

        self.alerted_warn    = False
        self.last_over_alert = 0.0

    def _maybe_day_reset(self, conn=None) -> None:
        today = date.today()
        if today != self._date:
            if conn and self.total_calls > 0:
                db_log_session(conn, self)
            self._date = today
            self.total_cost = self.total_input = self.total_output = self.total_calls = 0
            self.by_caller.clear(); self.by_model.clear(); self.by_provider.clear()
            self.alerted_warn = False; self.last_over_alert = 0.0

    def ingest(self, path: str, today_str: str) -> None:
        """Tail-read new lines from a JSONL file since last offset."""
        offset = self.offsets.get(path, 0)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(offset)
                for line in f:
                    self._process(line.strip(), today_str)
                self.offsets[path] = f.tell()
        except OSError:
            pass

    def _process(self, line: str, today_str: str) -> None:
        if not line:
            return
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            return

        # Filter to today's events
        ts = ev.get("timestamp", "")
        if today_str and ts and not ts.startswith(today_str):
            return

        # Extract token counts — support multiple schema shapes
        usage = (
            ev.get("usage") or
            ev.get("message", {}).get("usage") or
            {}
        )
        inp = usage.get("input_tokens",  0) or usage.get("prompt_tokens",       0)
        out = usage.get("output_tokens", 0) or usage.get("completion_tokens",   0)
        if not (inp or out):
            return

        model    = ev.get("model", self.fallback_model)
        caller   = ev.get("caller") or ev.get("tool_name") or "cli-session"
        provider = ev.get("provider", "")

        # cost: use pre-computed value if present, else calculate
        if ev.get("cost_usd"):
            cost = float(ev["cost_usd"])
            if not provider:
                provider = "logged"
        else:
            cost, provider_resolved, _ = calc_cost(model, inp, out)
            if not provider:
                provider = provider_resolved

        self.total_cost    += cost
        self.total_input   += inp
        self.total_output  += out
        self.total_calls   += 1
        self.by_caller[caller]     += cost
        self.by_model[model]       += cost
        self.by_provider[provider] += cost

    def check_alerts(self) -> list[dict]:
        alerts = []
        now = time.time()
        pct = (self.total_cost / self.limit * 100) if self.limit else 0
        if pct >= 90 and not self.alerted_warn:
            self.alerted_warn = True
            alerts.append({"level": "warn", "pct": pct})
        if pct >= 100 and (now - self.last_over_alert) > ALERT_COOLDOWN:
            self.last_over_alert = now
            alerts.append({"level": "over", "pct": pct})
        return alerts


# ── File discovery ─────────────────────────────────────────────────────────────
def find_log_files(local_log: Path) -> list[str]:
    files = []
    if local_log.exists():
        files.append(str(local_log))
    for base in CLI_LOG_DIRS:
        try:
            if base.exists():
                files += glob.glob(str(base / "**" / "*.jsonl"), recursive=True)
        except Exception:
            pass
    return list(set(files))


# ── Terminal status bar ────────────────────────────────────────────────────────
def status_line(tracker: CostTracker, ts: str) -> str:
    pct    = tracker.total_cost / tracker.limit * 100 if tracker.limit else 0
    filled = min(int(pct / 5), 20)
    bar    = "█" * filled + "░" * (20 - filled)
    colour = "\033[1;31m" if pct >= 100 else "\033[1;33m" if pct >= 75 else "\033[1;32m"
    reset  = "\033[0m"

    top = (
        f"  [{ts}]  {colour}[{bar}] {pct:5.1f}%{reset}  "
        f"${tracker.total_cost:.5f} / ${tracker.limit:.2f}  "
        f"calls={tracker.total_calls}  "
        f"in={tracker.total_input:,}  out={tracker.total_output:,}"
    )

    prov_str = "  ".join(
        f"{p}=${v:.4f}" for p, v in
        sorted(tracker.by_provider.items(), key=lambda x: -x[1])
    ) if tracker.by_provider else "—"

    caller_str = "  ".join(
        f"{c}=${v:.4f}" for c, v in
        sorted(tracker.by_caller.items(), key=lambda x: -x[1])
    ) if tracker.by_caller else "—"

    try:
        width = os.get_terminal_size().columns - 4
    except OSError:
        width = 160
    line2 = f"  providers : {prov_str}"[:width]
    line3 = f"  callers   : {caller_str}"[:width]
    return f"{top}\n{line2}\n{line3}"


# ── Banner ─────────────────────────────────────────────────────────────────────
def banner(project: str, limit: float, fallback: str, log: Path) -> None:
    print("\033[1;36m")
    print("╔══════════════════════════════════════════════════════════╗")
    print(f"║  LLM Cost Monitor v{VERSION}  ·  project: {project:<16}║")
    print(f"║  Limit: ${limit:<6.2f}  Fallback: {fallback:<10}  Ctrl+C to stop  ║")
    print("╚══════════════════════════════════════════════════════════╝\033[0m")
    print(f"  Local log : {log}")
    active = [str(d) for d in CLI_LOG_DIRS if d.exists()]
    print(f"  CLI logs  : {active or 'none found'}")
    print(f"  Polling   : every {POLL_SECS}s  ·  DB: {USAGE_DB}\n")


# ── Main loop ──────────────────────────────────────────────────────────────────
def run(limit: float, fallback: str, project: str, log_path: str) -> None:
    local_log = Path(log_path)
    tracker   = CostTracker(limit, fallback, project)
    conn      = db_init()
    no_files_warned = False

    banner(project, limit, fallback, local_log)
    rendered   = False   # track whether status block is on screen
    poll_count = 0

    try:
        while True:
            poll_count += 1
            tracker._maybe_day_reset(conn)
            files = find_log_files(local_log)

            if not files and not no_files_warned:
                print("  [waiting] No log files found yet.")
                print("  Start a Claude Code session or make an API call to begin.\n")
                no_files_warned = True
            if files:
                no_files_warned = False

            for f in files:
                tracker.ingest(f, date.today().isoformat())

            alert_fired = False
            for alert in tracker.check_alerts():
                cost = tracker.total_cost
                pct  = alert["pct"]
                if rendered:
                    # erase current status block before printing alert
                    s_prev = status_line(tracker, "")
                    sys.stdout.write(f"\033[{s_prev.count(chr(10))+1}A\033[J")
                    rendered = False
                if alert["level"] == "warn":
                    notify(f"⚠️  {project} — 90% budget used",
                           f"${cost:.4f} spent ({pct:.0f}% of ${limit:.2f})")
                    print(f"\033[1;33m  [WARN] 90% budget reached — ${cost:.4f}\033[0m")
                else:
                    notify(f"🚨  {project} — BUDGET EXCEEDED",
                           f"${cost:.4f} spent ({pct:.0f}% of ${limit:.2f}) — stop now")
                    print(f"\033[1;31m  [OVER] Budget exceeded — ${cost:.4f}\033[0m")
                alert_fired = True

            ts = datetime.now().strftime("%H:%M:%S")
            s  = status_line(tracker, ts)
            n  = s.count("\n") + 1
            if rendered and not alert_fired:
                sys.stdout.write(f"\033[{n}A\033[J")
            sys.stdout.write(s + "\n")
            sys.stdout.flush()
            rendered = True
            # Flush to DB every 5 polls so dashboard always has fresh data
            if poll_count % 5 == 0 and tracker.total_calls > 0:
                db_log_session(conn, tracker)
            time.sleep(POLL_SECS)

    except KeyboardInterrupt:
        if tracker.total_calls > 0:
            db_log_session(conn, tracker)
        print(f"\n\n\033[1;32m  Monitor stopped — session saved.\033[0m")
        print(f"\n  ── Session summary ({project}) ──")
        print(f"  Total cost : ${tracker.total_cost:.5f}")
        print(f"  Total calls: {tracker.total_calls}")
        print("  By provider:")
        for p, v in sorted(tracker.by_provider.items(), key=lambda x: -x[1]):
            print(f"    {p:<20} ${v:.5f}")
        print("  By caller:")
        for c, v in sorted(tracker.by_caller.items(), key=lambda x: -x[1]):
            print(f"    {c:<35} ${v:.5f}")


# ── CLI entry ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Universal LLM Cost Monitor — provider/model/project agnostic"
    )
    p.add_argument("--limit",     type=float, default=float(os.getenv("COST_LIMIT_USD", "0.50")),
                   help="Budget in USD (default 0.50, or COST_LIMIT_USD env)")
    p.add_argument("--fallback",  default=os.getenv("COST_FALLBACK_MODEL", "claude-sonnet"),
                   help="Pricing model to assume when model string is missing")
    p.add_argument("--project",   default=os.getenv("PROJECT_NAME", Path.cwd().name),
                   help="Project label for alerts and DB (default: cwd name)")
    p.add_argument("--log",       default=os.getenv("COST_LOG_PATH", "cost_log.jsonl"),
                   help="Path to cost_log.jsonl (default: ./cost_log.jsonl)")
    p.add_argument("--history",   action="store_true", help="Print DB history and exit")
    p.add_argument("--days",      type=int, default=30, help="Days of history (default 30)")
    p.add_argument("--providers", action="store_true", help="List all known providers/models and exit")
    args = p.parse_args()

    if args.providers:
        list_providers()
        sys.exit(0)

    if args.history:
        conn = db_init()
        proj = args.project if args.project != Path.cwd().name else None
        db_print_history(conn, proj, args.days)
        sys.exit(0)

    run(args.limit, args.fallback, args.project, args.log)
