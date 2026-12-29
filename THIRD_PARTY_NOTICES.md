# Third-Party Notices

AgentScope incorporates concepts, algorithms, and reference pricing data inspired by or adapted from the following permissively licensed open-source projects. Copyright and license notices are preserved below.

---

## BerriAI / litellm
- **Repository:** https://github.com/BerriAI/litellm
- **Revision audited:** `3eab5fea`
- **License:** MIT License (excluding `litellm/enterprise/`, which is NOT used or included)
- **Usage:** Reference model pricing catalog (`model_prices_and_context_window.json`) synced selectively into `packages/pricing/models.json` via `scripts/sync_litellm_pricing.py`.
- **Notice:** Copyright (c) 2023 Berri AI.

---

## ccusage / ccusage
- **Repository:** https://github.com/ccusage/ccusage
- **Revision audited:** `45acc96`
- **License:** MIT License
- **Usage:** Rolling 5-hour billing-block aggregation and burn-rate projection algorithm adapted in `scanner/analysis/billing_blocks.py`, plus historical streaming deduplication patterns.
- **Notice:** Copyright (c) 2025 ryoppippi.

---

## xiufengsun / TokenTracker
- **Repository:** https://github.com/xiufengsun/TokenTracker
- **Revision audited:** `a556ab3`
- **License:** MIT License
- **Usage:** Reference architecture for broad local coding-agent auto-detection, cross-provider deduplication, and macOS menu-bar companion design.
- **Notice:** Copyright (c) 2026 xiufengsun.

---

## janekbaraniewski / openusage
- **Repository:** https://github.com/janekbaraniewski/openusage
- **Revision audited:** `4b247b8`
- **License:** MIT License
- **Usage:** Reference patterns for quota-reset windows, burn-rate forecasting, and authorized local provider discovery.
- **Notice:** Copyright (c) 2026 Jan Baraniewski.

---

## comet-ml / opik
- **Repository:** https://github.com/comet-ml/opik
- **Revision audited:** `3d98cb2`
- **License:** Apache License 2.0
- **Usage:** Conceptual reference for session trace hierarchy, nested tool spans, and evaluation $/success attribution.
- **Notice:** Copyright (c) Comet ML, Inc.

---

## langfuse / langfuse
- **Repository:** https://github.com/langfuse/langfuse
- **Revision audited:** `c8ca959`
- **License:** MIT License (excluding `ee/` directories, which are NOT used or included)
- **Usage:** Conceptual reference for trace/observation cost attribution and budget tracking workflows.
- **Notice:** Copyright (c) 2023-2026 ClickHouse, Inc.

---

All reused components and algorithms are licensed under MIT or Apache-2.0. No restricted enterprise code or proprietary assets are included.
