"""Phase 3 tests: schema v3 rollups, activity calendar, day drilldown, live feed, data sources, notebooks & wrapped."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from scanner.api.server import create_app
from scanner.schemas import CostBreakdown, TokenBreakdown, UsageEvent
from scanner.storage.sqlite_store import SQLiteStore


def _seed_sample_store(tmp_path: Path) -> Path:
    data_dir = tmp_path / "p3-data"
    store = SQLiteStore(data_dir / "agentscope.db")
    events = [
        UsageEvent(
            id="ev_p3_1",
            agentId="codex",
            provider="openai",
            model="gpt-5.4",
            sessionId="sess_p3_1",
            projectId="proj_alpha",
            timestamp="2026-12-20T10:15:00+00:00",
            eventType="model_request",
            tokens=TokenBreakdown(input=2000, cacheRead=8000, output=500, reasoning=100),
            cost=CostBreakdown(estimatedUsd=0.05, pricingVersion="2026.12.2"),
            sourceRecordId="rec_p3_1",
            measurement="observed",
            metadata={"costCalculation": {"inputCostUsd": 0.01, "cacheReadCostUsd": 0.01, "outputCostUsd": 0.03, "pricingConfidence": "exact"}},
        ),
        UsageEvent(
            id="ev_p3_2",
            agentId="cursor",
            provider=None,
            model="default",
            sessionId="sess_p3_2",
            projectId="proj_alpha",
            timestamp="2026-12-20T12:30:00+00:00",
            eventType="model_request",
            tokens=TokenBreakdown(),
            cost=CostBreakdown(),
            sourceRecordId="rec_p3_2",
            measurement="observed",
            metadata={},
        ),
    ]
    store.ingest_events(events)
    return data_dir


def test_phase3_endpoints_and_rollups(tmp_path: Path) -> None:
    data_dir = _seed_sample_store(tmp_path)
    app = create_app(data_dir=data_dir, home_dir=tmp_path, enable_watcher=False)
    client = TestClient(app)

    # Overview pricing coverage must count ONLY tokenized requests (1/1, NOT 1/2!)
    ov = client.get("/api/overview").json()
    assert ov["pricingCoverage"]["totalTokenizedRequests"] == 1
    assert ov["pricingCoverage"]["pricedRequests"] == 1
    assert ov["pricingCoverage"]["coverageShare"] == 1.0

    # System hardware info
    sys_info = client.get("/api/system").json()
    assert "chip" in sys_info and "os" in sys_info

    # Calendar + day drilldown
    cal = client.get("/api/activity/calendar").json()
    assert cal["totalActiveDays"] == 1
    day = client.get("/api/activity/day?day=2026-12-20").json()
    assert day["summary"]["tokens"] == 10500

    # Live feed + data sources
    live = client.get("/api/activity/live").json()
    assert len(live["items"]) == 2
    ds = client.get("/api/data-sources").json()
    assert ds["summary"]["totalAdapters"] >= 20

    # Cost waterfall & wrapped
    wf = client.get("/api/costs/waterfall").json()
    assert wf["coverage"]["tokenCoverageShare"] == 1.0
    wrapped = client.get("/api/wrapped").json()
    assert wrapped["totalTokens"] == 10500

    # Notebooks CRUD
    nb_save = client.post("/api/notebooks", json={"id": "nb_test", "title": "Check Token Deltas", "cells": [{"id": "c1", "kind": "markdown", "content": "Hello"}]})
    assert nb_save.status_code == 200
    assert any(n["id"] == "nb_test" for n in client.get("/api/notebooks").json()["notebooks"])
    assert client.delete("/api/notebooks/nb_test").status_code == 200

    # Scenarios CRUD
    sc_save = client.post("/api/scenarios", json={"id": "sc_test", "name": "Hybrid Qwen", "config": {"simpleShare": 0.6}})
    assert sc_save.status_code == 200
    assert any(s["id"] == "sc_test" for s in client.get("/api/scenarios").json()["scenarios"])
    assert client.delete("/api/scenarios/sc_test").status_code == 200
