<div align="center">

# PaperBase

### Build persistent scientific knowledge infrastructure for the AI4S era.

*PaperBase — 为 AI4S 构建可持续积累的科研文献知识基础设施。*

<p>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="https://github.com/astral-sh/uv"><img src="https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="uv"></a>
  <a href="https://www.sqlite.org/fts5.html"><img src="https://img.shields.io/badge/Retrieval-SQLite%20FTS5%20%2B%20Graphify-0F766E?style=flat-square" alt="SQLite FTS5 + Graphify"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B?style=flat-square" alt="MIT License"></a>
</p>

<p>
  <a href="README.md">简体中文</a> · <strong>English</strong>
</p>

<p>
  <a href="#why-paperbase">Why PaperBase</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#common-commands">Commands</a> ·
  <a href="#ai-agent-integration">AI Agent</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="#faq--troubleshooting">FAQ</a>
</p>

</div>

---

## Why PaperBase

Traditional reference managers (Zotero, Mendeley) excel at organizing PDFs, taking reading notes, and inserting citations—but they leave research literature trapped in isolated files and shallow metadata, **unable to compound into machine-readable, graph-connected knowledge assets for AI agents and long-term research**.

**PaperBase** is a **scientific literature knowledge base infrastructure** built for the AI4S (AI for Science) era, turning academic papers into structured, traceable, and rebuildable knowledge networks:

- **Canonical Markdown as Single Source of Truth**: Every paper is stored as a normalized Markdown file (`library/papers/p_<storage_id>.md`) paired with a state/provenance manifest (`manifest.json`). All indexes and knowledge graphs are rebuildable projections.
- **Dual-Track Retrieval**: `SQLite FTS5` + Registry deliver fast full-text and metadata filtering, while `Graphify` powers cross-paper concept discovery, topic exploration, and methodological lineage queries.
- **Idempotent & Traceable Pipeline**: Content-addressed SHA256 PDF deduplication, a two-state lifecycle (`NORMALIZED → READY`), incremental graph updates, and strict Pydantic schema validation.
- **Agent-Native & Decoupled**: Ships with a clean CLI and a global `/paperbase` skill (for Codex and Claude Code), while keeping ingestion and full-text search completely free of LLM dependencies.

### How It Complements Zotero

| Dimension | Zotero | PaperBase |
| :--- | :--- | :--- |
| **Role** | Reference manager (collect, read, annotate, cite) | Knowledge infrastructure (normalize, index, graph, reason) |
| **Best For** | Managing PDF attachments, reading, Word/LaTeX citations | Tracing method evolution across 100+ papers, semantic graph queries, AI agent corpora |
| **Recommended Workflow** | **Upstream**: Collect papers & download PDFs in Zotero | **Downstream**: Import via `--zotero-key` / `--zotero-recent` to build a searchable knowledge graph |

> [!TIP]
> **5-Second Rule**: If you only need reference management and citations, use **Zotero**. When you need structured literature extraction, semantic graphs, and AI agent research workflows, pair **Zotero → PaperBase**.

---

## Architecture

### Data Flow Overview

```mermaid
flowchart LR
    S["Sources: Zotero / Local PDF / DOI / arXiv"] --> P["Parse & Normalize: Local or OXR Remote"]
    P --> C["Single Source of Truth: Canonical Markdown + manifest.json"]
    C --> R["SQLite Registry + FTS5: Metadata & Full-Text Search"]
    C --> G["Graphify Knowledge Graph: Concepts & Topic Networks"]
    R --> U["CLI & /paperbase Agent Skill: Dual-Track Routing"]
    G --> U

    classDef source fill:#EEF2FF,stroke:#4F46E5,color:#1E1B4B
    classDef truth fill:#ECFDF5,stroke:#059669,color:#064E3B
    classDef index fill:#F0FDFA,stroke:#0D9488,color:#134E4A
    classDef entry fill:#FFFBEB,stroke:#D97706,color:#78350F

    class S,P source
    class C truth
    class R,G index
    class U entry
```

