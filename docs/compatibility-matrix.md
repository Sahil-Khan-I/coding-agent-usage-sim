# AgentScope Compatibility Matrix

Generated from verified adapter capabilities (`supported`, `partial`, `experimental`, `unavailable`). Unavailable fields remain `null` in storage and render as `Unavailable` in the UI.

| Integration | Discovery | Sessions | Input / Output | Cached | Reasoning | Tool Calls | Model ID | Project ID | Actual Cost | Quota | Live | Historical |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Claude Code** | supported | supported | supported | supported | partial | supported | supported | supported | unavailable | unavailable | supported | supported |
| **OpenAI Codex CLI** | supported | supported | supported | supported | supported | supported | supported | supported | unavailable | unavailable | supported | supported |
| **Gemini CLI** | supported | supported | supported | supported | supported | supported | supported | partial | unavailable | unavailable | partial | supported |
| **Hermes** | supported | supported | supported | supported | supported | supported | supported | supported | supported | unavailable | partial | supported |
| **Pi Agent** | supported | supported | supported | supported | supported | supported | supported | supported | partial | unavailable | supported | supported |
| **Cursor** | supported | partial | unavailable | unavailable | unavailable | unavailable | supported | unavailable | unavailable | unavailable | partial | partial |
| **OpenCode** | supported | supported | unavailable | unavailable | unavailable | unavailable | unavailable | partial | unavailable | unavailable | partial | supported |
| **Antigravity** | supported | partial | unavailable | unavailable | unavailable | unavailable | unavailable | partial | unavailable | unavailable | partial | partial |
| **Cline** | supported | supported | partial | partial | unavailable | unavailable | partial | unavailable | partial | unavailable | partial | supported |
| **Roo Code** | supported | supported | partial | partial | unavailable | unavailable | partial | unavailable | partial | unavailable | partial | supported |
| **Kilo Code** | supported | supported | partial | partial | unavailable | unavailable | partial | unavailable | partial | unavailable | partial | supported |
| **Continue** | supported | partial | unavailable | unavailable | unavailable | unavailable | partial | partial | unavailable | unavailable | partial | partial |
| **GitHub Copilot** | supported | supported | supported | supported | supported | supported | supported | supported | unavailable | unavailable | supported | supported |
| **Windsurf** | supported | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable |
| **Aider** | supported | partial | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | partial |
| **Amazon Q Developer** | supported | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable |
| **OpenClaw / Amp / Kimi** | supported | partial | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | partial |
| **Ollama** | supported | experimental | unavailable | unavailable | unavailable | unavailable | partial | unavailable | unavailable | unavailable | experimental | experimental |
| **LM Studio** | supported | partial | partial | unavailable | unavailable | unavailable | partial | unavailable | supported | unavailable | partial | partial |
| **llama.cpp / vLLM / OpenRouter / LiteLLM / OpenAI-Compat** | supported | experimental | experimental | experimental | unavailable | unavailable | experimental | unavailable | experimental | unavailable | experimental | experimental |

Codex threads whose rollout JSONL is no longer present may still expose an aggregate `tokens_used` value in the local state database. AgentScope includes that value in total consumption as **summary-only** usage; it is not assigned to input/output categories or used for model-level pricing. Copilot usage is read from local event logs and, when available, `~/.copilot/session-store.db`; overlapping request records are deduplicated. Copilot's local AIU units are retained separately, and USD values are API-equivalent estimates rather than subscription charges.

Grok API rates for Grok 4.6 and 4.7 are sourced from [xAI's official pricing](https://docs.x.ai/developers/pricing), including the 200k-token long-context tier. Cursor currently exposes Grok model/request metadata but no token counters, so adding prices alone cannot produce usage totals. Antigravity's [official pricing](https://antigravity.google/pricing/) lists individual access at $0/month, Google AI Pro at $19.99/month, and Ultra from $99.99/month; included model use is governed by plan quotas, not a per-token meter, and regional prices/limits can vary. It also supports BYOK with Gemini or Google Cloud pay-as-you-go billing. The [Gemini API rates](https://ai.google.dev/gemini-api/docs/pricing) for Gemini 4 Neon and Carbon are in the registry as **API-equivalent** estimates only, not the cost of Antigravity plan usage. Antigravity's local conversation summaries expose sessions and steps but no token counters, so its token total remains unavailable.
