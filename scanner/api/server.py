"""FastAPI local service bound to loopback with origin/host validation."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import queue
import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from scanner.adapters.base import DiscoveryContext, ScanOptions
from scanner.adapters.registry import backfill_history, build_compatibility_matrix, discover_all, scan_all
from scanner.analysis.billing_blocks import compute_billing_blocks
from scanner.analysis.demo import seed_interactive_demo
from scanner.analysis.diagnostics import audit_pricing_coverage, run_integrity_audit
from scanner.analysis.economics import get_economics_intelligence
from scanner.analysis.explorer import get_data_quality, list_cost_events
from scanner.analysis.insights import generate_insights
from scanner.analysis.reconciliation import reconcile_agents
from scanner.analysis.phase3 import (
    delete_notebook,
    delete_scenario,
    get_activity_calendar,
    get_cost_waterfall,
    get_data_sources,
    get_day_drilldown,
    get_wrapped_recap,
    list_live_events,
    list_notebooks,
    list_scenarios,
    save_notebook,
    save_scenario,
)
from scanner.analysis.queries import (
    get_agents_comparison,
    get_budget_status,
    get_context_profile,
    get_overview,
    get_project_detail,
    get_session_timeline,
    invalidate_query_cache,
    list_projects,
    list_sessions,
)
from scanner.analysis.reports import (
    ReportConfig,
    build_report_data,
    render_html,
    render_markdown,
    render_pdf_bytes,
    render_zip_bundle,
)
from scanner.analysis.research import export_dataset, get_research_summary
from scanner.analysis.simulator import compute_local_cloud_economics, get_cost_intelligence, simulate_workload_routing
from scanner.discovery.watcher import LiveMonitor
from scanner.pricing import PricingRegistry
from scanner.schemas import ScanProgress
from scanner.security.guards import get_data_dir, is_local_host, is_local_origin, validate_custom_directory
from scanner.system_info import detect_system_info
from scanner.storage.sqlite_store import SQLiteStore


class ScanRequest(BaseModel):
    agentIds: Optional[list[str]] = None
    consentGranted: Optional[bool] = None
    optInContent: Optional[bool] = None


class CustomDirRequest(BaseModel):
    path: str


class AgentToggleRequest(BaseModel):
    enabled: bool


class ProjectPatchRequest(BaseModel):
    alias: Optional[str] = None
    excluded: Optional[bool] = None


class SubscriptionRequest(BaseModel):
    id: str
    provider: str
    planName: str
    monthlyUsd: float
    billingCycle: str = "monthly"
    currency: str = "USD"
    taxRatePct: float = 0.0
    fxRateToUsd: Optional[float] = None
    startedAt: Optional[str] = None
    endedAt: Optional[str] = None
    allocationMethod: str = "none"
    notes: Optional[str] = None


class CustomPriceRequest(BaseModel):
    modelId: str
    provider: str
    inputPer1M: float
    outputPer1M: float
    cacheReadPer1M: float = 0.0
    cacheWritePer1M: float = 0.0
    currency: str = "USD"
    source: str = "User custom price"


class PricingImportRequest(BaseModel):
    models: list[CustomPriceRequest]


class BackfillRequest(BaseModel):
    agentIds: Optional[list[str]] = None
    dateFrom: Optional[str] = None
    dateTo: Optional[str] = None
    projectId: Optional[str] = None
    reprice: bool = True


class ModelOverrideRequest(BaseModel):
    rawModel: str
    targetModelId: str
    provider: Optional[str] = None
    reason: Optional[str] = None
    reprice: bool = True


class SimulationRequest(BaseModel):
    simpleModel: str = "gemini-2.5-flash"
    frontierModel: str = "claude-opus-4-6"
    specializedModel: str = "deepseek-v3.2"
    localModel: str = "local-open-weight"
    simpleShare: float = 0.60
    specializedShare: float = 0.25
    localShare: float = 0.0
    migratedShare: float = 1.0
    outputVariation: float = 0.0
    fallbackRate: float = 0.08
    retryRate: float = 0.05
    usageGrowth: float = 0.0
    cacheHitOverride: Optional[float] = None
    dateFrom: Optional[str] = None
    dateTo: Optional[str] = None
    agentId: Optional[str] = None
    projectId: Optional[str] = None
    includeSimulated: bool = False


class EvaluationRequest(BaseModel):
    modelId: str
    taskSuccessRate: float
    avgRetries: float = 0.0
    sampleSize: int = 10
    notes: Optional[str] = None


class LocalEconomicsRequest(BaseModel):
    serverName: str = "Ollama"
    hardwareMode: str = "existing_hardware"
    hardwarePurchaseUsd: float = 3999.0
    depreciationMonths: int = 36
    electricityUsdPerKwh: float = 0.16
    systemWatts: float = 140.0
    gpuRentalUsdPerHr: float = 0.0
    measuredInputTps: Optional[float] = None
    measuredOutputTps: Optional[float] = None
    utilizationHoursPerDay: float = 6.0
    maintenanceMonthlyUsd: float = 0.0
    hostingMonthlyUsd: float = 0.0
    monthlyInputTokens: int = 10_000_000
    monthlyOutputTokens: int = 1_500_000
    cloudReferenceUsdPerMonth: float = 150.0


class LocalBenchmarkRequest(BaseModel):
    id: str
    serverName: str
    modelId: str
    hardwareName: str
    inputTps: float
    outputTps: float
    watts: Optional[float] = None
    notes: Optional[str] = None


class ReportRequest(BaseModel):
    template: str = "personal_usage"
    period: str = "30d"
    dateFrom: Optional[str] = None
    dateTo: Optional[str] = None
    agentId: Optional[str] = None
    model: Optional[str] = None
    projectId: Optional[str] = None
    customTitle: Optional[str] = None
    hideSensitiveProjects: bool = True
    compact: bool = False
    paperSize: str = "letter"
    excludeSections: list[str] = []
    includeSimulated: bool = False
    zipFiles: list[str] = ["report.md", "report.pdf", "report.html", "usage.csv", "sessions.csv", "models.csv", "pricing.json", "methodology.md"]


class BrandSettingsRequest(BaseModel):
    appName: str = "AgentScope"
    accentLabel: Optional[str] = None
    optInContentInspection: bool = False


class BudgetSettingsRequest(BaseModel):
    monthlyApiEquivLimitUsd: Optional[float] = None
    monthlyActualSpendLimitUsd: Optional[float] = None
    alertsEnabled: bool = True


def create_app(data_dir: Optional[Path] = None, home_dir: Optional[Path] = None, enable_watcher: bool = True) -> FastAPI:
    resolved_data = get_data_dir(data_dir)
    store = SQLiteStore(resolved_data / "agentscope.db")
    base_home = home_dir or Path.home()

    def build_ctx() -> DiscoveryContext:
        raw_dirs = store.get_setting("customDirectories", [])
        custom_paths = []
        for p in raw_dirs:
            try:
                custom_paths.append(Path(p))
            except Exception:
                pass
        return DiscoveryContext(home=base_home, custom_dirs=custom_paths)

    def load_pricing() -> PricingRegistry:
        with store.connect() as con:
            rows = con.execute("SELECT * FROM custom_prices").fetchall()
        custom = {
            r["model_id"].lower(): {
                "id": r["model_id"],
                "provider": r["provider"],
                "displayName": r["model_id"],
                "tier": "custom",
                "inputPer1M": r["input_per_1m"],
                "outputPer1M": r["output_per_1m"],
                "cacheReadPer1M": r["cache_read_per_1m"],
                "cacheWritePer1M": r["cache_write_per_1m"],
                "reasoningIncludedInOutput": True,
                "source": r["source"],
                "effectiveDate": r["effective_date"],
                "currency": r["currency"],
            }
            for r in rows
        }
        return PricingRegistry.load(custom_prices=custom)

    app = FastAPI(title="AgentScope Local Service", version="0.4.0")
    app.state.store = store
    app.state.data_dir = resolved_data
    app.state.monitor = LiveMonitor(store, build_ctx, poll_interval_sec=8.0) if enable_watcher else None

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def loopback_security_guard(request: Request, call_next):
        host = request.headers.get("host")
        if not is_local_host(host):
            return Response(content="Forbidden Host", status_code=403)
        origin = request.headers.get("origin")
        if origin and not is_local_origin(origin):
            return Response(content="Forbidden Origin", status_code=403)
        expected_token = os.environ.get("AGENTSCOPE_API_TOKEN")
        if expected_token and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-agentscope-token") != expected_token:
                return Response(content="Unauthorized local mutation", status_code=401)
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        with store.connect() as con:
            ev_count = con.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]
            sess_count = con.execute("SELECT COUNT(*) AS c FROM sessions").fetchone()["c"]
            last_scan = con.execute(
                "SELECT run_id, status, mode, events_processed, events_inserted, duplicates_skipped, "
                "sessions_imported, elapsed_ms, finished_at FROM scan_runs ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
        monitor = app.state.monitor
        return {
            "status": "ok",
            "version": "0.4.0",
            "schemaVersion": store.get_schema_version(),
            "dataDir": str(resolved_data),
            "eventsCount": int(ev_count),
            "sessionsCount": int(sess_count),
            "consentGranted": bool(store.get_setting("consentGranted", False)),
            "watcherPaused": monitor.paused if monitor else True,
            "branding": store.get_setting("branding", {"appName": "AgentScope"}),
            "lastScan": dict(last_scan) if last_scan else None,
        }

    @app.get("/api/compatibility")
    def compatibility() -> dict[str, Any]:
        return {"matrix": build_compatibility_matrix(load_pricing())}

    @app.get("/api/discover")
    def discover() -> dict[str, Any]:
        found = discover_all(store=store, ctx=build_ctx(), pricing=load_pricing())
        stored = store.list_installations()
        return {"discovered": found, "installations": stored}

    @app.post("/api/scan")
    def run_scan(req: Optional[ScanRequest] = None) -> dict[str, Any]:
        if req and req.consentGranted is not None:
            store.set_setting("consentGranted", bool(req.consentGranted))
        if req and req.optInContent is not None:
            store.set_setting("optInContentInspection", bool(req.optInContent))
        opt_in = bool(store.get_setting("optInContentInspection", False))
        agent_set = set(req.agentIds) if (req and req.agentIds) else None
        progress = scan_all(
            store,
            ctx=build_ctx(),
            options=ScanOptions(opt_in_content=opt_in),
            agent_ids=agent_set,
            pricing=load_pricing(),
        )
        return progress.model_dump(by_alias=True)

    @app.get("/api/scan/stream")
    async def stream_scan(mode: str = Query(default="incremental")):
        scan_mode = "full" if mode == "full" else "incremental"
        q: queue.Queue[Optional[str]] = queue.Queue()

        def worker():
            try:
                opt_in = bool(store.get_setting("optInContentInspection", False))

                def cb(prog: ScanProgress):
                    q.put(f"data: {prog.model_dump_json(by_alias=True)}\n\n")

                final_prog = scan_all(
                    store,
                    ctx=build_ctx(),
                    options=ScanOptions(opt_in_content=opt_in),
                    on_progress=cb,
                    pricing=load_pricing(),
                    mode=scan_mode,
                )
                q.put(f"data: {final_prog.model_dump_json(by_alias=True)}\n\n")
            except Exception as exc:
                err_prog = ScanProgress(runId="err", status="failed", error=str(exc))
                q.put(f"data: {err_prog.model_dump_json(by_alias=True)}\n\n")
            finally:
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()

        async def event_gen():
            while True:
                try:
                    msg = q.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.05)
                    continue
                if msg is None:
                    break
                yield msg

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.get("/api/overview")
    def overview(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        agentId: Optional[str] = Query(default=None),
        model: Optional[str] = Query(default=None),
        projectId: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_overview(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            agent_id=agentId,
            model=model,
            project_id=projectId,
            include_simulated=includeSimulated,
        )

    @app.get("/api/agents")
    def agents(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_agents_comparison(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            include_simulated=includeSimulated,
        )

    @app.patch("/api/agents/{agent_id}")
    def toggle_agent(agent_id: str, req: AgentToggleRequest) -> dict[str, Any]:
        store.set_agent_enabled(agent_id, req.enabled)
        return {"agentId": agent_id, "enabled": req.enabled}

    @app.get("/api/sessions")
    def sessions(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        agentId: Optional[str] = Query(default=None),
        model: Optional[str] = Query(default=None),
        projectId: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return list_sessions(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            agent_id=agentId,
            model=model,
            project_id=projectId,
            search=search,
            include_simulated=includeSimulated,
            limit=limit,
            offset=offset,
        )

    @app.get("/api/sessions/{session_id}")
    def session_detail(session_id: str) -> dict[str, Any]:
        res = get_session_timeline(store, session_id)
        if not res:
            raise HTTPException(status_code=404, detail="Session not found")
        return res

    @app.get("/api/projects")
    def projects(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return {"projects": list_projects(store, date_from=dateFrom, date_to=dateTo, include_simulated=includeSimulated)}

    @app.get("/api/projects/{project_id}")
    def project_detail(project_id: str, gitRepoPath: Optional[str] = Query(default=None)) -> dict[str, Any]:
        res = get_project_detail(store, project_id, git_repo_path=gitRepoPath)
        if not res:
            raise HTTPException(status_code=404, detail="Project not found")
        return res

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: str, req: ProjectPatchRequest) -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO projects(project_id, alias, excluded, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    alias = COALESCE(?, projects.alias),
                    excluded = COALESCE(?, projects.excluded),
                    updated_at = excluded.updated_at
                """,
                (
                    project_id,
                    req.alias,
                    int(req.excluded) if req.excluded is not None else 0,
                    now,
                    req.alias,
                    int(req.excluded) if req.excluded is not None else None,
                ),
            )
        return {"projectId": project_id, "alias": req.alias, "excluded": req.excluded}

    @app.get("/api/context")
    def context_profile(
        sessionId: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_context_profile(store, session_id=sessionId, include_simulated=includeSimulated)

    @app.get("/api/costs")
    def costs(
        includeSimulated: bool = Query(default=False),
        allocationMethod: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        return get_cost_intelligence(
            store,
            pricing=load_pricing(),
            include_simulated=includeSimulated,
            allocation_method=allocationMethod,
        )

    @app.get("/api/economics")
    def economics(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
        blockHours: int = Query(default=5, ge=1, le=24),
    ) -> dict[str, Any]:
        return get_economics_intelligence(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            include_simulated=includeSimulated,
            block_hours=blockHours,
        )

    @app.get("/api/economics/blocks")
    def economics_blocks(
        blockHours: int = Query(default=5, ge=1, le=24),
        agentId: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
        limit: int = Query(default=30, ge=1, le=200),
    ) -> dict[str, Any]:
        return compute_billing_blocks(
            store,
            block_hours=blockHours,
            agent_id=agentId,
            include_simulated=includeSimulated,
            limit=limit,
        )

    @app.get("/api/costs/explorer")
    def cost_explorer(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        agentId: Optional[str] = Query(default=None),
        model: Optional[str] = Query(default=None),
        provider: Optional[str] = Query(default=None),
        projectId: Optional[str] = Query(default=None),
        sessionId: Optional[str] = Query(default=None),
        tokenCategory: Optional[str] = Query(default=None),
        pricingConfidence: Optional[str] = Query(default=None),
        billingMode: Optional[str] = Query(default=None),
        sortBy: str = Query(default="estimated_usd"),
        sortDir: str = Query(default="desc"),
        includeSimulated: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        return list_cost_events(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            agent_id=agentId,
            model=model,
            provider=provider,
            project_id=projectId,
            session_id=sessionId,
            token_category=tokenCategory,
            pricing_confidence=pricingConfidence,
            billing_mode=billingMode,
            sort_by=sortBy,
            sort_dir=sortDir,
            include_simulated=includeSimulated,
            limit=limit,
            offset=offset,
        )

    @app.get("/api/data-quality")
    def data_quality() -> dict[str, Any]:
        dq = get_data_quality(store, pricing=load_pricing())
        dq["reconciliation"] = reconcile_agents(store, ctx=build_ctx(), pricing=load_pricing())
        dq["pricingAudit"] = audit_pricing_coverage(store, pricing=load_pricing())
        dq["integrity"] = run_integrity_audit(store, pricing=load_pricing())
        return dq

    @app.get("/api/diagnostics/reconciliation")
    def diagnostics_reconciliation() -> dict[str, Any]:
        return reconcile_agents(store, ctx=build_ctx(), pricing=load_pricing())

    @app.get("/api/diagnostics/pricing-audit")
    def diagnostics_pricing_audit() -> dict[str, Any]:
        return audit_pricing_coverage(store, pricing=load_pricing())

    @app.get("/api/diagnostics/integrity")
    def diagnostics_integrity() -> dict[str, Any]:
        return run_integrity_audit(store, pricing=load_pricing())

    @app.post("/api/backfill")
    def api_backfill(req: BackfillRequest) -> dict[str, Any]:
        res = backfill_history(
            store,
            ctx=build_ctx(),
            agent_ids=set(req.agentIds) if req.agentIds else None,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            project_id=req.projectId,
            reprice=req.reprice,
            pricing=load_pricing(),
        )
        invalidate_query_cache()
        return res

    @app.get("/api/pricing/overrides")
    def list_overrides() -> dict[str, Any]:
        return {"overrides": list(store.list_model_overrides().values())}

    @app.post("/api/pricing/overrides")
    def upsert_override(req: ModelOverrideRequest) -> dict[str, Any]:
        store.upsert_model_override(req.rawModel, req.targetModelId, provider=req.provider, reason=req.reason)
        reprice_res = store.reprice_events(load_pricing()) if req.reprice else None
        invalidate_query_cache()
        return {"ok": True, "reprice": reprice_res}

    @app.delete("/api/pricing/overrides/{raw_model}")
    def delete_override(raw_model: str) -> dict[str, Any]:
        store.delete_model_override(raw_model)
        invalidate_query_cache()
        return {"ok": True}

    @app.post("/api/costs/subscriptions")
    def upsert_subscription(req: SubscriptionRequest) -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        reg = load_pricing()
        fx = req.fxRateToUsd if req.fxRateToUsd is not None else float(reg.currency_rates.get(req.currency.upper(), 1.0))
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO subscriptions(
                    id, provider, plan_name, monthly_usd, billing_cycle, currency,
                    tax_rate_pct, fx_rate_to_usd, started_at, ended_at, allocation_method, notes, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    provider = excluded.provider,
                    plan_name = excluded.plan_name,
                    monthly_usd = excluded.monthly_usd,
                    billing_cycle = excluded.billing_cycle,
                    currency = excluded.currency,
                    tax_rate_pct = excluded.tax_rate_pct,
                    fx_rate_to_usd = excluded.fx_rate_to_usd,
                    started_at = excluded.started_at,
                    ended_at = excluded.ended_at,
                    allocation_method = excluded.allocation_method,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (
                    req.id,
                    req.provider,
                    req.planName,
                    req.monthlyUsd,
                    req.billingCycle,
                    req.currency.upper(),
                    req.taxRatePct,
                    fx,
                    req.startedAt,
                    req.endedAt,
                    req.allocationMethod,
                    req.notes,
                    now,
                ),
            )
        return {"ok": True}

    @app.delete("/api/costs/subscriptions/{sub_id}")
    def delete_subscription(sub_id: str) -> dict[str, Any]:
        with store.connect() as con:
            con.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
        return {"ok": True}

    @app.post("/api/costs/custom-prices")
    def upsert_custom_price(req: CustomPriceRequest) -> dict[str, Any]:
        today = dt.date.today().isoformat()
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO custom_prices(model_id, provider, input_per_1m, output_per_1m, cache_read_per_1m, cache_write_per_1m, currency, effective_date, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    provider = excluded.provider,
                    input_per_1m = excluded.input_per_1m,
                    output_per_1m = excluded.output_per_1m,
                    cache_read_per_1m = excluded.cache_read_per_1m,
                    cache_write_per_1m = excluded.cache_write_per_1m,
                    currency = excluded.currency,
                    effective_date = excluded.effective_date,
                    source = excluded.source
                """,
                (req.modelId, req.provider, req.inputPer1M, req.outputPer1M, req.cacheReadPer1M, req.cacheWritePer1M, req.currency, today, req.source),
            )
        return {"ok": True}

    @app.post("/api/pricing/import")
    def import_pricing(req: PricingImportRequest) -> dict[str, Any]:
        today = dt.date.today().isoformat()
        with store.connect() as con:
            for item in req.models:
                con.execute(
                    """
                    INSERT INTO custom_prices(model_id, provider, input_per_1m, output_per_1m, cache_read_per_1m, cache_write_per_1m, currency, effective_date, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(model_id) DO UPDATE SET
                        provider = excluded.provider,
                        input_per_1m = excluded.input_per_1m,
                        output_per_1m = excluded.output_per_1m,
                        cache_read_per_1m = excluded.cache_read_per_1m,
                        cache_write_per_1m = excluded.cache_write_per_1m,
                        currency = excluded.currency,
                        effective_date = excluded.effective_date,
                        source = excluded.source
                    """,
                    (item.modelId, item.provider, item.inputPer1M, item.outputPer1M, item.cacheReadPer1M, item.cacheWritePer1M, item.currency, today, item.source),
                )
        return {"imported": len(req.models)}

    @app.post("/api/pricing/reprice")
    def reprice_all() -> dict[str, Any]:
        res = store.reprice_events(load_pricing())
        invalidate_query_cache()
        return res

    @app.post("/api/simulate")
    def simulate(req: SimulationRequest) -> dict[str, Any]:
        return simulate_workload_routing(
            store,
            simple_model=req.simpleModel,
            frontier_model=req.frontierModel,
            specialized_model=req.specializedModel,
            local_model=req.localModel,
            simple_share=req.simpleShare,
            specialized_share=req.specializedShare,
            local_share=req.localShare,
            migrated_share=req.migratedShare,
            output_variation=req.outputVariation,
            fallback_rate=req.fallbackRate,
            retry_rate=req.retryRate,
            usage_growth=req.usageGrowth,
            cache_hit_override=req.cacheHitOverride,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            project_id=req.projectId,
            include_simulated=req.includeSimulated,
            pricing=load_pricing(),
        )

    @app.get("/api/evaluations")
    def list_evaluations() -> dict[str, Any]:
        with store.connect() as con:
            rows = [dict(r) for r in con.execute("SELECT * FROM model_evaluations ORDER BY model_id").fetchall()]
        return {"evaluations": rows}

    @app.post("/api/evaluations")
    def upsert_evaluation(req: EvaluationRequest) -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO model_evaluations(model_id, task_success_rate, avg_retries, sample_size, notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    task_success_rate = excluded.task_success_rate,
                    avg_retries = excluded.avg_retries,
                    sample_size = excluded.sample_size,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (req.modelId, req.taskSuccessRate, req.avgRetries, req.sampleSize, req.notes, now),
            )
        return {"ok": True}

    @app.post("/api/local/economics")
    def local_economics(req: LocalEconomicsRequest) -> dict[str, Any]:
        return compute_local_cloud_economics(
            server_name=req.serverName,
            hardware_mode=req.hardwareMode,
            hardware_purchase_usd=req.hardwarePurchaseUsd,
            depreciation_months=req.depreciationMonths,
            electricity_usd_per_kwh=req.electricityUsdPerKwh,
            system_watts=req.systemWatts,
            gpu_rental_usd_per_hr=req.gpuRentalUsdPerHr,
            measured_input_tps=req.measuredInputTps,
            measured_output_tps=req.measuredOutputTps,
            utilization_hours_per_day=req.utilizationHoursPerDay,
            maintenance_monthly_usd=req.maintenanceMonthlyUsd,
            hosting_monthly_usd=req.hostingMonthlyUsd,
            monthly_input_tokens=req.monthlyInputTokens,
            monthly_output_tokens=req.monthlyOutputTokens,
            cloud_reference_usd_per_month=req.cloudReferenceUsdPerMonth,
        )

    @app.get("/api/local/benchmarks")
    def list_benchmarks() -> dict[str, Any]:
        with store.connect() as con:
            rows = [dict(r) for r in con.execute("SELECT * FROM local_benchmarks ORDER BY measured_at DESC").fetchall()]
        return {"benchmarks": rows}

    @app.post("/api/local/benchmarks")
    def add_benchmark(req: LocalBenchmarkRequest) -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO local_benchmarks(id, server_name, model_id, hardware_name, input_tps, output_tps, watts, measured_at, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    server_name = excluded.server_name,
                    model_id = excluded.model_id,
                    hardware_name = excluded.hardware_name,
                    input_tps = excluded.input_tps,
                    output_tps = excluded.output_tps,
                    watts = excluded.watts,
                    measured_at = excluded.measured_at,
                    notes = excluded.notes
                """,
                (req.id, req.serverName, req.modelId, req.hardwareName, req.inputTps, req.outputTps, req.watts, now, req.notes),
            )
        return {"ok": True}

    @app.post("/api/reports/preview")
    def report_preview(req: ReportRequest) -> dict[str, Any]:
        cfg = ReportConfig(
            template=req.template,
            period=req.period,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            model=req.model,
            project_id=req.projectId,
            custom_title=req.customTitle,
            hide_sensitive_projects=req.hideSensitiveProjects,
            compact=req.compact,
            paper_size=req.paperSize,
            exclude_sections=req.excludeSections,
            include_simulated=req.includeSimulated,
        )
        data = build_report_data(store, cfg, pricing=load_pricing())
        return {"markdown": render_markdown(data), "summary": data["overview"]["totals"], "title": data["title"], "generatedAt": data["generatedAt"]}

    @app.post("/api/reports/pdf")
    def report_pdf(req: ReportRequest) -> Response:
        cfg = ReportConfig(
            template=req.template,
            period=req.period,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            model=req.model,
            project_id=req.projectId,
            custom_title=req.customTitle,
            hide_sensitive_projects=req.hideSensitiveProjects,
            compact=req.compact,
            paper_size=req.paperSize,
            exclude_sections=req.excludeSections,
            include_simulated=req.includeSimulated,
        )
        data = build_report_data(store, cfg, pricing=load_pricing())
        pdf_bytes = render_pdf_bytes(data, paper_size=req.paperSize)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="agentscope-{req.template}.pdf"'},
        )

    @app.post("/api/reports/markdown")
    def report_markdown(req: ReportRequest) -> Response:
        cfg = ReportConfig(
            template=req.template,
            period=req.period,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            model=req.model,
            project_id=req.projectId,
            custom_title=req.customTitle,
            hide_sensitive_projects=req.hideSensitiveProjects,
            compact=req.compact,
            paper_size=req.paperSize,
            exclude_sections=req.excludeSections,
            include_simulated=req.includeSimulated,
        )
        data = build_report_data(store, cfg, pricing=load_pricing())
        return Response(
            content=render_markdown(data).encode("utf-8"),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="agentscope-{req.template}.md"'},
        )

    @app.post("/api/reports/html")
    def report_html(req: ReportRequest) -> Response:
        cfg = ReportConfig(
            template=req.template,
            period=req.period,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            model=req.model,
            project_id=req.projectId,
            custom_title=req.customTitle,
            hide_sensitive_projects=req.hideSensitiveProjects,
            compact=req.compact,
            paper_size=req.paperSize,
            exclude_sections=req.excludeSections,
            include_simulated=req.includeSimulated,
        )
        data = build_report_data(store, cfg, pricing=load_pricing())
        return Response(
            content=render_html(data).encode("utf-8"),
            media_type="text/html",
            headers={"Content-Disposition": f'attachment; filename="agentscope-{req.template}.html"'},
        )

    @app.post("/api/reports/zip")
    def report_zip(req: ReportRequest) -> Response:
        cfg = ReportConfig(
            template=req.template,
            period=req.period,
            date_from=req.dateFrom,
            date_to=req.dateTo,
            agent_id=req.agentId,
            model=req.model,
            project_id=req.projectId,
            custom_title=req.customTitle,
            hide_sensitive_projects=req.hideSensitiveProjects,
            compact=req.compact,
            paper_size=req.paperSize,
            exclude_sections=req.excludeSections,
            include_simulated=req.includeSimulated,
        )
        data = build_report_data(store, cfg, pricing=load_pricing())
        z_bytes = render_zip_bundle(data, req.zipFiles, paper_size=req.paperSize)
        return Response(
            content=z_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="agentscope-{req.template}-bundle.zip"'},
        )

    @app.get("/api/insights")
    def insights(includeSimulated: bool = Query(default=False)) -> dict[str, Any]:
        return {"insights": generate_insights(store, include_simulated=includeSimulated)}

    @app.get("/api/research")
    def research(includeSimulated: bool = Query(default=False)) -> dict[str, Any]:
        return get_research_summary(store, include_simulated=includeSimulated)

    @app.get("/api/export")
    def export_data(
        format: str = Query(default="json"),
        includeSimulated: bool = Query(default=False),
    ) -> Response:
        try:
            data, media = export_dataset(store, format, include_simulated=includeSimulated)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from exc
        ext = format.lower()
        return Response(
            content=data,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="agentscope-dataset.{ext}"'},
        )

    @app.post("/api/demo/seed")
    def seed_demo() -> dict[str, Any]:
        res = seed_interactive_demo(store)
        return {"ok": True, "seeded": res}

    @app.delete("/api/demo")
    def clear_demo() -> dict[str, Any]:
        store.delete_simulated_data()
        return {"ok": True}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        monitor = app.state.monitor
        return {
            "consentGranted": bool(store.get_setting("consentGranted", False)),
            "optInContentInspection": bool(store.get_setting("optInContentInspection", False)),
            "customDirectories": store.get_setting("customDirectories", []),
            "branding": store.get_setting("branding", {"appName": "AgentScope", "accentLabel": "Personal AI Observatory"}),
            "watcherPaused": monitor.paused if monitor else True,
            "installations": store.list_installations(),
        }

    @app.put("/api/settings/branding")
    def update_branding(req: BrandSettingsRequest) -> dict[str, Any]:
        store.set_setting("branding", {"appName": req.appName[:40], "accentLabel": (req.accentLabel or "")[:60]})
        store.set_setting("optInContentInspection", bool(req.optInContentInspection))
        return {"ok": True}

    @app.get("/api/settings/budgets")
    def get_budgets() -> dict[str, Any]:
        return get_budget_status(store)

    @app.put("/api/settings/budgets")
    def update_budgets(req: BudgetSettingsRequest) -> dict[str, Any]:
        store.set_setting(
            "budgets",
            {
                "monthlyApiEquivLimitUsd": req.monthlyApiEquivLimitUsd if req.monthlyApiEquivLimitUsd and req.monthlyApiEquivLimitUsd > 0 else None,
                "monthlyActualSpendLimitUsd": req.monthlyActualSpendLimitUsd if req.monthlyActualSpendLimitUsd and req.monthlyActualSpendLimitUsd > 0 else None,
                "alertsEnabled": bool(req.alertsEnabled),
            },
        )
        return get_budget_status(store)

    @app.post("/api/settings/custom-dirs")
    def add_custom_dir(req: CustomDirRequest) -> dict[str, Any]:
        try:
            validated = validate_custom_directory(req.path, home=base_home)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        dirs = list(store.get_setting("customDirectories", []))
        if str(validated) not in dirs:
            dirs.append(str(validated))
            store.set_setting("customDirectories", dirs)
        return {"customDirectories": dirs}

    @app.delete("/api/settings/custom-dirs")
    def remove_custom_dir(path: str = Query(...)) -> dict[str, Any]:
        dirs = [d for d in store.get_setting("customDirectories", []) if d != path]
        store.set_setting("customDirectories", dirs)
        return {"customDirectories": dirs}

    @app.post("/api/watcher/pause")
    def pause_watcher() -> dict[str, Any]:
        if app.state.monitor:
            app.state.monitor.pause()
        return {"paused": True}

    @app.post("/api/watcher/resume")
    def resume_watcher() -> dict[str, Any]:
        if app.state.monitor:
            app.state.monitor.resume()
        return {"paused": False}

    @app.delete("/api/data")
    def delete_all_data() -> dict[str, Any]:
        store.clear_all_data(keep_settings=True)
        return {"ok": True}

    # --- Phase 3 Endpoints ---

    @app.get("/api/system")
    def system_info() -> dict[str, Any]:
        return detect_system_info()

    @app.get("/api/activity/calendar")
    def activity_calendar(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        agentId: Optional[str] = Query(default=None),
        model: Optional[str] = Query(default=None),
        projectId: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_activity_calendar(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            agent_id=agentId,
            model=model,
            project_id=projectId,
            include_simulated=includeSimulated,
        )

    @app.get("/api/activity/day")
    def activity_day(
        day: str = Query(...),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_day_drilldown(store, day=day, include_simulated=includeSimulated)

    @app.get("/api/activity/live")
    def activity_live(
        agentId: Optional[str] = Query(default=None),
        eventType: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=250),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return list_live_events(
            store,
            agent_id=agentId,
            event_type=eventType,
            search=search,
            limit=limit,
            include_simulated=includeSimulated,
        )

    @app.get("/api/data-sources")
    def data_sources() -> dict[str, Any]:
        return get_data_sources(store, ctx=build_ctx())

    @app.get("/api/costs/waterfall")
    def costs_waterfall(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_cost_waterfall(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            include_simulated=includeSimulated,
        )

    @app.get("/api/wrapped")
    def wrapped_recap(
        dateFrom: Optional[str] = Query(default=None),
        dateTo: Optional[str] = Query(default=None),
        includeSimulated: bool = Query(default=False),
    ) -> dict[str, Any]:
        return get_wrapped_recap(
            store,
            date_from=dateFrom,
            date_to=dateTo,
            include_simulated=includeSimulated,
        )

    @app.get("/api/notebooks")
    def notebooks_list() -> dict[str, Any]:
        return {"notebooks": list_notebooks(store)}

    @app.post("/api/notebooks")
    def notebooks_save(payload: dict[str, Any]) -> dict[str, Any]:
        return save_notebook(store, payload)

    @app.delete("/api/notebooks/{notebook_id}")
    def notebooks_delete(notebook_id: str) -> dict[str, Any]:
        delete_notebook(store, notebook_id)
        return {"ok": True}

    @app.get("/api/scenarios")
    def scenarios_list() -> dict[str, Any]:
        return {"scenarios": list_scenarios(store)}

    @app.post("/api/scenarios")
    def scenarios_save(payload: dict[str, Any]) -> dict[str, Any]:
        return save_scenario(store, payload)

    @app.delete("/api/scenarios/{scenario_id}")
    def scenarios_delete(scenario_id: str) -> dict[str, Any]:
        delete_scenario(store, scenario_id)
        return {"ok": True}

    return app
