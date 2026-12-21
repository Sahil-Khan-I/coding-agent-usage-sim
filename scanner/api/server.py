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
from scanner.adapters.registry import build_compatibility_matrix, discover_all, scan_all
from scanner.analysis.demo import seed_interactive_demo
from scanner.analysis.insights import generate_insights
from scanner.analysis.queries import (
    get_agents_comparison,
    get_context_profile,
    get_overview,
    get_project_detail,
    get_session_timeline,
    list_projects,
    list_sessions,
)
from scanner.analysis.research import export_dataset, get_research_summary
from scanner.analysis.simulator import get_cost_intelligence, simulate_workload_routing
from scanner.discovery.watcher import LiveMonitor
from scanner.pricing import PricingRegistry
from scanner.schemas import ScanProgress
from scanner.security.guards import get_data_dir, is_local_host, is_local_origin, validate_custom_directory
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
    notes: Optional[str] = None


class CustomPriceRequest(BaseModel):
    modelId: str
    provider: str
    inputPer1M: float
    outputPer1M: float
    cacheReadPer1M: float = 0.0
    cacheWritePer1M: float = 0.0


class SimulationRequest(BaseModel):
    simpleModel: str = "gemini-2.5-flash"
    frontierModel: str = "claude-opus-4-6"
    specializedModel: str = "deepseek-v3.2"
    localModel: str = "local-open-weight"
    simpleShare: float = 0.45
    specializedShare: float = 0.15
    localShare: float = 0.10
    fallbackRate: float = 0.08
    retryRate: float = 0.05
    cacheHitOverride: Optional[float] = None
    includeSimulated: bool = False


class BrandSettingsRequest(BaseModel):
    appName: str = "AgentScope"
    accentLabel: Optional[str] = None
    optInContentInspection: bool = False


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
    async def stream_scan():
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
    def costs(includeSimulated: bool = Query(default=False)) -> dict[str, Any]:
        return get_cost_intelligence(store, pricing=load_pricing(), include_simulated=includeSimulated)

    @app.post("/api/costs/subscriptions")
    def upsert_subscription(req: SubscriptionRequest) -> dict[str, Any]:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with store.connect() as con:
            con.execute(
                """
                INSERT INTO subscriptions(id, provider, plan_name, monthly_usd, notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    provider = excluded.provider,
                    plan_name = excluded.plan_name,
                    monthly_usd = excluded.monthly_usd,
                    notes = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                (req.id, req.provider, req.planName, req.monthlyUsd, req.notes, now),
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
                INSERT INTO custom_prices(model_id, provider, input_per_1m, output_per_1m, cache_read_per_1m, cache_write_per_1m, effective_date)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    provider = excluded.provider,
                    input_per_1m = excluded.input_per_1m,
                    output_per_1m = excluded.output_per_1m,
                    cache_read_per_1m = excluded.cache_read_per_1m,
                    cache_write_per_1m = excluded.cache_write_per_1m,
                    effective_date = excluded.effective_date
                """,
                (req.modelId, req.provider, req.inputPer1M, req.outputPer1M, req.cacheReadPer1M, req.cacheWritePer1M, today),
            )
        return {"ok": True}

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
            fallback_rate=req.fallbackRate,
            retry_rate=req.retryRate,
            cache_hit_override=req.cacheHitOverride,
            include_simulated=req.includeSimulated,
            pricing=load_pricing(),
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

    return app
