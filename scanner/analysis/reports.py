"""Editorial reporting engine: PDF (ReportLab), GitHub Markdown, HTML, CSV, JSON, and ZIP bundles."""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import zipfile
from dataclasses import dataclass, field
from typing import Any, Optional

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from scanner.analysis.diagnostics import audit_pricing_coverage
from scanner.analysis.explorer import get_data_quality
from scanner.analysis.queries import get_overview, list_projects, list_sessions
from scanner.analysis.reconciliation import reconcile_agents
from scanner.analysis.simulator import get_cost_intelligence, simulate_workload_routing
from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore

TEMPLATE_TITLES = {
    "personal_usage": "Personal AI Usage Report",
    "ai_economics": "AI Economics Report",
    "developer_research": "Developer Research Report",
    "project_usage": "Project Usage Report",
}


@dataclass
class ReportConfig:
    template: str = "personal_usage"
    period: str = "30d"  # today | 7d | 30d | month | year | lifetime | custom
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    agent_id: Optional[str] = None
    model: Optional[str] = None
    project_id: Optional[str] = None
    custom_title: Optional[str] = None
    hide_sensitive_projects: bool = True
    compact: bool = False
    paper_size: str = "letter"  # letter | A4
    exclude_sections: list[str] = field(default_factory=list)
    include_simulated: bool = False


