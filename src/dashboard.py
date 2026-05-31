"""
dashboard.py — On-demand CLI Dashboard for LLM Cost Monitor

Reads the same SQLite DB written by monitor.py.
Renders ASCII bar/line charts directly in the terminal via plotext.
Exports CSV on demand.

Usage:
  python src/dashboard.py                        # interactive menu
  python src/dashboard.py --chart bar            # cost by provider (bar)
  python src/dashboard.py --chart line           # daily cost trend (line)
  python src/dashboard.py --chart model          # cost by model (bar)
  python src/dashboard.py --chart caller         # cost by caller (bar)
  python src/dashboard.py --csv                  # export full history to CSV
  python src/dashboard.py --csv --out report.csv # custom output path
  python src/dashboard.py --days 7               # last 7 days (all commands)
  python src/dashboard.py --project myapp        # filter by project
  python src/dashboard.py --summary              # text summary table only
"""

from __future__ import annotations
import os, sys, csv, sqlite3, argparse
from datetime import date, datetime
from pathlib import Path
from collections import defaultdict

try:
    import plotext as plt
    HAS_PLOTEXT = True
except ImportError:
    HAS_PLOTEXT = False

USAGE_DB = Path(os.getenv("USAGE_DB_PATH", Path.home() / ".llm_cost_monitor" / "usage.db"))
VERSION  = "2.0.0"

CYAN  = "\033[1;36m"
GREEN = "\033[1;32m"
YELLOW= "\033[1;33m"
RED   = "\033[1;31m"
BOLD  = "\033[1m"
DIM   = "\033[2m"
RESET = "\033[0m"


# ── DB helpers ────────────────────────────────────────────────────────────────
def get_conn() -> sqlite3.Connection:
    if not USAGE_DB.exists():
        print(f"{RED}No usage DB found at {USAGE_DB}{RESET}")
        print("Run monitor.py first to collect data, or run demo_session.py to generate sample data.")
        sys.exit(1)
    return sqlite3.connect(str(USAGE_DB))


def fetch_all(conn: sqlite3.Connection, days: int, project: str = None) -> list[dict]:
    where  = "WHERE date >= date('now', ?)"
    params: list = [f"-{days} days"]
    if project:
        where += " AND project = ?"
        params.append(project)
    rows = conn.execute(f"""
        SELECT date, project, provider, caller, model,
               SUM(input_tokens), SUM(output_tokens), SUM(cost_usd)
        FROM daily_usage {where}
        GROUP BY date, project, provider, caller, model
        ORDER BY date ASC
    """, params).fetchall()
    return [
        dict(date=r[0], project=r[1], provider=r[2], caller=r[3],
             model=r[4], input_tokens=r[5], output_tokens=r[6], cost_usd=r[7])
        for r in rows
    ]


# ── ASCII fallback bar chart ───────────────────────────────────────────────────
def ascii_bar(labels: list[str], values: list[float], title: str, unit: str = "$") -> None:
    if not values or max(values) == 0:
        print("  No data to display.")
        return
    max_val  = max(values)
    bar_width = 40
    print(f"\n{BOLD}  {title}{RESET}")
    print("  " + "─" * (bar_width + 30))
    for label, val in sorted(zip(labels, values), key=lambda x: -x[1]):
        filled = int((val / max_val) * bar_width)
        bar    = "█" * filled + "░" * (bar_width - filled)
        colour = GREEN if val == max_val else CYAN
        print(f"  {label:<22} {colour}{bar}{RESET}  {unit}{val:.5f}")
    print()


# ── Chart: cost by provider ───────────────────────────────────────────────────
def chart_provider(rows: list[dict], chart_type: str) -> None:
    agg: dict[str, float] = defaultdict(float)
    for r in rows:
        agg[r["provider"] or "unknown"] += r["cost_usd"]

    if not agg:
        print("  No data."); return

    labels = list(agg.keys())
    values = [agg[l] for l in labels]

    if HAS_PLOTEXT:
        plt.clf()
        plt.theme("dark")
        plt.title("Cost by Provider (USD)")
        if chart_type == "line":
            plt.plot(labels, values, marker="braille")
        else:
            plt.bar(labels, values)
        plt.xlabel("Provider")
        plt.ylabel("Cost (USD)")
        plt.show()
    else:
        ascii_bar(labels, values, "Cost by Provider (USD)")


