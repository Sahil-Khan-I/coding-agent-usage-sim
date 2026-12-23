"""Phase 2 tests: Decimal cost engine, historical pricing, subscriptions, local economics, PDF, MD, CSV, and ZIP."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader

from scanner.analysis.reports import (
    ReportConfig,
    build_report_data,
    render_markdown,
    render_pdf_bytes,
    render_zip_bundle,
)
from scanner.analysis.simulator import compute_local_cloud_economics, simulate_workload_routing
from scanner.api.server import create_app
from scanner.pricing import PricingRegistry
from scanner.schemas import CostBreakdown, TokenBreakdown, UsageEvent
from scanner.storage.sqlite_store import SQLiteStore


def test_decimal_cost_engine_manual_fixtures() -> None:
    reg = PricingRegistry.load()

    # 1. Manual fixture: Claude Sonnet 4.6 ($3/1M in, $15/1M out, $0.30/1M cache read, $3.75/1M cache write)
    # 100,000 in -> $0.30; 50,000 out -> $0.75; 500,000 cr -> $0.15; 20,000 cw -> $0.075 => $1.275 exact
    calc = reg.calculate(
        "claude-3-5-sonnet",  # alias
        input_tokens=100_000,
        output_tokens=50_000,
        cache_read_tokens=500_000,
        cache_write_tokens=20_000,
        context_tokens=150_000,
        event_timestamp="2026-12-20T10:00:00Z",
    )
    assert calc.pricing_confidence == "alias"
    assert calc.matched_model_id == "claude-sonnet-4-6"
    assert calc.unrounded_usd == Decimal("1.275000")

    # 2. Long-context tier (>200k): Claude Sonnet 4.6 switches to $6/1M in, $22.50/1M out, $0.60/1M cr
    # 100k * 6/1M = 0.60; 20k * 22.5/1M = 0.45 => 1.05
    lc = reg.calculate(
        "claude-sonnet-4-6",
        input_tokens=100_000,
        output_tokens=20_000,
        context_tokens=250_000,
        event_timestamp="2026-12-20T10:00:00Z",
    )
    assert lc.billing_mode == "long_context"
    assert lc.unrounded_usd == Decimal("1.050000")

    # 3. Batch discount (0.5x)
    batch = reg.calculate(
        "claude-sonnet-4-6",
        input_tokens=100_000,
        output_tokens=20_000,
        batch=True,
        event_timestamp="2026-12-20T10:00:00Z",
    )
    assert batch.billing_mode == "batch"
    assert batch.unrounded_usd == Decimal("0.300000")

    # 4. Reasoning tokens NOT double-counted for OpenAI vs separately billed for Gemini
    oai = reg.calculate(
        "gpt-5.4",
        input_tokens=1_000_000,
        output_tokens=100_000,
        reasoning_tokens=50_000,
        event_timestamp="2026-12-20T10:00:00Z",
    )
    # 1M * 2.50 + 100k * 15.00 = 2.50 + 1.50 = 4.00
    assert oai.unrounded_usd == Decimal("4.000000")

    gem = reg.calculate(
        "gemini-2.5-pro",
        input_tokens=1_000_000,
        output_tokens=100_000,
        reasoning_tokens=50_000,
        event_timestamp="2026-12-20T10:00:00Z",
    )
    # 1M * 1.25 + (100k + 50k) * 10.00 = 1.25 + 1.50 = 2.75
    assert gem.unrounded_usd == Decimal("2.750000")

    # 5. Historical pricing: OpenAI o3 on 2025-05-01 uses $10/1M in, $40/1M out
    o3_old = reg.calculate(
        "o3",
        input_tokens=100_000,
        output_tokens=10_000,
        event_timestamp="2025-05-01T12:00:00Z",
    )
    assert o3_old.pricing_confidence == "historical"
    assert o3_old.unrounded_usd == Decimal("1.400000")

    # 6. Pre-effective date without historical entry explicitly labels current_for_historical
    sonnet_old = reg.calculate(
        "claude-sonnet-4-6",
        input_tokens=100_000,
        output_tokens=10_000,
        event_timestamp="2023-12-01T12:00:00Z",
    )
    assert sonnet_old.pricing_confidence == "current_for_historical"

    # 7. Unknown model NEVER silently receives another model's pricing
    unk = reg.calculate("totally-unknown-model-v99", input_tokens=500_000, output_tokens=50_000)
    assert unk.estimated_usd is None
    assert unk.pricing_confidence == "unavailable"


def test_subscriptions_evaluations_and_local_economics(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "econ.db")
    reg = PricingRegistry.load()
    events = []
    for i in range(12):
        ts = f"2026-12-{10 + i:02d}T10:00:00+00:00"
        calc = reg.calculate("claude-sonnet-4-6", input_tokens=500_000, output_tokens=50_000, event_timestamp=ts)
        events.append(
            UsageEvent(
                id=f"e_{i}",
                agentId="claude_code",
                provider="anthropic",
                model="claude-sonnet-4-6",
                sessionId=f"s_{i % 4}",
                projectId=f"proj_{i % 2}",
                timestamp=ts,
                durationMs=600_000,
                eventType="model_request",
                tokens=TokenBreakdown(input=500_000, output=50_000, cacheRead=0, cacheWrite=0),
                cost=CostBreakdown(estimatedUsd=calc.estimated_usd, pricingVersion=calc.pricing_version),
                status="ok",
                sourceRecordId=f"src_{i}",
                measurement="observed",
                metadata={"projectLabel": f"SecretRepo-{i % 2}", "costCalculation": calc.to_metadata()},
            )
        )
    store.ingest_events(events)

    app = create_app(data_dir=tmp_path / "api", enable_watcher=False)
    # Use store directly via API db
    app_store: SQLiteStore = app.state.store
    app_store.ingest_events(events)
    client = TestClient(app)

    # Add annual EUR subscription with 20% tax: 240 EUR/yr -> 20 EUR/mo -> 24 EUR/mo with tax -> 24 * 1.08 = 25.92 USD/mo
    r = client.post(
        "/api/costs/subscriptions",
        json={
            "id": "sub_1",
            "provider": "anthropic",
            "planName": "Claude Pro Annual",
            "monthlyUsd": 240.0,
            "billingCycle": "annual",
            "currency": "EUR",
            "taxRatePct": 20.0,
            "allocationMethod": "proportional_tokens",
        },
    )
    assert r.status_code == 200

    costs = client.get("/api/costs?allocationMethod=proportional_tokens").json()
    assert abs(costs["subscriptionEconomics"]["monthlyExpenditureUsd"] - 25.92) < 0.02
    assert costs["subscriptionEconomics"]["breakEvenDay"] is not None
    assert len(costs["subscriptionEconomics"]["allocations"]) == 2

    # Evaluations + cost per successful task
    assert client.post("/api/evaluations", json={"modelId": "gemini-2.5-flash", "taskSuccessRate": 0.85}).status_code == 200
    sim = simulate_workload_routing(app_store, simple_share=0.6, specialized_share=0.25)
    flash_row = next(m for m in sim["whatIfSingleModel"] if m["modelId"] == "gemini-2.5-flash")
    assert flash_row["taskSuccessRate"] == 0.85
    assert flash_row["costPerSuccessfulTaskUsd"] is not None

    # Local vs Cloud economics: existing hardware vs dedicated purchase
    ex = compute_local_cloud_economics(hardware_mode="existing_hardware", system_watts=100, utilization_hours_per_day=5, electricity_usd_per_kwh=0.20)
    assert ex["monthlyHardwareDepreciationUsd"] == 0.0
    assert ex["monthlyElectricityUsd"] == 3.0  # (0.1 kW * 150h * 0.20)

    ded = compute_local_cloud_economics(
        hardware_mode="dedicated_purchase",
        hardware_purchase_usd=3600,
        depreciation_months=36,
        system_watts=100,
        utilization_hours_per_day=5,
        electricity_usd_per_kwh=0.20,
        cloud_reference_usd_per_month=203.0,
    )
    assert ded["monthlyHardwareDepreciationUsd"] == 100.0
    assert ded["paybackMonths"] == 18.0  # 3600 / (203 - 3)


def test_multipage_pdf_markdown_csv_zip_and_privacy(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "rep.db")
    reg = PricingRegistry.load()
    events = []
    # Seed 25 distinct projects & models so PDF wraps cleanly across multiple pages
    for i in range(25):
        ts = f"2026-12-{(i % 20) + 1:02d}T11:00:00+00:00"
        model = reg.models[i % len(reg.models)]["id"]
        if model == "openrouter-auto":
            model = "claude-sonnet-4-6"
        calc = reg.calculate(model, input_tokens=120_000, output_tokens=15_000, event_timestamp=ts)
        events.append(
            UsageEvent(
                id=f"rep_{i}",
                agentId="claude_code" if i % 2 == 0 else "codex",
                provider=calc.provider,
                model=model,
                sessionId=f"sess_{i}",
                projectId=f"proj_{i}",
                timestamp=ts,
                eventType="model_request",
                tokens=TokenBreakdown(input=120_000, output=15_000),
                cost=CostBreakdown(estimatedUsd=calc.estimated_usd, pricingVersion=calc.pricing_version),
                status="ok",
                sourceRecordId=f"rep_src_{i}",
                measurement="observed",
                metadata={"projectLabel": f"CONFIDENTIAL_CLIENT_REPO_{i}", "costCalculation": calc.to_metadata()},
            )
        )
    store.ingest_events(events)

    cfg = ReportConfig(
        template="ai_economics",
        period="lifetime",
        hide_sensitive_projects=True,
        paper_size="A4",
        custom_title="Private Audit Economics Report",
    )
    data = build_report_data(store, cfg, pricing=reg)
    md = render_markdown(data)
    assert "# Private Audit Economics Report" in md
    assert "CONFIDENTIAL_CLIENT_REPO" not in md
    assert "Project-1" in md

    pdf_bytes = render_pdf_bytes(data, paper_size="A4")
    assert pdf_bytes[:5] == b"%PDF-"
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) >= 2
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Private Audit Economics Report" in full_text
    assert "CONFIDENTIAL_CLIENT_REPO" not in full_text

    z_bytes = render_zip_bundle(data, ["report.md", "report.pdf", "usage.csv", "models.csv", "pricing.json"], paper_size="A4")
    with zipfile.ZipFile(io.BytesIO(z_bytes), "r") as zf:
        names = set(zf.namelist())
        assert names == {"report.md", "report.pdf", "usage.csv", "models.csv", "pricing.json"}
        assert "sessions.csv" not in names


def test_official_grok_and_antigravity_model_api_pricing() -> None:
    reg = PricingRegistry.load()

    standard = reg.calculate(
        "grok-4.6",
        input_tokens=100_000,
        output_tokens=10_000,
        cache_read_tokens=20_000,
        context_tokens=199_999,
        event_timestamp="2026-12-23T00:00:00Z",
    )
    assert standard.matched_model_id == "grok-4.6"
    assert standard.unrounded_usd == Decimal("0.270000")

    long_context = reg.calculate(
        "grok-4.6",
        input_tokens=100_000,
        output_tokens=10_000,
        cache_read_tokens=20_000,
        context_tokens=200_000,
        event_timestamp="2026-12-23T00:00:00Z",
    )
    assert long_context.billing_mode == "long_context"
    assert long_context.unrounded_usd == Decimal("0.540000")

    neon = reg.calculate(
        "gemini-neon",
        input_tokens=100_000,
        output_tokens=20_000,
        cache_read_tokens=10_000,
        event_timestamp="2026-12-23T00:00:00Z",
    )
    assert neon.matched_model_id == "gemini-4-neon"
    assert neon.unrounded_usd == Decimal("0.601500")

    carbon = reg.calculate(
        "gemini-carbon",
        input_tokens=100_000,
        output_tokens=20_000,
        cache_read_tokens=10_000,
        event_timestamp="2026-12-23T00:00:00Z",
    )
    assert carbon.matched_model_id == "gemini-4-carbon"
    assert carbon.unrounded_usd == Decimal("0.802000")