def resolve_period_dates(period: str, date_from: Optional[str], date_to: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    today = dt.date.today()
    p = period.lower()
    if p == "today":
        return today.isoformat(), today.isoformat()
    if p == "7d":
        return (today - dt.timedelta(days=6)).isoformat(), today.isoformat()
    if p == "30d":
        return (today - dt.timedelta(days=29)).isoformat(), today.isoformat()
    if p == "month":
        return today.replace(day=1).isoformat(), today.isoformat()
    if p == "year":
        return today.replace(month=1, day=1).isoformat(), today.isoformat()
    if p == "lifetime":
        return None, None
    return date_from, date_to


def _fmt_tok(v: Optional[int]) -> str:
    if v is None:
        return "Unavailable"
    if v >= 1_000_000_000:
        return f"{v / 1_000_000_000:.2f}B"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{v / 1_000:.1f}K"
    return f"{v:,}"


def _fmt_usd(v: Optional[float]) -> str:
    if v is None:
        return "Unavailable"
    if v < 0:
        return f"-${abs(v):,.2f}"
    return f"${v:,.2f}"


def build_report_data(
    store: SQLiteStore,
    config: ReportConfig,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    reg = pricing or PricingRegistry.load()
    d_from, d_to = resolve_period_dates(config.period, config.date_from, config.date_to)
    ov = get_overview(
        store,
        date_from=d_from,
        date_to=d_to,
        agent_id=config.agent_id,
        model=config.model,
        project_id=config.project_id,
        include_simulated=config.include_simulated,
    )
    costs = get_cost_intelligence(store, pricing=reg, include_simulated=config.include_simulated)
    sim = simulate_workload_routing(
        store,
        date_from=d_from,
        date_to=d_to,
        agent_id=config.agent_id,
        project_id=config.project_id,
        include_simulated=config.include_simulated,
        pricing=reg,
    )
    dq = get_data_quality(store, pricing=reg)
    rec = reconcile_agents(store, pricing=reg)
    pa = audit_pricing_coverage(store, pricing=reg)
    projects = list_projects(store, date_from=d_from, date_to=d_to, include_simulated=config.include_simulated)
    sessions = list_sessions(
        store,
        date_from=d_from,
        date_to=d_to,
        agent_id=config.agent_id,
        model=config.model,
        project_id=config.project_id,
        include_simulated=config.include_simulated,
        limit=25 if not config.compact else 10,
    )["items"]

    if config.hide_sensitive_projects:
        proj_alias_map = {p["projectId"]: f"Project-{idx + 1}" for idx, p in enumerate(projects)}
        for p in projects:
            p["name"] = proj_alias_map.get(p["projectId"], p["projectId"])
        for p in ov.get("topProjects", []):
            p["name"] = proj_alias_map.get(p["projectId"], p["projectId"])
        for s in sessions:
            if s.get("projectId"):
                s["projectName"] = proj_alias_map.get(s["projectId"], s["projectId"])

    title = config.custom_title or TEMPLATE_TITLES.get(config.template, "Personal AI Usage Report")
    generated_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    # Collect referenced pricing sources
    used_models = {m["model"] for m in ov.get("models", [])}
    sources = []
    for entry in reg.models:
        if not used_models or entry["id"] in used_models or any(a in m for m in used_models for a in entry.get("aliases", [])):
            sources.append({
                "model": entry["id"],
                "provider": entry["provider"],
                "effectiveDate": entry["effectiveDate"],
                "lastVerifiedDate": entry.get("lastVerifiedDate", reg.updated_at),
                "source": entry["source"],
                "url": entry.get("officialSourceUrl", ""),
            })

    return {
        "title": title,
        "template": config.template,
        "generatedAt": generated_at,
        "period": {"key": config.period, "dateFrom": d_from, "dateTo": d_to},
        "filters": {"agentId": config.agent_id, "model": config.model, "projectId": config.project_id},
        "compact": config.compact,
        "hideSensitiveProjects": config.hide_sensitive_projects,
        "excludeSections": set(config.exclude_sections),
        "overview": ov,
        "costs": costs,
        "simulation": sim,
        "dataQuality": dq,
        "reconciliation": rec,
        "pricingAudit": pa,
        "projects": projects[: (10 if config.compact else 30)],
        "sessions": sessions,
        "pricingSources": sources,
    }


def render_markdown(data: dict[str, Any]) -> str:
    t = data["overview"]["totals"]
    cov = data["overview"].get("pricingCoverage") or {}
    cov_str = (
        f"{cov['pricedRequests']:,}/{cov['totalTokenizedRequests']:,} ({(cov['coverageShare'] or 0) * 100:.1f}%)"
        if cov.get("totalTokenizedRequests")
        else "No tokenized requests"
    )
    excl = data["excludeSections"]
    p_from = data["period"]["dateFrom"] or "Start"
    p_to = data["period"]["dateTo"] or "Present"
    sub_econ = data["costs"]["subscriptionEconomics"]
    exp = data["costs"]["expenditure"]

    lines = [
        f"# {data['title']}",
        "",
        f"- **Template:** `{data['template']}`",
        f"- **Reporting period:** `{p_from}` to `{p_to}` (`{data['period']['key']}`)",
        f"- **Generated at:** `{data['generatedAt']}`",
        f"- **Pricing registry version:** `{data['costs']['pricingVersion']}` (Coverage: {cov_str})",
        "",
        "> **Financial Distinction Notice:** Estimated API-equivalent expenditure reflects public API list prices applied to observed tokens. Subscription fees, actual billed API spend, local inference, and simulated savings are tracked separately and never merged into one total.",
        "",
    ]

    if "summary" not in excl:
        lines.extend([
            "## Executive Summary & Key Metrics",
            "",
            "| Metric | Value | Provenance |",
            "| --- | ---: | --- |",
            f"| Sessions | {t['sessions']:,} | Observed |",
            f"| Total Observed Tokens | {_fmt_tok(t['totalTokens'])} | Includes summary-only source totals where available |",
            f"| Session Summary-only Tokens | {_fmt_tok(t['summaryOnlyTokens'])} | Observed; input/output split unavailable |",
            f"| Active Days | {t['activeDays']:,} | Calculated |",
            f"| Model Requests | {t['modelRequests']:,} | Observed |",
            f"| Tool Calls | {t['toolCalls']:,} | Observed |",
            f"| Uncached Input Tokens | {_fmt_tok(t['inputTokens'])} | Observed |",
            f"| Cache Read Tokens | {_fmt_tok(t['cacheReadTokens'])} | Observed |",
            f"| Output Tokens | {_fmt_tok(t['outputTokens'])} | Observed |",
            f"| Reasoning Tokens | {_fmt_tok(t['reasoningTokens'])} | Observed |",
            f"| Estimated API-Equivalent Value | {_fmt_usd(t['estimatedUsd'])} | Estimated |",
            f"| Actual Billed API Expenditure | {_fmt_usd(exp['actualBilledUsd'])} | Observed / Unavailable |",
            f"| Monthly Subscription Expenditure | {_fmt_usd(exp['subscriptionMonthlyUsd'])} | User supplied |",
            "",
        ])

    if "models" not in excl and data["overview"]["models"]:
        lines.extend([
            "## Model & Provider Breakdown",
            "",
            "| Model | Provider | Requests | Input | Cache Read | Output | API-Equivalent |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for m in data["overview"]["models"]:
            lines.append(
                f"| `{m['model']}` | {m['provider']} | {m['requests']:,} | {_fmt_tok(m['inputTokens'])} | "
                f"{_fmt_tok(m['cacheReadTokens'])} | {_fmt_tok(m['outputTokens'])} | "
                f"{'Unpriced' if m.get('pricedRequests', 1) == 0 else _fmt_usd(m['estimatedUsd'])} |"
            )
        lines.append("")

    if "subscriptions" not in excl:
        lines.extend([
            "## Subscription Economics",
            "",
            f"- **Configured monthly subscription spend:** {_fmt_usd(sub_econ['monthlyExpenditureUsd'])}",
            f"- **Observed API-equivalent value:** {_fmt_usd(sub_econ['apiEquivalentValueUsd'])}",
            f"- **Value per subscription dollar:** {sub_econ['valuePerSubscriptionDollar']}x" if sub_econ["valuePerSubscriptionDollar"] else "- **Value per subscription dollar:** Unavailable",
            f"- **Break-even date:** {sub_econ['breakEvenDay'] or 'Not reached / no subscription configured'}",
            "",
        ])

    if "projects" not in excl and data["projects"]:
        lines.extend([
            "## Project Breakdown",
            "",
            "| Project | Sessions | Active Days | Tokens | API-Equivalent |",
            "| --- | ---: | ---: | ---: | ---: |",
        ])
        for p in data["projects"]:
            tok = p["inputTokens"] + p["outputTokens"] + p["cacheReadTokens"]
            lines.append(
                f"| {p['name']} | {p['sessions']:,} | {p['activeDays']:,} | {_fmt_tok(tok)} | {_fmt_usd(p['estimatedUsd'])} |"
            )
        lines.append("")

    if "simulation" not in excl:
        pr = data["simulation"]["policyResult"]
        baseline_usd = data["simulation"]["observedVolume"]["baselineEstimatedUsd"]
        priced_share = cov.get("coverageShare") if cov.get("totalTokenizedRequests") else 0
        if baseline_usd <= 0 and not priced_share:
            sim_lines = [
                "## Model Substitution Simulation",
                "",
                "- **Observed Baseline:** Unpriced (0% registry coverage across observed models)",
                f"- **Simulated Hybrid Policy (all observed tokens mapped to target rates):** {_fmt_usd(pr['simulatedTotalUsd'])}",
                f"- **Caveat:** {data['simulation']['disclaimer']}",
                "",
            ]
        else:
            sim_lines = [
                "## Model Substitution Simulation",
                "",
                f"- **Observed Baseline:** {_fmt_usd(baseline_usd)}",
                f"- **Simulated Hybrid Policy:** {_fmt_usd(pr['simulatedTotalUsd'])}",
                f"- **Simulated Difference:** {_fmt_usd(pr['savingsUsd'])} ({pr['savingsShare'] * 100:.1f}%)",
                f"- **Caveat:** {data['simulation']['disclaimer']}",
                "",
            ]
        lines.extend(sim_lines)

    if "reconciliation" not in excl and data.get("reconciliation"):
        pa_sum = (data.get("pricingAudit") or {}).get("summary") or {}
        lines.extend([
            "## Historical Reconciliation & Pricing Coverage",
            "",
            f"- **Request-level pricing coverage:** {pa_sum.get('pricedRequests', 0):,} / {pa_sum.get('totalTokenizedRequests', 0):,} ({pa_sum.get('requestCoveragePct', 0):.1f}%)",
            f"- **Token-weighted I/O coverage:** {pa_sum.get('tokenWeightedIoCoveragePct', 0):.1f}%",
            f"- **Unpriced tokenized requests:** {pa_sum.get('unpricedRequests', 0):,}",
            "",
            "| Agent | Source Sessions | Imported Sessions | Diff | Tokenized Reqs | Priced Reqs | Earliest | Latest |",
            "| --- | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        ])
        for a in data["reconciliation"].get("agents", []):
            lines.append(
                f"| {a['name']} | {a['sourceSessionsDiscovered']} | {a['sessionsImported']} | {a['discrepancyCount']} | "
                f"{a['requestsWithTokens']} | {a['requestsPriced']} | {(a['earliestAvailableSession'] or '—')[:10]} | {(a['latestAvailableSession'] or '—')[:10]} |"
            )
        lines.append("")

    if "methodology" not in excl:
        lines.extend([
            "## Methodology, Limitations & Pricing Sources",
            "",
            "1. **No double counting:** Cached input tokens are subtracted from provider totals where inclusive (e.g., Codex, Gemini). Reasoning tokens are billed separately only when not already included inside output tokens.",
            "2. **Decimal arithmetic:** All request-level calculations use `decimal.Decimal` without premature per-request rounding.",
            "3. **Missing data:** Unavailable token counts or unknown model prices remain `null` (`Unavailable`), never coerced to `0`.",
            "4. **Privacy:** Raw prompt text, workspace filesystem paths, and source code are excluded.",
            "",
            "### Pricing Sources",
            "",
            "| Model ID | Provider | Effective Date | Source |",
            "| --- | --- | --- | --- |",
        ])
        for s in data["pricingSources"]:
            lines.append(f"| `{s['model']}` | {s['provider']} | {s['effectiveDate']} | {s['source']} ({s['url']}) |")
        lines.append("")

    return "\n".join(lines)


def render_html(data: dict[str, Any]) -> str:
    md_esc = html.escape(render_markdown(data))
    t = data["overview"]["totals"]
    title = html.escape(data["title"])
    rows_m = "".join(
        f"<tr><td><code>{html.escape(m['model'])}</code></td><td>{html.escape(str(m['provider']))}</td>"
        f"<td style='text-align:right'>{m['requests']:,}</td><td style='text-align:right'>{_fmt_usd(m['estimatedUsd'])}</td></tr>"
        for m in data["overview"]["models"][:15]
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#F8F7F2; color:#20231F; margin:0; padding:40px 24px; }}
  .wrap {{ max-width:900px; margin:0 auto; background:#fff; border:1px solid #E0E3DC; border-radius:12px; padding:36px; }}
  h1 {{ margin:0 0 6px; font-size:26px; }}
  .meta {{ color:#666C65; font-size:13px; margin-bottom:24px; }}
  .grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:20px 0; }}
  .tile {{ background:#F8F7F2; border:1px solid #E0E3DC; border-radius:8px; padding:12px; }}
  .tile .k {{ font-size:11px; color:#666C65; text-transform:uppercase; }}
  .tile .v {{ font-size:20px; font-weight:600; margin-top:4px; }}
  table {{ width:100%; border-collapse:collapse; margin:18px 0; font-size:13px; }}
  th, td {{ padding:8px 10px; border-bottom:1px solid #E0E3DC; text-align:left; }}
  th {{ color:#666C65; font-size:12px; }}
  pre {{ white-space:pre-wrap; font-size:12px; background:#F8F7F2; padding:16px; border-radius:8px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{title}</h1>
  <div class="meta">Generated {html.escape(data['generatedAt'])} · Pricing {html.escape(data['costs']['pricingVersion'])}</div>
  <div class="grid">
    <div class="tile"><div class="k">Sessions</div><div class="v">{t['sessions']:,}</div></div>
    <div class="tile"><div class="k">Total Observed Tokens</div><div class="v">{_fmt_tok(t['totalTokens'])}</div></div>
    <div class="tile"><div class="k">Summary-only Tokens</div><div class="v">{_fmt_tok(t['summaryOnlyTokens'])}</div></div>
    <div class="tile"><div class="k">API-Equivalent</div><div class="v">{_fmt_usd(t['estimatedUsd'])}</div></div>
  </div>
  <h2>Models</h2>
  <table><thead><tr><th>Model</th><th>Provider</th><th style="text-align:right">Requests</th><th style="text-align:right">API-Equiv</th></tr></thead><tbody>{rows_m}</tbody></table>
  <h2>Full Markdown Source</h2>
  <pre>{md_esc}</pre>
</div>
</body>
</html>"""


class _NumberedCanvasMixin:
    """Helper to render page X of Y footers via ReportLab onPage callbacks."""


def render_pdf_bytes(data: dict[str, Any], paper_size: str = "letter") -> bytes:
    """Generate a real selectable-text multipage PDF with cover page, vector charts, and wrapped tables."""
    buf = io.BytesIO()
    psize = A4 if paper_size.upper() == "A4" else letter
    doc = SimpleDocTemplate(
        buf,
        pagesize=psize,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.7 * inch,
        title=data["title"],
        author="AgentScope Local Observatory",
    )

    styles = getSampleStyleSheet()
    ink = colors.HexColor("#20231F")
    muted = colors.HexColor("#666C65")
    border = colors.HexColor("#E0E3DC")
    paper = colors.HexColor("#F8F7F2")
    mint = colors.HexColor("#BDE8C8")
    accent = colors.HexColor("#2C5E3F")

    s_title = ParagraphStyle("ASTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=24, textColor=ink, alignment=0, spaceAfter=8)
    s_h1 = ParagraphStyle("ASH1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=ink, spaceBefore=14, spaceAfter=6)
    s_body = ParagraphStyle("ASBody", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=ink, spaceAfter=6)
    s_muted = ParagraphStyle("ASMuted", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=muted, spaceAfter=6)

    excl = data["excludeSections"]
    t = data["overview"]["totals"]
    exp = data["costs"]["expenditure"]
    sub_econ = data["costs"]["subscriptionEconomics"]
    cov = data["overview"].get("pricingCoverage") or {}
    p_from = data["period"]["dateFrom"] or "Start"
    p_to = data["period"]["dateTo"] or "Present"

    story: list[Any] = []

    # --- Cover Page ---
    cover_banner = Drawing(450, 36)
    cover_banner.add(Rect(0, 6, 175, 22, rx=11, ry=11, fillColor=mint, strokeColor=None))
    cover_banner.add(String(12, 13, "AGENTSCOPE RESEARCH EDITION", fontName="Helvetica-Bold", fontSize=8.5, fillColor=accent))
    story.append(Spacer(1, 0.4 * inch))
    story.append(cover_banner)
    story.append(Spacer(1, 0.2 * inch))
    story.append(Paragraph(html.escape(data["title"]), s_title))
    story.append(Paragraph(f"Template: {html.escape(TEMPLATE_TITLES.get(data['template'], data['template']))}", s_body))
    story.append(Paragraph(f"Reporting Period: {p_from} to {p_to} ({data['period']['key']})", s_body))
    story.append(Paragraph(f"Generated: {data['generatedAt']} · Pricing Registry: v{data['costs']['pricingVersion']}", s_muted))
    story.append(Spacer(1, 0.25 * inch))

    cov_pct = f"{(cov.get('coverageShare') or 0) * 100:.1f}%" if cov.get("totalTokenizedRequests") else "N/A"
    cover_table = Table(
        [
            ["Observed Sessions", "Total Observed Tokens", "Summary-only Tokens", "API-Equivalent Value"],
            [f"{t['sessions']:,}", _fmt_tok(t["totalTokens"]), _fmt_tok(t["summaryOnlyTokens"]), _fmt_usd(t["estimatedUsd"])],
            ["Actual Billed API", "Subscriptions / mo", "Pricing Coverage", "Active Time"],
            [_fmt_usd(exp["actualBilledUsd"]), _fmt_usd(exp["subscriptionMonthlyUsd"]), cov_pct, f"{round((t['activeTimeMs'] or 0) / 3600000, 1)}h"],
        ],
        colWidths=[1.65 * inch] * 4,
    )
    cover_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), paper),
        ("BACKGROUND", (0, 2), (-1, 2), paper),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("FONTSIZE", (0, 2), (-1, 2), 8),
        ("FONTSIZE", (0, 1), (-1, 1), 13),
        ("FONTSIZE", (0, 3), (-1, 3), 12),
        ("TEXTCOLOR", (0, 0), (-1, 0), muted),
        ("TEXTCOLOR", (0, 2), (-1, 2), muted),
        ("BOX", (0, 0), (-1, -1), 0.75, border),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, border),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(cover_table)
    story.append(Spacer(1, 0.25 * inch))
    story.append(Paragraph(
        "<b>Transparency Notice:</b> API-equivalent expenditure values observed tokens at public API list rates. "
        "Flat subscription plans, actual billed API spend, local inference costs, and simulated substitutions are reported separately. "
        "Raw prompts, source code, and local directory paths are excluded by default.",
        s_muted,
    ))
    story.append(PageBreak())

    # --- Daily Expenditure Vector Bar Chart ---
    if "summary" not in excl:
        daily = data["overview"].get("daily") or []
        if daily:
            recent = daily[-24:]
            drawing = Drawing(460, 170)
            bc = VerticalBarChart()
            bc.x = 42
            bc.y = 26
            bc.height = 120
            bc.width = 400
            bc.data = [[round(d["estimatedUsd"], 2) for d in recent]]
            bc.bars[0].fillColor = accent
            bc.categoryAxis.categoryNames = [d["day"][5:] for d in recent]
            bc.categoryAxis.labels.fontSize = 6.5
            bc.categoryAxis.labels.angle = 45
            bc.categoryAxis.labels.boxAnchor = "ne"
            bc.categoryAxis.labels.dy = -4
            bc.valueAxis.valueMin = 0
            bc.valueAxis.labels.fontSize = 7
            drawing.add(bc)
            story.append(KeepTogether([
                Paragraph("Daily API-Equivalent Expenditure Trend (USD)", s_h1),
                drawing,
                Spacer(1, 0.1 * inch),
            ]))

    # --- Model Comparison Table ---
    if "models" not in excl and data["overview"]["models"]:
        story.append(Paragraph("Model & Provider Breakdown", s_h1))
        m_rows = [["Model", "Provider", "Requests", "Input", "Cache Read", "Output", "API-Equiv"]]
        for m in data["overview"]["models"]:
            m_rows.append([
                m["model"][:28],
                str(m["provider"]),
                f"{m['requests']:,}",
                _fmt_tok(m["inputTokens"]),
                _fmt_tok(m["cacheReadTokens"]),
                _fmt_tok(m["outputTokens"]),
                "Unpriced" if m.get("pricedRequests", 1) == 0 else _fmt_usd(m["estimatedUsd"]),
            ])
        mt = Table(m_rows, repeatRows=1, splitByRow=1, colWidths=[1.6 * inch, 0.75 * inch, 0.7 * inch, 0.8 * inch, 0.85 * inch, 0.75 * inch, 0.85 * inch])
        mt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), paper),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("LINEBELOW", (0, 0), (-1, 0), 1, border),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, border),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(mt)

    # --- Project Analysis ---
    if "projects" not in excl and data["projects"]:
        story.append(Paragraph("Project Analysis", s_h1))
        p_rows = [["Project", "Sessions", "Active Days", "Total Tokens", "API-Equiv"]]
        for p in data["projects"]:
            tok = p["inputTokens"] + p["outputTokens"] + p["cacheReadTokens"]
            p_rows.append([p["name"][:34], f"{p['sessions']:,}", f"{p['activeDays']:,}", _fmt_tok(tok), _fmt_usd(p["estimatedUsd"])])
        pt = Table(p_rows, repeatRows=1, splitByRow=1, colWidths=[2.3 * inch, 0.9 * inch, 0.9 * inch, 1.15 * inch, 1.05 * inch])
        pt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), paper),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("LINEBELOW", (0, 0), (-1, 0), 1, border),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, border),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(pt)

    # --- Subscription & Simulation ---
    if "subscriptions" not in excl:
        story.append(Paragraph("Subscription Economics", s_h1))
        story.append(Paragraph(
            f"Monthly subscription spend: <b>{_fmt_usd(sub_econ['monthlyExpenditureUsd'])}</b> · "
            f"Observed API-equivalent value: <b>{_fmt_usd(sub_econ['apiEquivalentValueUsd'])}</b> · "
            f"Value per subscription dollar: <b>{sub_econ['valuePerSubscriptionDollar'] or 'N/A'}x</b> · "
            f"Break-even date: <b>{sub_econ['breakEvenDay'] or 'N/A'}</b>.",
            s_body,
        ))

    if "simulation" not in excl:
        pr = data["simulation"]["policyResult"]
        baseline_usd = data["simulation"]["observedVolume"]["baselineEstimatedUsd"]
        priced_share = cov.get("coverageShare") if cov.get("totalTokenizedRequests") else 0
        story.append(Paragraph("Model Substitution Simulation", s_h1))
        if baseline_usd <= 0 and not priced_share:
            story.append(Paragraph(
                f"Observed baseline: <b>Unpriced (0.0% registry coverage)</b> · "
                f"Simulated hybrid policy (all observed tokens at target rates): <b>{_fmt_usd(pr['simulatedTotalUsd'])}</b>.",
                s_body,
            ))
        else:
            story.append(Paragraph(
                f"Baseline API-equivalent: <b>{_fmt_usd(baseline_usd)}</b> · "
                f"Simulated hybrid policy: <b>{_fmt_usd(pr['simulatedTotalUsd'])}</b> · "
                f"Difference: <b>{_fmt_usd(pr['savingsUsd'])} ({pr['savingsShare'] * 100:.1f}%)</b>.",
                s_body,
            ))
        story.append(Paragraph(html.escape(data["simulation"]["disclaimer"]), s_muted))

    # --- Methodology & Pricing Sources ---
    if "reconciliation" not in excl and data.get("reconciliation"):
        pa_sum = (data.get("pricingAudit") or {}).get("summary") or {}
        story.append(Paragraph("Historical Reconciliation & Pricing Coverage", s_h1))
        story.append(Paragraph(
            f"Request-level pricing coverage: <b>{pa_sum.get('pricedRequests', 0):,} / {pa_sum.get('totalTokenizedRequests', 0):,} "
            f"({pa_sum.get('requestCoveragePct', 0):.1f}%)</b> · Token-weighted I/O coverage: "
            f"<b>{pa_sum.get('tokenWeightedIoCoveragePct', 0):.1f}%</b> · Unpriced tokenized requests: "
            f"<b>{pa_sum.get('unpricedRequests', 0):,}</b>.",
            s_body,
        ))
        rec_rows = [["Agent", "Source", "Imported", "Diff", "Tok Reqs", "Priced", "Window"]]
        for a in data["reconciliation"].get("agents", []):
            win = f"{(a['earliestAvailableSession'] or '—')[:10]} → {(a['latestAvailableSession'] or '—')[:10]}"
            rec_rows.append([
                a["name"][:22],
                str(a["sourceSessionsDiscovered"]),
                str(a["sessionsImported"]),
                str(a["discrepancyCount"]),
                str(a["requestsWithTokens"]),
                str(a["requestsPriced"]),
                win,
            ])
        if len(rec_rows) > 1:
            rt = Table(rec_rows, repeatRows=1, splitByRow=1, colWidths=[1.4 * inch, 0.65 * inch, 0.7 * inch, 0.55 * inch, 0.7 * inch, 0.65 * inch, 1.65 * inch])
            rt.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), paper),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("ALIGN", (1, 0), (5, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.35, border),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(rt)

    if "methodology" not in excl:
        story.append(Paragraph("Methodology, Coverage & Pricing Sources", s_h1))
        story.append(Paragraph(
            "Calculations use decimal-safe arithmetic (decimal.Decimal) normalized to USD per 1M tokens. "
            "Cached input tokens are excluded from uncached input where provider schemas are inclusive. "
            "Unknown models remain unpriced (null) rather than silently inheriting fallback pricing.",
            s_body,
        ))
        if data["pricingSources"]:
            s_rows = [["Model", "Provider", "Effective", "Source"]]
            for s in data["pricingSources"]:
                s_rows.append([s["model"][:24], s["provider"], s["effectiveDate"], s["source"][:36]])
            st_tbl = Table(s_rows, repeatRows=1, splitByRow=1, colWidths=[1.6 * inch, 0.9 * inch, 1.0 * inch, 2.8 * inch])
            st_tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), paper),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("LINEBELOW", (0, 0), (-1, -1), 0.35, border),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(st_tbl)

    def _draw_footer(canvas_obj: Any, doc_obj: Any) -> None:
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(muted)
        short_title = f"{data['title'][:58]}..." if len(data["title"]) > 58 else data["title"]
        canvas_obj.drawString(0.7 * inch, 0.42 * inch, f"AgentScope · {short_title}")
        canvas_obj.drawRightString(psize[0] - 0.7 * inch, 0.42 * inch, f"Page {doc_obj.page}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buf.getvalue()


def _csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(headers)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def render_zip_bundle(
    data: dict[str, Any],
    files_selected: list[str],
    paper_size: str = "letter",
) -> bytes:
    """Create a customizable ZIP bundle containing only user-selected artifacts (no raw prompts/paths)."""
    selected = set(files_selected)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        if "report.md" in selected:
            zf.writestr("report.md", render_markdown(data))
        if "report.html" in selected:
            zf.writestr("report.html", render_html(data))
        if "report.pdf" in selected:
            zf.writestr("report.pdf", render_pdf_bytes(data, paper_size=paper_size))
        if "usage.csv" in selected:
            zf.writestr(
                "usage.csv",
                _csv_bytes(
                    ["day", "requests", "tool_calls", "input_tokens", "cache_read_tokens", "output_tokens", "estimated_usd"],
                    [
                        [d["day"], d["requests"], d["toolCalls"], d["inputTokens"], d["cacheReadTokens"], d["outputTokens"], d["estimatedUsd"]]
                        for d in data["overview"]["daily"]
                    ],
                ),
            )
        if "sessions.csv" in selected:
            zf.writestr(
                "sessions.csv",
                _csv_bytes(
                    ["session_id", "agent_id", "project_name", "primary_model", "duration_ms", "requests", "tool_calls", "estimated_usd"],
                    [
                        [s["sessionId"], s["agentId"], s["projectName"] or "", s["primaryModel"] or "", s["durationMs"] or "", s["modelRequests"], s["toolCalls"], s["estimatedUsd"] if s["estimatedUsd"] is not None else ""]
                        for s in data["sessions"]
                    ],
                ),
            )
        if "models.csv" in selected:
            zf.writestr(
                "models.csv",
                _csv_bytes(
                    ["model", "provider", "tier", "requests", "input_tokens", "cache_read_tokens", "output_tokens", "estimated_usd"],
                    [
                        [m["model"], m["provider"], m["tier"], m["requests"], m["inputTokens"], m["cacheReadTokens"], m["outputTokens"], m["estimatedUsd"]]
                        for m in data["overview"]["models"]
                    ],
                ),
            )
        if "pricing.json" in selected:
            zf.writestr("pricing.json", json.dumps({"version": data["costs"]["pricingVersion"], "sources": data["pricingSources"]}, indent=2))
        if "methodology.md" in selected:
            zf.writestr(
                "methodology.md",
                "# AgentScope Methodology & Limitations\n\n"
                "- Decimal arithmetic (`decimal.Decimal`) without per-request rounding.\n"
                "- Cached tokens and reasoning tokens are never double-counted.\n"
                "- Unknown models remain unpriced (`null`) rather than falling back silently.\n"
                "- Raw conversation prompts, workspace paths, and source code are excluded.\n",
            )
    return buf.getvalue()
