# AI Cost Auditer

[![CI](https://github.com/ZeroXenith/ai-cost-auditer/actions/workflows/ci.yml/badge.svg)](https://github.com/ZeroXenith/ai-cost-auditer/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-10b981.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

**Permanent, multi-year token archiving and real-time cost telemetry across Claude Code, OpenAI Codex, and Antigravity — with zero ban risk.**

![AI Cost Auditer Dashboard](docs/dashboard-preview.png)

---

## Zero-Ban-Risk Security Model

**AI Cost Auditer** never installs MITM certificates, never modifies client configs, and never intercepts OAuth/subscription traffic:

| Workflow | Audit Method | Ban Risk | Stored Data |
| :--- | :--- | :--- | :--- |
| **Claude Code** *(native + Windows WSL2)* | Read-only `~/.claude/projects/**/*.jsonl` | **0%** (passive read) | Token counts, model, project basename, timestamp |
| **OpenAI Codex** *(live + compressed archives)* | Read-only `~/.codex/sessions/**/*.jsonl` + `.jsonl.zst` / `.jsonl.gz` | **0%** (passive read) | Token counts, model, project basename, timestamp |
| **Antigravity** | Read-only `~/.gemini/antigravity/brain/*/transcript.jsonl` | **0%** (passive read) | Token counts, model, session UUID, timestamp |
| **Custom BYOK Scripts** *(optional)* | Transparent local proxy (`ai-audit proxy`) | Safe for `OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL` | Token counts, model, latency ms *(never keys/prompts)* |

- **Append-Only Permanent Ledger**: Incremental `(mtime_ns, file_size)` file checkpointing ingests new logs in milliseconds and **never deletes historical rows** even after clients rotate or prune old logs — built to retain **1–5+ years** of usage history.
- **Privacy by design**: Prompt text, source code, and API credentials are never written to the SQLite WAL ledger (`AI_COST_AUDITER_DB` or `~/.ai-cost-auditer/ledger.db`) or exported archives.

---

## Architecture

```mermaid
flowchart LR
    CC["Claude Code Logs (Windows & WSL2)"] --> COL["Incremental Collectors (.jsonl / .zst / .gz)"]
    CX["OpenAI Codex Sessions & Zstd Archives"] --> COL
    AG["Antigravity Brain Transcripts"] --> COL
    BYOK["Custom Script (BYOK)"] --> PRX["Optional Metering Proxy"]
    COL --> WAL["Append-Only SQLite WAL Ledger (1-5+ Yr)"]
    PRX --> WAL
    WAL --> ENG["2026 Pricing & Long-Context Tier Engine"]
    ENG --> CLI["CLI (scan / archive / sessions)"]
    ENG --> UI["Offline Dashboard (Day/Month + Recent Calls)"]
```

---

## 2-Second Tryout (`--demo` Sandbox)

Explore the full multi-year telemetry dashboard safely (never touches your real local files):

```bash
pip install -e ".[zstd]"
ai-audit ui --demo
```

Or archive and inspect your real machine in read-only mode:

```bash
# Permanently archive earliest recoverable logs + export CSV/JSON/Markdown
ai-audit archive --export-dir ./my-ai-archive

# Scan full multi-year ledger across Claude Code (incl. WSL2), Codex & Antigravity
ai-audit scan --days 0

# Launch the bilingual (EN / 中文) local web dashboard (auto-rescans on load)
ai-audit ui --budget 5.00
```

*(Set `AI_COST_AUDITER_DB=D:\AI工作区\ai-cost-auditer\ledger.db` to store your permanent ledger outside `C:`.)*

---

## What's Inside v0.2.0

1. **Compressed Historical Recovery (`.jsonl.zst` & `.jsonl.gz`)**:
   - Recovers older OpenAI Codex sessions compressed to `.jsonl.zst` alongside live `.jsonl` files (install `pip install -e ".[zstd]"` on Python < 3.14).
2. **2026 Official Pricing & Long-Context Tier Cliffs**:
   - **Claude 5.5** (`Opus 5.5`, `Sonnet 5.5`, `Haiku 5.5 >100K`), **OpenAI GPT-5/6** (`>272K` input cliff), **Gemini Pro/4** (`$0.125` 90%-off cache read, `>200K` tier cliff), plus transparent per-model rate labels right on the dashboard.
3. **Multi-Year Windows & Live Activity**:
   - **`7D / 30D / 90D / 1Y / 3Y / All`** windows, **`By Day / By Month`** trend charts, **Permanent WAL Ledger** retention bar, and **`Recent Calls` / `Recent Sessions` / `Top Expensive`** tabs formatted in local time.

---

## Optional BYOK Metering Proxy

For custom scripts using pay-as-you-go API keys (`OPENAI_BASE_URL` / `ANTHROPIC_BASE_URL`):

```bash
ai-audit proxy --port 8787 --upstream https://api.openai.com --project my-agent-app
```

---

## Custom Model Pricing

Override built-in USD-per-1M-token rates anytime via `~/.ai-cost-auditer/pricing.json`:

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
pip install -e ".[dev,zstd]"
ruff check src tests
pytest -v
```

## License

[MIT](LICENSE)