# ── Chart: daily trend (line) ─────────────────────────────────────────────────
def chart_daily_trend(rows: list[dict]) -> None:
    # pivot: date → provider → cost
    dates_set: set[str] = set()
    providers_set: set[str] = set()
    pivot: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    for r in rows:
        d = r["date"]; p = r["provider"] or "unknown"
        pivot[d][p] += r["cost_usd"]
        dates_set.add(d); providers_set.add(p)

    dates     = sorted(dates_set)
    providers = sorted(providers_set)

    if not dates:
        print("  No data."); return

    if HAS_PLOTEXT:
        plt.clf()
        plt.theme("dark")
        plt.title("Daily Cost Trend by Provider (USD)")
        for prov in providers:
            vals = [pivot[d].get(prov, 0.0) for d in dates]
            plt.plot(dates, vals, label=prov, marker="braille")
        plt.xlabel("Date")
        plt.ylabel("Cost (USD)")
        plt.show()
    else:
        # ASCII fallback: daily totals only
        total_per_day = {d: sum(pivot[d].values()) for d in dates}
        ascii_bar(dates, list(total_per_day.values()), "Daily Cost Trend (USD)")


# ── Chart: cost by model ──────────────────────────────────────────────────────
def chart_model(rows: list[dict], chart_type: str) -> None:
    agg: dict[str, float] = defaultdict(float)
    for r in rows:
        agg[r["model"] or "unknown"] += r["cost_usd"]
    if not agg:
        print("  No data."); return

    labels = list(agg.keys())
    values = [agg[l] for l in labels]

    if HAS_PLOTEXT:
        plt.clf()
        plt.theme("dark")
        plt.title("Cost by Model (USD)")
        if chart_type == "line":
            plt.plot(labels, values, marker="braille")
        else:
            plt.bar(labels, values)
        plt.xlabel("Model")
        plt.ylabel("Cost (USD)")
        plt.show()
    else:
        ascii_bar(labels, values, "Cost by Model (USD)")


# ── Chart: cost by caller ─────────────────────────────────────────────────────
def chart_caller(rows: list[dict], chart_type: str) -> None:
    agg: dict[str, float] = defaultdict(float)
    for r in rows:
        agg[r["caller"] or "unknown"] += r["cost_usd"]
    if not agg:
        print("  No data."); return

    labels = list(agg.keys())
    values = [agg[l] for l in labels]

    if HAS_PLOTEXT:
        plt.clf()
        plt.theme("dark")
        plt.title("Cost by Caller / Pipeline Step (USD)")
        if chart_type == "line":
            plt.plot(labels, values, marker="braille")
        else:
            plt.bar(labels, values)
        plt.xlabel("Caller")
        plt.ylabel("Cost (USD)")
        plt.show()
    else:
        ascii_bar(labels, values, "Cost by Caller / Pipeline Step (USD)")


# ── Summary table ─────────────────────────────────────────────────────────────
def print_summary(rows: list[dict], days: int, project: str = None) -> None:
    if not rows:
        print("  No data found."); return

    total_cost = sum(r["cost_usd"] for r in rows)
    total_in   = sum(r["input_tokens"] for r in rows)
    total_out  = sum(r["output_tokens"] for r in rows)

    by_provider: dict[str, float] = defaultdict(float)
    by_model:    dict[str, float] = defaultdict(float)
    by_caller:   dict[str, float] = defaultdict(float)
    by_date:     dict[str, float] = defaultdict(float)

    for r in rows:
        by_provider[r["provider"] or "unknown"] += r["cost_usd"]
        by_model[r["model"] or "unknown"]       += r["cost_usd"]
        by_caller[r["caller"] or "unknown"]     += r["cost_usd"]
        by_date[r["date"]]                      += r["cost_usd"]

    scope = f"project={project}" if project else "all projects"
    print(f"\n{CYAN}{'─'*60}")
    print(f"  LLM Cost Summary  ·  last {days} days  ·  {scope}")
    print(f"{'─'*60}{RESET}")
    print(f"  {BOLD}Total cost   {RESET}: ${total_cost:.5f}")
    print(f"  {BOLD}Total input  {RESET}: {total_in:,} tokens")
    print(f"  {BOLD}Total output {RESET}: {total_out:,} tokens")
    print(f"  {BOLD}Days active  {RESET}: {len(by_date)}")

    def _table(title, d):
        print(f"\n  {BOLD}{title}{RESET}")
        print(f"  {'Name':<30} {'Cost':>10}  {'Share':>7}")
        print("  " + "─" * 52)
        for k, v in sorted(d.items(), key=lambda x: -x[1]):
            share = v / total_cost * 100 if total_cost else 0
            bar   = "█" * int(share / 5)
            print(f"  {k:<30} ${v:>9.5f}  {share:>6.1f}%  {DIM}{bar}{RESET}")

    _table("By Provider", by_provider)
    _table("By Model",    by_model)
    _table("By Caller",   by_caller)

    print(f"\n  {BOLD}Daily breakdown{RESET}")
    print(f"  {'Date':<14} {'Cost':>10}  Trend")
    print("  " + "─" * 40)
    max_day = max(by_date.values()) if by_date else 1
    for d, v in sorted(by_date.items()):
        bar = "█" * max(1, int(v / max_day * 20))
        print(f"  {d:<14} ${v:>9.5f}  {CYAN}{bar}{RESET}")
    print()


