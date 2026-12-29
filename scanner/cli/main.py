"""AgentScope CLI (`agentscope <command>`)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from scanner import __version__

from scanner.adapters.base import DiscoveryContext, ScanOptions
from scanner.adapters.registry import backfill_history, build_adapters, build_compatibility_matrix, discover_all, scan_all
from scanner.analysis.billing_blocks import compute_billing_blocks
from scanner.analysis.diagnostics import audit_pricing_coverage, run_integrity_audit
from scanner.analysis.economics import get_economics_intelligence
from scanner.analysis.queries import (
    get_agents_comparison,
    get_overview,
    get_session_timeline,
    list_projects,
    list_sessions,
)
from scanner.analysis.reconciliation import reconcile_agents
from scanner.analysis.research import export_dataset
from scanner.analysis.simulator import simulate_workload_routing
from scanner.security.guards import get_data_dir
from scanner.storage.sqlite_store import SQLiteStore


def _print_table(headers: list[str], rows: list[list[Any]]) -> None:
    if not rows:
        print("(no records)")
        return
    str_rows = [[str(c) for c in r] for r in rows]
    widths = [max(len(headers[i]), *(len(r[i]) for r in str_rows)) for i in range(len(headers))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    print("  ".join("-" * w for w in widths))
    for r in str_rows:
        print(fmt.format(*r))


def _fmt_num(val: Optional[int]) -> str:
    return "Unavailable" if val is None else f"{val:,}"


def _fmt_usd(val: Optional[float]) -> str:
    return "Unavailable" if val is None else f"${val:,.2f}"


def main(argv: Optional[list[str]] = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS, help="Override local SQLite data directory")
    common.add_argument("--json", action="store_true", dest="as_json", default=argparse.SUPPRESS, help="Emit machine-readable JSON output")

    parser = argparse.ArgumentParser(
        prog="agentscope",
        description="AgentScope local AI coding agent observatory CLI",
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"agentscope {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("discover", parents=[common], help="Discover installed local coding agents and capabilities")

    p_scan = sub.add_parser("scan", parents=[common], help="Incrementally scan supported local coding agent logs")
    p_scan.add_argument("--agent", action="append", help="Limit scan to specific agent ID(s)")
    p_scan.add_argument("--include-content", action="store_true", help="Local opt-in prompt preview inspection")
    p_scan.add_argument("--full", action="store_true", help="Clear checkpoints and perform a safe full re-index (preserves user settings, aliases, subscriptions)")

    sub.add_parser("status", parents=[common], help="Show local database, schema version, and ingestion totals")

    p_usage = sub.add_parser("usage", parents=[common], help="Summarize observed usage")
    p_usage.add_argument("--today", action="store_true", help="Filter to today")
    p_usage.add_argument("--last", default=None, help="Filter window, e.g. 7d or 30d")
    p_usage.add_argument("--include-simulated", action="store_true")

    sub.add_parser("agents", parents=[common], help="Compare observed agent metrics")

    p_sess = sub.add_parser("sessions", parents=[common], help="List imported sessions")
    p_sess.add_argument("--limit", type=int, default=25)
    p_sess.add_argument("--agent", default=None)

    sub.add_parser("projects", parents=[common], help="List grouped projects")

    p_inspect = sub.add_parser("inspect", parents=[common], help="Inspect timeline events for a session")
    p_inspect.add_argument("session_id")

    p_exp = sub.add_parser("export", parents=[common], help="Export anonymized dataset (json, csv, parquet)")
    p_exp.add_argument("--format", default="json", choices=["json", "csv", "parquet"])
    p_exp.add_argument("--out", type=Path, default=None)

    p_sim = sub.add_parser("simulate", parents=[common], help="Simulate model substitution routing savings over observed usage")
    p_sim.add_argument("--simple-model", default="gemini-2.5-flash")
    p_sim.add_argument("--frontier-model", default="claude-opus-4-6")
    p_sim.add_argument("--simple-share", type=float, default=0.45)

    sub.add_parser("doctor", parents=[common], help="Diagnose adapters, permissions, and SQLite database health")

    sub.add_parser("reconcile", parents=[common], help="Compare discovered historical source sessions against imported DB sessions")

    sub.add_parser("models-audit", parents=[common], help="Audit observed models against the pricing registry")

    p_bf = sub.add_parser("backfill", parents=[common], help="Safely backfill historical sessions without deleting existing data")
    p_bf.add_argument("--agent", action="append", help="Limit backfill to specific agent ID(s)")
    p_bf.add_argument("--from", dest="date_from", default=None, help="Filter earliest date (YYYY-MM-DD)")
    p_bf.add_argument("--to", dest="date_to", default=None, help="Filter latest date (YYYY-MM-DD)")
    p_bf.add_argument("--project", default=None, help="Limit backfill to a specific project ID")
    p_bf.add_argument("--no-reprice", action="store_true", help="Skip repricing after backfill")

    p_rep = sub.add_parser("reprice", parents=[common], help="Recalculate historical API-equivalent costs and rebuild rollups")
    p_rep.add_argument("--agent", default=None, help="Limit repricing to a specific agent ID")
    p_rep.add_argument("--unpriced-only", action="store_true", help="Only reprice currently unpriced events")

    sub.add_parser("integrity", parents=[common], help="Run database integrity, rollup drift, and pricing coverage audit")

    sub.add_parser("pricing-verify", parents=[common], help="Verify pricing registry entries and calculate sample checks")

    p_blk = sub.add_parser("blocks", parents=[common], help="Show rolling N-hour billing/quota blocks and burn rate (ccusage-style)")
    p_blk.add_argument("--hours", type=int, default=5)
    p_blk.add_argument("--agent", default=None)
    p_blk.add_argument("--limit", type=int, default=15)

    sub.add_parser("economics", parents=[common], help="Show repository/project economics, subscription allocation, and 30-day forecast")

    p_serve = sub.add_parser("serve", parents=[common], help="Run the local FastAPI service bound to 127.0.0.1")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=4318)
    p_serve.add_argument("--no-watcher", action="store_true")

    p_launch = sub.add_parser("launch", parents=[common], help="Launch both the local engine and web observatory in one command")
    p_launch.add_argument("--dev", action="store_true", help="Run Next.js in dev mode instead of production bundle")
    p_launch.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    p_launch.add_argument("--no-watcher", action="store_true", help="Disable background live log polling")

    sub.add_parser("reset", parents=[common], help="Delete all imported local AgentScope data")

    args = parser.parse_args(argv)
    if not hasattr(args, "as_json"):
        args.as_json = False
    if not hasattr(args, "data_dir"):
        args.data_dir = None
    data_dir = get_data_dir(args.data_dir)
    store = SQLiteStore(data_dir / "agentscope.db")

    if args.command == "discover":
        found = discover_all(store=store, ctx=DiscoveryContext())
        if args.as_json:
            print(json.dumps({"discovered": found, "matrix": build_compatibility_matrix()}, indent=2))
            return 0
        rows = [[f["agentId"], f["name"], f["rootPath"], f["capabilities"]["sessionHistory"], f["capabilities"]["inputTokens"]] for f in found]
        _print_table(["Agent ID", "Name", "Root Path", "Sessions", "Input Tokens"], rows)
        return 0

    if args.command == "scan":
        if args.full:
            with store.connect() as con:
                con.execute("DELETE FROM checkpoints")
        prog = scan_all(
            store,
            ctx=DiscoveryContext(),
            options=ScanOptions(opt_in_content=bool(args.include_content)),
            agent_ids=set(args.agent) if args.agent else None,
        )
        if args.as_json:
            print(prog.model_dump_json(by_alias=True, indent=2))
            return 0
        mode_lbl = "full re-index" if args.full else "incremental"
        print(
            f"Scan {prog.status} ({mode_lbl}): {prog.agents_discovered} agents discovered, "
            f"{prog.files_examined} files read, {prog.sessions_imported} sessions touched, "
            f"{prog.events_processed} events parsed ({prog.unsupported_records} unsupported) in {prog.elapsed_ms}ms"
        )
        return 0

    if args.command == "status":
        with store.connect() as con:
            ev = con.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]
            se = con.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
            inst = con.execute("SELECT COUNT(*) AS c FROM installations").fetchone()["c"]
        out = {
            "dataDir": str(data_dir),
            "dbPath": str(store.db_path),
            "schemaVersion": store.get_schema_version(),
            "installations": int(inst),
            "sessions": int(se),
            "events": int(ev),
        }
        if args.as_json:
            print(json.dumps(out, indent=2))
        else:
            for k, v in out.items():
                print(f"{k}: {v}")
        return 0

    if args.command == "usage":
        date_from = None
        date_to = None
        today = dt.date.today()
        if args.today:
            date_from = today.isoformat()
            date_to = today.isoformat()
        elif args.last and args.last.endswith("d"):
            days = max(1, int(args.last[:-1]))
            date_from = (today - dt.timedelta(days=days - 1)).isoformat()
            date_to = today.isoformat()
        ov = get_overview(store, date_from=date_from, date_to=date_to, include_simulated=args.include_simulated)
        if args.as_json:
            print(json.dumps(ov, indent=2))
            return 0
        t = ov["totals"]
        _print_table(
            ["Metric", "Value"],
            [
                ["Sessions", _fmt_num(t["sessions"])],
                ["Model requests", _fmt_num(t["modelRequests"])],
                ["Tool calls", _fmt_num(t["toolCalls"])],
                ["Input tokens", _fmt_num(t["inputTokens"])],
                ["Output tokens", _fmt_num(t["outputTokens"])],
                ["Cache read tokens", _fmt_num(t["cacheReadTokens"])],
                ["API-equivalent cost", _fmt_usd(t["estimatedUsd"])],
                ["Actual billed cost", _fmt_usd(t["actualUsd"])],
            ],
        )
        return 0

    if args.command == "agents":
        res = get_agents_comparison(store)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        rows = [
            [a["agentId"], a["sessions"], _fmt_num(a["totalTokens"]), _fmt_usd(a["estimatedUsd"]), a["errors"]]
            for a in res["agents"]
        ]
        _print_table(["Agent", "Sessions", "Total Tokens", "Est. API USD", "Errors"], rows)
        return 0

    if args.command == "sessions":
        res = list_sessions(store, agent_id=args.agent, limit=args.limit)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        rows = [
            [
                s["sessionId"],
                s["agentId"],
                s["primaryModel"] or "—",
                s["modelRequests"],
                s["toolCalls"],
                _fmt_usd(s["estimatedUsd"]),
            ]
            for s in res["items"]
        ]
        _print_table(["Session ID", "Agent", "Model", "Reqs", "Tools", "Est. USD"], rows)
        return 0

    if args.command == "projects":
        projs = list_projects(store)
        if args.as_json:
            print(json.dumps({"projects": projs}, indent=2))
            return 0
        rows = [[p["projectId"], p["name"], p["sessions"], p["agentsUsed"], _fmt_usd(p["estimatedUsd"])] for p in projs]
        _print_table(["Project ID", "Name", "Sessions", "Agents", "Est. USD"], rows)
        return 0

    if args.command == "inspect":
        tl = get_session_timeline(store, args.session_id)
        if not tl:
            print(f"Error: session '{args.session_id}' not found", file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(tl, indent=2))
            return 0
        rows = [
            [e["timestamp"], e["eventType"], e["model"] or "—", _fmt_num(e["tokens"]["input"]), _fmt_num(e["tokens"]["output"]), e["status"] or "ok"]
            for e in tl["events"][:100]
        ]
        _print_table(["Timestamp", "Event", "Model", "In", "Out", "Status"], rows)
        return 0

    if args.command == "export":
        data, _ = export_dataset(store, args.format, out_path=args.out)
        if args.out:
            print(f"Exported {args.format} dataset to {args.out}")
        else:
            sys.stdout.buffer.write(data)
        return 0

    if args.command == "simulate":
        sim = simulate_workload_routing(
            store,
            simple_model=args.simple_model,
            frontier_model=args.frontier_model,
            simple_share=args.simple_share,
        )
        if args.as_json:
            print(json.dumps(sim, indent=2))
            return 0
        pr = sim["policyResult"]
        print(f"Baseline API-equivalent: {_fmt_usd(sim['observedVolume']['baselineEstimatedUsd'])}")
        print(f"Simulated policy total:  {_fmt_usd(pr['simulatedTotalUsd'])}")
        print(f"Estimated savings:       {_fmt_usd(pr['savingsUsd'])} ({pr['savingsShare'] * 100:.1f}%)")
        print(f"Note: {sim['disclaimer']}")
        return 0

    if args.command == "doctor":
        import importlib.util
        import platform
        import socket

        from scanner.system_info import detect_system_info

        checks = []
        ctx = DiscoveryContext()
        for ad in build_adapters():
            hc = ad.health_check(ctx)
            checks.append(hc.model_dump(by_alias=True))

        schema_v = store.get_schema_version()
        db_ok = schema_v >= 1
        integrity = "unknown"
        db_size_mb = 0.0
        if store.db_path.exists():
            db_size_mb = round(store.db_path.stat().st_size / (1024 * 1024), 2)
            with store.connect() as con:
                row = con.execute("PRAGMA quick_check").fetchone()
                integrity = str(row[0]) if row else "unknown"

        pkgs = {
            name: importlib.util.find_spec(name) is not None
            for name in ("fastapi", "uvicorn", "pydantic", "reportlab", "duckdb", "pypdf")
        }
        ports = {}
        for port in (4318, 3000, 3100):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.bind(("127.0.0.1", port))
                ports[str(port)] = "available"
            except OSError:
                ports[str(port)] = "in_use"
            finally:
                s.close()

        sys_info = detect_system_info()
        report = {
            "python": platform.python_version(),
            "node": shutil.which("node") is not None,
            "pnpm": shutil.which("pnpm") is not None,
            "corepack": shutil.which("corepack") is not None,
            "packages": pkgs,
            "ports": ports,
            "system": sys_info,
            "dbHealthy": db_ok and integrity == "ok",
            "dbIntegrity": integrity,
            "dbSizeMb": db_size_mb,
            "schemaVersion": schema_v,
            "dbPath": str(store.db_path),
            "adapters": checks,
        }
        if args.as_json:
            print(json.dumps(report, indent=2))
            return 0
        print(f"Python:        {report['python']} ({'OK' if report['node'] else 'MISSING node'})")
        print(f"Package mgr:   pnpm={'yes' if report['pnpm'] else 'no'}, corepack={'yes' if report['corepack'] else 'no'}")
        print("Dependencies:  " + ", ".join(f"{k}={'ok' if v else 'missing'}" for k, v in pkgs.items()))
        print(f"Hardware:      {sys_info.get('chip') or sys_info.get('arch')} · {sys_info.get('memoryGb')} GB RAM · {sys_info.get('os')}")
        print("Ports:         " + ", ".join(f"{k}={v}" for k, v in ports.items()))
        print(f"SQLite WAL:    {'OK' if report['dbHealthy'] else 'ERROR'} (schema v{schema_v}, integrity={integrity}, {db_size_mb} MB) at {store.db_path}")
        print("")
        _print_table(["Adapter", "Status", "Message"], [[c["agentId"], c["status"], c["message"]] for c in checks])
        return 0

    if args.command == "reconcile":
        res = reconcile_agents(store, ctx=DiscoveryContext())
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        rows = [
            [
                a["agentId"],
                a["sourceFilesDiscovered"],
                a["sourceSessionsDiscovered"],
                a["sessionsImported"],
                a["discrepancyCount"],
                a["requestsWithTokens"],
                a["requestsPriced"],
                (a["earliestAvailableSession"] or "—")[:10],
                (a["latestAvailableSession"] or "—")[:10],
            ]
            for a in res["agents"]
        ]
        _print_table(["Agent", "Files", "SrcSess", "DbSess", "Diff", "TokReqs", "Priced", "Earliest", "Latest"], rows)
        return 0

    if args.command == "models-audit":
        res = audit_pricing_coverage(store)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        s = res["summary"]
        print(
            f"Pricing v{res['pricingVersion']}: {s['pricedRequests']}/{s['totalTokenizedRequests']} requests priced "
            f"({s['requestCoveragePct']}%), {s['tokenWeightedIoCoveragePct']}% token-weighted I/O coverage"
        )
        rows = [
            [
                m["agentId"],
                m["rawModel"] or "—",
                m["provider"],
                m["requests"],
                _fmt_num(m["inputTokens"]),
                _fmt_num(m["outputTokens"]),
                _fmt_num(m["cacheReadTokens"]),
                m["matchedPricingId"] or "—",
                m["pricingStatus"],
            ]
            for m in res["models"]
        ]
        _print_table(["Agent", "Model", "Provider", "Reqs", "Input", "Output", "CacheRead", "MatchedID", "Status"], rows)
        return 0

    if args.command == "backfill":
        res = backfill_history(
            store,
            ctx=DiscoveryContext(),
            agent_ids=set(args.agent) if args.agent else None,
            date_from=args.date_from,
            date_to=args.date_to,
            project_id=args.project,
            reprice=not args.no_reprice,
        )
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        print(
            f"Backfill {res['status']}: discovered={res['discovered']}, inserted={res['inserted']}, "
            f"updated={res['updated']}, skipped={res['skipped']}, rejected={res['rejected']}, "
            f"sessions_touched={res['sessionsTouched']} in {res['elapsedMs']}ms"
        )
        return 0

    if args.command == "reprice":
        res = store.reprice_events(agent_id=args.agent, unpriced_only=bool(args.unpriced_only))
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        print(
            f"Repriced {res['repriced']} requests ({res['unpriced']} unpriced remaining, {res['sessionsUpdated']} sessions updated). "
            f"Priced requests: {res['beforePriced']} -> {res['afterPriced']}; "
            f"Est. USD: {_fmt_usd(res['beforeEstimatedUsd'])} -> {_fmt_usd(res['afterEstimatedUsd'])}"
        )
        return 0

    if args.command == "integrity":
        res = run_integrity_audit(store)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        print(f"Healthy: {res['healthy']} | Sessions: {res['totalSessions']} | Duplicates: {res['duplicateSourceRecords']} | Orphans: {res['orphanEvents']}")
        print(f"Totals: events=${res['eventsEstimatedUsd']:,.4f}, rollups=${res['rollupsEstimatedUsd']:,.4f}, sessions=${res['sessionsEstimatedUsd']:,.4f}")
        cov = res["pricingCoverage"]
        print(f"Coverage: {cov['pricedRequests']}/{cov['totalTokenizedRequests']} reqs ({cov['requestCoveragePct']}%), {cov['tokenWeightedIoCoveragePct']}% I/O tokens")
        for f in res["findings"]:
            print(f"  [{f['severity'].upper()}] {f['message']} -> {f['action']}")
        return 0

    if args.command == "pricing-verify":
        reg = store.load_effective_pricing()
        out = {
            "version": reg.version,
            "updatedAt": reg.updated_at,
            "modelsCount": len(reg.models),
            "customPricesCount": len(reg.custom_prices),
            "overridesCount": len(reg.model_overrides),
            "providers": sorted({m.get("provider") for m in reg.models if m.get("provider")}),
        }
        if args.as_json:
            print(json.dumps(out, indent=2))
        else:
            print(f"Pricing v{out['version']} ({out['updatedAt']}): {out['modelsCount']} models across {len(out['providers'])} providers")
            print(f"Custom prices: {out['customPricesCount']}, Model overrides: {out['overridesCount']}")
        return 0

    if args.command == "blocks":
        res = compute_billing_blocks(store, block_hours=args.hours, agent_id=args.agent, limit=args.limit)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        print(f"Rolling {res['blockHours']}h billing blocks: {res['totalBlocks']} total")
        if res["activeBlock"]:
            ab = res["activeBlock"]
            print(f"  ACTIVE block: {ab['startTime'][:16]}Z · {ab['remainingMinutes']}m left · ${ab['estimatedUsd']:.4f} (proj ${ab['projectedUsd']:.4f} @ ${ab['burnRateUsdPerHr']:.4f}/hr)")
        rows = [
            [b["startTime"][:16], b["requests"], _fmt_num(b["totalTokens"]), _fmt_usd(b["estimatedUsd"]), f"${b['burnRateUsdPerHr']:.2f}/hr", ",".join(b["models"][:2])]
            for b in res["blocks"]
        ]
        _print_table(["Block Start (UTC)", "Reqs", "Tokens", "API-Equiv", "Burn Rate", "Models"], rows)
        return 0

    if args.command == "economics":
        res = get_economics_intelligence(store)
        if args.as_json:
            print(json.dumps(res, indent=2))
            return 0
        s = res["summary"]
        print(f"API-Equiv Total: {_fmt_usd(s['totalApiEquivUsd'])} | Avg Daily: {_fmt_usd(s['avgDailyApiUsd'])} | 30d Forecast: {_fmt_usd(s['forecast30dApiUsd'])} | Subs: {_fmt_usd(s['monthlySubscriptionUsd'])}/mo")
        rows = [
            [p["name"], p["sessions"], _fmt_num(p["totalTokens"]), _fmt_usd(p["estimatedApiUsd"]), _fmt_usd(p["allocatedSubscriptionUsd"]), f"{p['usageShare'] * 100:.1f}%"]
            for p in res["projects"]
        ]
        _print_table(["Project", "Sessions", "Tokens", "API-Equiv", "Alloc Sub", "Share"], rows)
        return 0

    if args.command == "reset":
        store.clear_all_data(keep_settings=True)
        print("Cleared all imported AgentScope telemetry.")
        return 0

    if args.command == "serve":
        import uvicorn
        from scanner.api.server import create_app

        host = args.host
        if host not in ("127.0.0.1", "localhost", "::1"):
            print("Warning: binding AgentScope outside loopback is discouraged.", file=sys.stderr)
        app = create_app(data_dir=data_dir, enable_watcher=not args.no_watcher)
        uvicorn.run(app, host=host, port=args.port, log_level="info")
        return 0

    if args.command == "launch":
        repo_root = Path(__file__).resolve().parent.parent.parent
        dev_script = repo_root / "scripts" / "dev.mjs"
        node_bin = shutil.which("node")
        if not dev_script.exists() or not node_bin:
            print("Error: Node.js and scripts/dev.mjs are required to launch the web UI. Use `agentscope serve` for headless API.", file=sys.stderr)
            return 1
        cmd = [node_bin, str(dev_script)]
        if not args.dev:
            cmd.append("--prod")
        if not args.no_open:
            cmd.append("--open")
        if args.no_watcher:
            cmd.append("--no-watcher")
        try:
            proc = subprocess.run(cmd, cwd=str(repo_root))
            return int(proc.returncode)
        except KeyboardInterrupt:
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