> [!IMPORTANT]
> **Source of Truth & Privacy Boundary**
> - `library/papers/p_<storage_id>.md` is the sole content source of truth, and `library/papers/p_<storage_id>/manifest.json` records state and provenance. `registry/`, `index/`, `graph/`, `chunks.jsonl`, and `references.jsonl` are local derived artifacts that can always be rebuilt.
> - Real papers, source PDFs, manifests, registry databases, and graph outputs are gitignored and stay strictly local. `library/papers/.graphifyignore` re-includes local `p_*.md` files (`!p_*.md`) for Graphify without risking corpus leakage into Git.

### Simplified State Machine

```mermaid
flowchart LR
    N["NORMALIZED · Ingested & Normalized"] --> R["READY · Indexed in Knowledge Graph"]

    classDef norm fill:#EEF2FF,stroke:#4F46E5,color:#1E1B4B
    classDef ready fill:#ECFDF5,stroke:#059669,color:#064E3B

    class N norm
    class R ready
```

| State | Kind | Meaning | Trigger / Handling |
| :--- | :--- | :--- | :--- |
| `NORMALIZED` | Main | Paper ingested, normalized, and indexed in local FTS5 | `paperbase ingest` |
| `READY` | Main | Paper indexed in Graphify and ready for semantic queries | Agent `preflight → /graphify → adopt` or `graph update` |
| `NEEDS_REVIEW` | Exception | Blocked by quality gates (e.g., thin body or missing metadata) | Review and repair before promoting |
| `BLOCKED` | Exception | Processing blocked (e.g., encrypted PDF); excluded from graph | Resolve root cause and retry |
| `FAILED_RETRYABLE` / `FAILED_PERMANENT` | Exception | Transient network error or permanent failure (e.g., invalid DOI) | Retry or switch input source |

### Dual-Track Retrieval: FTS5 vs. Graphify

| Dimension | SQLite FTS5 + Registry (Fast Locating) | Graphify Knowledge Graph (Relationship Discovery) |
| :--- | :--- | :--- |
| **Example Query** | "Papers since 2020 mentioning `bathymetric SLAM`" | "Which papers share core methods or concepts with this paper?" |
| **Indexed Data** | Full-text inverted index + structured metadata | Cross-paper concepts, topic communities, and relation paths |
| **Strength** | `O(log N)` lookup, Boolean queries, multi-field filters | Uncovers implicit connections for literature surveys & synthesis |
| **Local Artifacts** | `index/fts.db` + `registry/papers.db` | `graph/graph.json` |

---

## Quick Start

### 1. Prerequisites & Installation