# ── CSV export ────────────────────────────────────────────────────────────────
def export_csv(rows: list[dict], out_path: str, days: int, project: str = None) -> None:
    if not rows:
        print("  No data to export."); return

    path = Path(out_path)
    fieldnames = ["date", "project", "provider", "caller", "model",
                  "input_tokens", "output_tokens", "cost_usd"]

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    size = path.stat().st_size
    print(f"\n{GREEN}  ✓ CSV exported → {path.resolve()}{RESET}")
    print(f"    {len(rows)} rows  ·  {size:,} bytes  ·  last {days} days")


# ── Interactive menu ──────────────────────────────────────────────────────────
def interactive_menu(conn: sqlite3.Connection, days: int, project: str) -> None:
    while True:
        rows = fetch_all(conn, days, project or None)
        total = sum(r["cost_usd"] for r in rows)

        print(f"\n{CYAN}╔══════════════════════════════════════════════════╗")
        print(f"║  LLM Cost Dashboard v{VERSION}                      ║")
        print(f"║  Last {days} days  ·  Total: ${total:<8.5f}              ║")
        print(f"╚══════════════════════════════════════════════════╝{RESET}")
        print(f"  {BOLD}1{RESET}  Bar chart — cost by provider")
        print(f"  {BOLD}2{RESET}  Line chart — daily cost trend")
        print(f"  {BOLD}3{RESET}  Bar chart — cost by model")
        print(f"  {BOLD}4{RESET}  Bar chart — cost by caller / pipeline step")
        print(f"  {BOLD}5{RESET}  Summary table")
        print(f"  {BOLD}6{RESET}  Export CSV")
        print(f"  {BOLD}7{RESET}  Change date range (current: {days} days)")
        print(f"  {BOLD}q{RESET}  Quit")
        print()

        choice = input("  Select: ").strip().lower()

        if choice == "1":
            chart_provider(rows, "bar")
        elif choice == "2":
            chart_daily_trend(rows)
        elif choice == "3":
            chart_model(rows, "bar")
        elif choice == "4":
            chart_caller(rows, "bar")
        elif choice == "5":
            print_summary(rows, days, project)
        elif choice == "6":
            default = f"llm_cost_report_{date.today().isoformat()}.csv"
            out = input(f"  Output file [{default}]: ").strip() or default
            export_csv(rows, out, days, project)
        elif choice == "7":
            try:
                days = int(input("  Days to show: ").strip())
            except ValueError:
                print("  Invalid — keeping current value.")
        elif choice in ("q", "quit", "exit"):
            print(f"\n  {DIM}Bye.{RESET}\n")
            break
        else:
            print(f"  {YELLOW}Unknown option — try 1-7 or q{RESET}")


# ── CLI entry ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    p = argparse.ArgumentParser(description="LLM Cost Dashboard — on-demand charts & CSV")
    p.add_argument("--chart",   choices=["bar", "line", "model", "caller"],
                   help="Render a chart and exit")
    p.add_argument("--summary", action="store_true", help="Print summary table and exit")
    p.add_argument("--csv",     action="store_true", help="Export CSV and exit")
    p.add_argument("--out",     default=f"llm_cost_report_{date.today().isoformat()}.csv",
                   help="CSV output path (used with --csv)")
    p.add_argument("--days",    type=int, default=30, help="Days of history (default 30)")
    p.add_argument("--project", default=None, help="Filter by project name")
    args = p.parse_args()

    conn    = get_conn()
    rows    = fetch_all(conn, args.days, args.project)

    if args.chart == "bar":
        print_summary(rows, args.days, args.project)
        chart_provider(rows, "bar")
    elif args.chart == "line":
        chart_daily_trend(rows)
    elif args.chart == "model":
        chart_model(rows, "bar")
    elif args.chart == "caller":
        chart_caller(rows, "bar")
    elif args.summary:
        print_summary(rows, args.days, args.project)
    elif args.csv:
        export_csv(rows, args.out, args.days, args.project)
    else:
        interactive_menu(conn, args.days, args.project)
