# AI Cost Auditer

[![CI](https://github.com/ZeroXenith/ai-cost-auditer/actions/workflows/ci.yml/badge.svg)](https://github.com/ZeroXenith/ai-cost-auditer/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-10b981.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

**Audit real token consumption, prompt-cache efficiency, and equivalent API spend across Claude Code, OpenAI Codex, and Antigravity — with zero ban risk.**

![AI Cost Auditer Dashboard](docs/dashboard-preview.png)

---

## Zero-Ban-Risk Security Model

Most developers using **Claude Code**, **OpenAI Codex**, or **Antigravity** on official subscriptions or OAuth logins understandably refuse to route client traffic through MITM proxies or install invasive plugins that could trigger account risk flags.

**AI Cost Auditer** separates official assistants from custom API scripts:

| Workflow | Audit Method | Ban Risk | Stored Data |
| :--- | :--- | :--- | :--- |
| **Claude Code** *(native + Windows WSL2)* | Read-only `~/.claude/projects/**/*.jsonl` parser | **0%** (passive file read) | Token counts, model, project basename, timestamp |
| **OpenAI Codex** | Read-only `~/.codex/sessions/**/*.jsonl` parser | **0%** (passive file read) | Token counts, model, project basename, timestamp |
| **Antigravity** | Read-only `~/.gemini/antigravity/brain/*/transcript.jsonl` | **0%** (passive file read) | Token counts, model, session UUID, timestamp |
| **Custom BYOK Scripts** *(optional)* | Transparent local proxy (`ai-audit proxy`) | Safe for `OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL` | Token counts, model, latency ms *(never keys/prompts)* |

- **No MITM certificates**, **no monkey-patching**, **no outbound telemetry**.
- **Privacy by design**: Prompt text, source code, and API credentials are never parsed into the SQLite WAL ledger (`~/.ai-cost-auditer/ledger.db`) or exported reports.

---

## Architecture

```mermaid
flowchart LR
    CC["Claude Code Logs (Windows & WSL2)"] --> COL["Passive Read-Only Collectors"]
    CX["OpenAI Codex Rollout Logs"] --> COL
    AG["Antigravity Brain Transcripts"] --> COL
    BYOK["Custom Script (BYOK)"] --> PRX["Optional Metering Proxy"]
    COL --> WAL["SQLite WAL Ledger (Idempotent Upsert)"]
    PRX --> WAL
    WAL --> ENG["Pricing & Cache-Savings Engine"]
    ENG --> CLI["CLI (scan / sessions)"]
    ENG --> UI["Offline Dashboard (SVG + REST API)"]
```

---

## 2-Second Tryout (`--demo` Sandbox)

Explore the full telemetry dashboard safely using synthetic 14-day multi-agent data (never touches your real local files):

```bash
pip install -e .
ai-audit ui --demo
```

Or audit your real machine immediately in read-only mode:

```bash
# Scan all local logs across Claude Code (including WSL2), Codex & Antigravity
ai-audit scan --days 0

# View the top 15 most expensive sessions
ai-audit sessions --days 30 --limit 15

# Launch the bilingual (EN / 中文) local web dashboard
ai-audit ui --budget 5.00
```

---

## Accurate Token & Cache Accounting Details

Different agent platforms emit token metrics with subtle semantic differences that cause naive scripts to over-count costs:

1. **OpenAI Codex (`token_usage_record` & legacy `token_count`)**:
   - Deduplicates by `response_id` so cumulative `event_msg/token_count` mirror rows never double-count.
   - Computes `uncached_input = max(0, input_tokens - cached_input_tokens)` because OpenAI reports `cached_input_tokens` as a subset of `input_tokens`.
2. **Claude Code (`assistant` streaming chunks + Windows WSL2)**:
   - Deduplicates partial streaming updates sharing the same `requestId` / `message.id` (retaining only the final `output_tokens`).
   - Automatically checks WSL2 distributions (`\\wsl.localhost\<distro>\home\*\.claude\projects`) when running live scans on Windows.
3. **Antigravity (`PLANNER_RESPONSE`)**:
   - Treats `input_tokens` and `cache_read_tokens` as disjoint counters and tracks prompt-cache hit savings accurately.

---

## Optional BYOK Metering Proxy

For your own Python/Node scripts using pay-as-you-go API keys (`OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL`), run the zero-dependency forward proxy to meter both **non-streaming JSON** and **SSE streaming (`text/event-stream`)** usage + latency:

```bash
ai-audit proxy --port 8787 --upstream https://api.openai.com --project my-agent-app
```

---

## Custom Model Pricing

Override built-in USD-per-1M-token rates anytime by creating `~/.ai-cost-auditer/pricing.json`:

```json
{
  "my-custom-model": {
    "input_per_m": 1.0,
    "cache_read_per_m": 0.25,
    "cache_write_per_m": 1.0,
    "output_per_m": 4.0
  }
}
```

---

## Development

```bash
pip install -e ".[dev]"
ruff check src tests
pytest -v
```

## License

[MIT](LICENSE)