**Requirements**: Python 3.11+, Git, and [uv](https://github.com/astral-sh/uv) (recommended).

```bash
# Clone the repository and install dependencies
git clone https://github.com/Chi-hong22/PaperBase.git
cd PaperBase
uv sync

# Install standalone external tools (kept outside project dependencies)
uv tool install graphifyy            # Knowledge graph builder (required for graph features)
uv tool install zotero-mcp-server    # Zotero integration (recommended primary source)

# Optional: online fetching via DOI / arXiv / URL
uv tool install git+https://github.com/Dictation354/paper-fetch-skill.git

# Recommended: set PAPERBASE_LIBRARY so PaperBase works from any directory
# Linux / macOS:
export PAPERBASE_LIBRARY="/path/to/PaperBase"
# Windows PowerShell:
$env:PAPERBASE_LIBRARY = "C:\path\to\PaperBase"

# Verify environment & Graphify runtime
uv run paperbase doctor
uv run paperbase graph runtime
```

<details>
<summary>Expand: Installing uv & pip fallback</summary>

**Install uv:**

```bash
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows PowerShell
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Fallback with pip:**

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e .
```

</details>

> [!NOTE]
> **Selecting a Graphify runtime**: `paperbase graph runtime` defaults to `auto` (verified local installation first, then existing `uv` tool). Place global options **before** the subcommand, e.g. `uv run paperbase --graphify-source uv graph runtime` or `uv run paperbase --graphify-source local --graphify-python 'C:\path\to\python.exe' graph runtime`. You can also set `PAPERBASE_GRAPHIFY_SOURCE`, `PAPERBASE_GRAPHIFY_PYTHON`, or `PAPERBASE_GRAPHIFY_COMMAND`. See the [installation guide](docs/installation.md#先检查已有安装再选择来源) and [Graphify troubleshooting](docs/troubleshooting/graphify-issues.md#选择-graphify-安装来源).

### 2. Ingest, Search, and Graph in 3 Steps

```bash
# Step 1: Ingest a paper (Zotero recommended; local PDF / arXiv / DOI also supported)
uv run paperbase ingest --zotero-key <ITEM_KEY>
# Alternatives:
uv run paperbase ingest --file paper.pdf
uv run paperbase ingest "arxiv:1706.03762"

# Step 2: Inspect status and run full-text search (available immediately, no LLM needed)
uv run paperbase status
uv run paperbase search "attention mechanism" --limit 10

# Step 3: Update the knowledge graph (recommended Agent-first workflow)
uv run paperbase graph preflight
# In a Graphify-enabled agent, from library/papers/: /graphify . --update --no-viz
uv run paperbase graph adopt
```

---

## Common Commands

### Ingest Papers

```bash
# 1. From Zotero (primary workflow; reuses local PDF attachments & deduplication)
uv run paperbase ingest --zotero-key <ITEM_KEY>
uv run paperbase ingest --zotero-recent 10

# 2. From local PDF (recommended for paywalled papers; preserves full text & figures)
uv run paperbase ingest --file paper.pdf
# Optional: explicit OXR remote parsing (uploads full PDF to configured chain; no local GPU needed)
uv run paperbase ingest --file paper.pdf --pdf-parser remote

# 3. Online identifiers (requires paper-fetch-skill; full text available for open-access papers)
uv run paperbase ingest "doi:10.1038/s41586-026-10265-5"
uv run paperbase ingest "arxiv:2301.07041"

# 4. Batch ingestion (supports mixed local paths, DOIs, arXiv IDs, and URLs)
uv run paperbase ingest --batch papers.txt

# 5. Skip graph handoff only (still refreshes local FTS5 full-text index)
uv run paperbase ingest --file paper.pdf --no-graph
```

> [!NOTE]
> By default, `paperbase ingest` outputs an Agent graph handoff and **never implicitly invokes a local LLM**. Pass `--headless-graph` explicitly if you want ingestion to run local-LLM graph updates directly. See [remote document parsing](docs/remote-document-parsing.md) for OXR setup and limits.

### Search, Query & Maintenance

```bash
# Full-text search with structured filters
uv run paperbase search "transformer architecture" --limit 20
uv run paperbase search "SLAM" --year-min 2020 --year-max 2024 --state ready
uv run paperbase search "threshold" --paper-id "doi:10.1109/tro.2008.2004520"
uv run paperbase search "navigation" --author "Smith"

# Knowledge graph queries (depth=2 recommended to discover papers via shared concepts)
uv run paperbase query related "doi:10.48550/arXiv.1706.03762" --depth 2
uv run paperbase query topic "bathymetric SLAM"

# Status & graph maintenance
uv run paperbase status
uv run paperbase status --state normalized
uv run paperbase graph status
uv run paperbase graph update --incremental   # Manual headless local-LLM fallback
uv run paperbase graph update --force         # Full graph rebuild

# Remove a paper (accepts Paper ID, Storage ID p_xxx, or orphaned residual dirs; cleans FTS & orphan PDFs)
uv run paperbase remove "<PAPER_ID_OR_STORAGE_ID>"
uv run paperbase remove "<PAPER_ID_OR_STORAGE_ID>" --interactive

# Sync, reindex, diagnostics & config
uv run paperbase sync --dry-run
uv run paperbase sync
uv run paperbase index
uv run paperbase doctor
uv run paperbase config show
```

<details>
<summary>Expand: Headless LLM Configuration (only required for manual <code>graph update</code> or <code>--headless-graph</code>)</summary>

Core PaperBase operations (ingestion, normalization, SQLite FTS5 search) and the **Agent-first graph workflow** do not require local LLM API keys. Only headless `paperbase graph update` reads local LLM settings.

**Option 1: Environment variables (recommended, highest priority)**

```bash
# Linux / macOS
export OPENAI_API_KEY="sk-..."
export OPENAI_BASE_URL="https://api.openai.com/v1"  # optional
export OPENAI_MODEL="gpt-4o-mini"                   # optional

# Windows PowerShell
$env:OPENAI_API_KEY = "sk-..."
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENAI_MODEL = "gpt-4o-mini"
```

**Option 2: `config/paperbase.yaml` (persistent, supports env var placeholders)**

```yaml
llm:
  api_key: ${PAPERBASE_LLM_API_KEY}
  base_url: ${PAPERBASE_LLM_BASE_URL}
  model: ${PAPERBASE_LLM_MODEL}
```

PaperBase maps `llm.*` to Graphify's `OPENAI_*` environment variables at runtime (precedence: system `OPENAI_*` > `config/paperbase.yaml`). Run `uv run paperbase doctor` to verify. See [Graphify integration guide](docs/guides/graphify-integration-guide.md) and [`.env.example`](.env.example).

</details>

---

## AI Agent Integration

PaperBase provides a global `/paperbase` skill for **Codex** and **Claude Code**, automatically resolving your workspace and routing between **structured queries (Registry)** and **semantic queries (Graphify)**:

```bash
# Linux / macOS
./skills/paperbase/install.sh

# Windows PowerShell (installs to Codex by default; supports claude / both)
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1 -Agent claude
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1 -Agent both
```

Usage inside an AI agent session:

```text
/paperbase ingest --zotero-recent 5          # Import recent Zotero entries
/paperbase doi:10.1038/nature12373           # Routed to Registry exact lookup
/paperbase state:ready                       # List graph-indexed papers
/paperbase trace bathymetric SLAM evolution  # Routed to Graphify semantic query
```

See [skills/paperbase/README.md](skills/paperbase/README.md) and [AGENTS.md](AGENTS.md) for details.

---

## Repository Structure

```text
PaperBase/
├── src/paperbase/              # Python package (core / schemas / adapters / cli / utils)
├── config/
│   └── paperbase.yaml          # Main configuration (paths, adapters, graphify, optional LLM)
├── library/                    # Knowledge base root (real papers stay local & gitignored)
│   ├── sources/pdf/            # SHA256 content-addressed PDF pool (deduplicated)
│   ├── papers/
│   │   ├── .graphifyignore     # Re-includes local p_*.md & excludes BLOCKED files
│   │   ├── p_<storage_id>.md   # Canonical Markdown (content source of truth)
│   │   └── p_<storage_id>/     # Per-paper companion directory
│   │       ├── manifest.json   # State machine, metadata & provenance
│   │       ├── source/         # Original PDF copy
│   │       ├── assets/         # Relative figure assets (./assets/...)
│   │       ├── chunks.jsonl    # Search chunks (derived)
│   │       └── references.jsonl# Structured citations (derived)
│   ├── audits-stash/           # Visual audit cache preserved on remove for re-ingest reuse
│   ├── collections/            # User collections (planned)
│   └── notes/                  # User notes (planned)
├── registry/papers.db          # SQLite metadata index (derived, rebuildable)
├── index/fts.db                # SQLite FTS5 full-text index (derived, rebuildable)
├── graph/                      # Published Graphify knowledge graph (derived, rebuildable)
├── skills/paperbase/           # Global AI Agent skill (Codex / Claude Code)
├── docs/                       # Architecture, integration, usage & troubleshooting docs
└── tests/                      # Unit & integration test suite
```

---

## Documentation

| Topic | Link | Overview |
| :--- | :--- | :--- |
| **Installation & Runtime** | [docs/installation.md](docs/installation.md) | Full setup, environment variables & Graphify source selection |
| **Zotero Integration** | [docs/integrations/zotero.md](docs/integrations/zotero.md) | Local mode setup, attachment ingestion & batch imports |
| **Remote PDF Parsing** | [docs/remote-document-parsing.md](docs/remote-document-parsing.md) | OXR provider chain, failover & explicit remote trigger |
| **Search Guide** | [docs/usage/search.md](docs/usage/search.md) | FTS5 Boolean queries, filters & search tips |
| **Graph Update Strategy** | [docs/graph-update-strategy.md](docs/graph-update-strategy.md) | Agent-first graph workflow, scan root & incremental updates |
| **Graphify Integration** | [docs/guides/graphify-integration-guide.md](docs/guides/graphify-integration-guide.md) | Technical integration details & headless LLM setup |
| **Storage & Validation** | [docs/architecture/storage-layout.md](docs/architecture/storage-layout.md) · [docs/schemas/validation-rules.md](docs/schemas/validation-rules.md) | Directory contracts, file formats & schema rules |
| **Troubleshooting** | [Graphify](docs/troubleshooting/graphify-issues.md) · [LLM Config](docs/troubleshooting/llm-config-issues.md) · [Online Fetch](docs/troubleshooting/online-fetch-limitations.md) | Diagnostic sequences & common fixes |
| **Agent Guidelines** | [AGENTS.md](AGENTS.md) · [CLAUDE.md](CLAUDE.md) | Architectural invariants & agent workflow contracts |

---

## FAQ & Troubleshooting

<details>
<summary><strong>Q1: Can I use PaperBase without Graphify or an LLM API key?</strong></summary>

Yes. Paper ingestion, Canonical Markdown normalization, schema validation, and `SQLite FTS5` full-text search work completely offline without Graphify or any LLM. When using an AI agent with the Graphify skill, the recommended `preflight → /graphify . --update --no-viz → adopt` workflow also requires no local LLM API configuration.

</details>

<details>
<summary><strong>Q2: Why did online fetching return only metadata/abstract instead of full text?</strong></summary>

Publisher paywalls (IEEE, Elsevier, SAGE, etc.) restrict automated full-text downloads, and PaperBase strictly prohibits automated paywall bypassing (`scihub_enabled: false`). Save authorized PDFs in **Zotero** and ingest via `--zotero-key` or `--file paper.pdf` for complete full-text coverage. See [online fetch limitations](docs/troubleshooting/online-fetch-limitations.md).

</details>

<details>
<summary><strong>Q3: What if PDF conversion is empty or a paper is stuck in <code>BLOCKED</code> / <code>NEEDS_REVIEW</code>?</strong></summary>

1. Run `uv run paperbase status <paper_id>` and inspect `library/papers/p_<storage_id>/manifest.json`.
2. For scanned PDFs, try `--pdf-parser remote` (with OXR configured) or preprocess with OCR; for encrypted PDFs, unlock before ingesting.
3. Once repaired, re-run `paperbase ingest` to resume the pipeline.

</details>

<details>
<summary><strong>Q4: How do I fix out-of-sync Registry or FTS indexes?</strong></summary>

```bash
uv run paperbase sync --dry-run
uv run paperbase sync
uv run paperbase index
```

</details>

---

## Development

```bash
# Run full test suite
uv run pytest

# Lint & auto-fix with Ruff
uv run ruff check src/
uv run ruff check --fix src/
```

Contributions via Issues and Pull Requests are welcome—please make sure `pytest` and `ruff check` pass before submitting.

---

## License & Acknowledgments

Released under the [MIT License](LICENSE).

Built with and integrated alongside:
[uv](https://github.com/astral-sh/uv) · [Pydantic](https://docs.pydantic.dev/) · [PyMuPDF](https://pymupdf.readthedocs.io/) · [markitdown](https://github.com/microsoft/markitdown) · [Graphify](https://github.com/Graphify-Labs/graphify) · [Zotero](https://www.zotero.org/) · [Zotero MCP](https://github.com/54yyyu/zotero-mcp) · [paper-fetch-skill](https://github.com/Dictation354/paper-fetch-skill) · [Ruff](https://github.com/astral-sh/ruff) · [pytest](https://docs.pytest.org/)

---

<div align="center">

Made with ❤️ by researchers, for researchers.

</div>
