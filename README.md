<div align="center">

# PaperBase

### PaperBase — 为 AI4S 构建可持续积累的科研文献知识基础设施。

*Build persistent scientific knowledge infrastructure for the AI4S era.*

<p>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+"></a>
  <a href="https://github.com/astral-sh/uv"><img src="https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?style=flat-square&logo=uv&logoColor=white" alt="uv"></a>
  <a href="https://www.sqlite.org/fts5.html"><img src="https://img.shields.io/badge/Retrieval-SQLite%20FTS5%20%2B%20Graphify-0F766E?style=flat-square" alt="SQLite FTS5 + Graphify"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B?style=flat-square" alt="MIT License"></a>
</p>

<p>
  <strong>简体中文</strong> · <a href="README_EN.md">English</a>
</p>

<p>
  <a href="#为什么选择-paperbase">为什么选择 PaperBase</a> ·
  <a href="#核心架构">核心架构</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#常用命令">常用命令</a> ·
  <a href="#ai-agent-集成">AI Agent 集成</a> ·
  <a href="#文档导航">文档导航</a> ·
  <a href="#常见问题与排查">FAQ</a>
</p>

</div>

---

## 为什么选择 PaperBase

传统文献管理工具（Zotero、Mendeley）擅长管理 PDF 附件、阅读标注和插入引文，但它们保存的是离散文件与浅层元数据，**无法让科研文献直接沉淀为可检索、可关联、可被 AI Agent 持续复用的知识资产**。

**PaperBase** 定位为面向 AI4S（AI for Science）的**学术论文知识库基础设施**——把论文转化为结构化、可追溯、可重建的知识网络：

- **单一真相源（Canonical Markdown）**：每篇论文落盘为规范化 Markdown（`library/papers/p_<storage_id>.md`）与状态溯源记录（`manifest.json`），所有索引与图谱均可无损重建。
- **双轨检索（关键词 + 语义图谱）**：`SQLite FTS5` 负责毫秒级全文定位与元数据过滤，`Graphify` 负责概念关联、方法演进与文献脉络发现。
- **幂等且可追溯的流水线**：基于 SHA256 内容寻址去重与双主态状态机（`NORMALIZED → READY`），支持中断恢复、增量图谱更新与 Pydantic 严格 Schema 校验。
- **Agent 原生与工具解耦**：提供 CLI 与全局 `/paperbase` Skill（适配 Codex / Claude Code），同时保持核心入库与全文检索零 LLM 依赖。

### 与 Zotero 如何配合？

| 维度 | Zotero | PaperBase |
| :--- | :--- | :--- |
| **核心定位** | 文献管理器（收集、阅读、标注、引文） | 科研知识基础设施（结构化沉淀、深度检索、图谱推理） |
| **擅长场景** | 下载管理 PDF、阅读做笔记、Word/LaTeX 插入引用 | 跨百篇论文追溯方法演进、概念关联分析、为 AI Agent 提供可靠语料 |
| **推荐协同方式** | **上游入口**：在 Zotero 整理文献并下载 PDF 附件 | **下游沉淀**：通过 `--zotero-key` / `--zotero-recent` 导入并建库建图 |

> [!TIP]
> **5 秒选型**：只需日常管理文献与写论文插引用，用 **Zotero**；需要跨文献做知识抽取、语义图谱与 AI Agent 协同研究，将 Zotero 文献导入 **PaperBase** 是最佳实践。

---

## 核心架构

### 数据流全景

```mermaid
flowchart LR
    S["论文来源：Zotero / 本地 PDF / DOI / arXiv"] --> P["解析与规范化：本地解析 / OXR 远程解析"]
    P --> C["唯一真相源：Canonical Markdown + manifest.json"]
    C --> R["SQLite Registry + FTS5：元数据与全文检索"]
    C --> G["Graphify 知识图谱：概念关联与主题网络"]
    R --> U["CLI 与 /paperbase Agent Skill：双轨自动路由"]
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
> **真相源与本地隐私边界**
> - `library/papers/p_<storage_id>.md` 是论文内容的唯一真相源，同名目录 `library/papers/p_<storage_id>/manifest.json` 记录状态与溯源；`registry/`、`index/`、`graph/`、`chunks.jsonl` 与 `references.jsonl` 均为本地派生数据，可随时重建。
> - 真实论文、源 PDF、manifest、Registry 与图谱产物默认被 `.gitignore` 排除，仅保留在本地，不进入 Git 历史；`library/papers/.graphifyignore` 通过 `!p_*.md` 重新纳入本地 Canonical 供 Graphify 扫描，两者互不冲突。

### 简化状态机

论文生命周期收敛为两个主状态，避免冗余中间态带来的维护复杂度：

```mermaid
flowchart LR
    N["NORMALIZED · 已规范化入库"] --> R["READY · 已建图可语义查询"]

    classDef norm fill:#EEF2FF,stroke:#4F46E5,color:#1E1B4B
    classDef ready fill:#ECFDF5,stroke:#059669,color:#064E3B

    class N norm
    class R ready
```

| 状态 | 类型 | 含义 | 触发方式 / 处理说明 |
| :--- | :--- | :--- | :--- |
| `NORMALIZED` | 主流程 | 已完成摄入、规范化并刷新本地 FTS5 索引 | `paperbase ingest` |
| `READY` | 主流程 | 已纳入 Graphify 知识图谱，支持语义与关系查询 | Agent `preflight → /graphify → adopt` 或 `graph update` |
| `NEEDS_REVIEW` | 异常态 | 质量门拦截（如正文不足、元数据缺失） | 人工核查修复后继续 |
| `BLOCKED` | 异常态 | 处理受阻（如加密 PDF、解析阻塞），自动排除出图谱 | 排查原因并修复后重试 |
| `FAILED_RETRYABLE` / `FAILED_PERMANENT` | 异常态 | 临时网络失败（可重试）或永久失败（如无效 DOI） | 视原因重试或更换来源 |

### 为什么需要双轨检索？

| 维度 | SQLite FTS5 + Registry（快速定位） | Graphify 知识图谱（关系发现） |
| :--- | :--- | :--- |
| **典型问题** | “找出 2020 年后提到 `bathymetric SLAM` 的论文” | “与某篇论文共享核心概念或方法脉络的文献有哪些？” |
| **检索对象** | 标题、摘要、全文倒排索引 + 结构化元数据 | 跨论文概念实体、主题社区与关系路径 |
| **核心优势** | `O(log N)` 毫秒级响应，支持布尔查询与多维过滤 | 发现跨论文隐含关联，支撑文献综述与领域全景视角 |
| **本地产物** | `index/fts.db` + `registry/papers.db` | `graph/graph.json` |

---

## 快速开始

### 1. 环境准备与安装

**基础要求**：Python 3.11+、Git、[uv](https://github.com/astral-sh/uv)（推荐包管理器）。

```bash
# 克隆仓库并安装项目依赖
git clone https://github.com/Chi-hong22/PaperBase.git
cd PaperBase
uv sync

# 安装外部工具（独立管理，不污染项目依赖）
uv tool install graphifyy            # 知识图谱构建（图谱功能必需）
uv tool install zotero-mcp-server    # Zotero 集成（推荐首选导入方式）

# 可选：通过 DOI / arXiv / URL 在线抓取论文
uv tool install git+https://github.com/Dictation354/paper-fetch-skill.git

# 推荐：设置知识库路径，方便在任意目录调用
# Linux / macOS:
export PAPERBASE_LIBRARY="/path/to/PaperBase"
# Windows PowerShell:
$env:PAPERBASE_LIBRARY = "C:\path\to\PaperBase"

# 检查环境健康状态与 Graphify 运行时
uv run paperbase doctor
uv run paperbase graph runtime
```

<details>
<summary>展开：安装前检查命令、uv 安装方式与 pip 备选方案</summary>

**快速安装 uv：**

```bash
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows PowerShell
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**安装前环境检查（Python ≥ 3.11、Git、可用磁盘 ≥ 2GB）：**

```bash
# Linux / macOS
python3 --version && git --version && df -h . | grep -v Filesystem

# Windows PowerShell
python --version; git --version; Get-PSDrive -Name (Get-Location).Drive.Name | Select-Object Free
```

**使用 pip 作为备选：**

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e .
```

</details>

> [!NOTE]
> **Graphify 多环境来源选择**：`paperbase graph runtime` 默认采用 `auto`（本地安装优先，再使用已有 `uv` 工具）。如需显式指定来源，**全局选项必须放在子命令之前**，例如：
> `uv run paperbase --graphify-source uv graph runtime` 或 `uv run paperbase --graphify-source local --graphify-python "C:\path\to\python.exe" graph runtime`。
> 也可通过本机环境变量 `PAPERBASE_GRAPHIFY_SOURCE`、`PAPERBASE_GRAPHIFY_PYTHON` / `PAPERBASE_GRAPHIFY_COMMAND` 配置。详见 [安装指南](docs/installation.md#先检查已有安装再选择来源) 与 [Graphify 故障排查](docs/troubleshooting/graphify-issues.md#选择-graphify-安装来源)。

### 2. 三步跑通你的第一篇论文

```bash
# Step 1：导入论文（首选从本地运行中的 Zotero 导入，也支持本地 PDF / arXiv / DOI）
uv run paperbase ingest --zotero-key <ITEM_KEY>
# 或备选方式：
uv run paperbase ingest --file paper.pdf
uv run paperbase ingest "arxiv:1706.03762"

# Step 2：查看入库状态并进行全文检索（入库后即可立即检索，无需 LLM）
uv run paperbase status
uv run paperbase search "attention mechanism" --limit 10

# Step 3：更新知识图谱（Agent 推荐路径，零本地 API 密钥配置）
uv run paperbase graph preflight
# 在支持 Graphify skill 的 Agent 中，于 library/papers 目录下运行：/graphify . --update --no-viz
uv run paperbase graph adopt
```

---

## 常用命令

### 论文摄入（Ingest）

```bash
# 1. Zotero 导入（首选：自动复用 Zotero 附件与去重）
uv run paperbase ingest --zotero-key <ITEM_KEY>
uv run paperbase ingest --zotero-recent 10

# 2. 本地 PDF 导入（推荐用于付费墙论文，完整保留正文与图表）
uv run paperbase ingest --file paper.pdf
# 可选：按需使用 OXR 远程文档解析（无需本机 GPU，会上传整份 PDF 至已配置服务链）
uv run paperbase ingest --file paper.pdf --pdf-parser remote

# 3. 在线标识符导入（需安装 paper-fetch-skill，仅开放获取论文可取全文）
uv run paperbase ingest "doi:10.1038/s41586-026-10265-5"
uv run paperbase ingest "arxiv:2301.07041"

# 4. 批量摄入（支持混合本地路径、DOI、arXiv 与 URL）
uv run paperbase ingest --batch papers.txt

# 5. 仅跳过图谱交接（仍正常刷新本地 FTS5 全文索引）
uv run paperbase ingest --file paper.pdf --no-graph
```

> [!NOTE]
> 默认 `paperbase ingest` 只输出 Agent 建图交接提示，**不会隐式调用本地 LLM**；如需在无 Agent 的命令行环境下由本地 LLM 直接建图，请显式传入 `--headless-graph`。远程解析配置见 [远程文档解析说明](docs/remote-document-parsing.md)。

### 检索、图谱查询与维护

```bash
# 全文检索与多维过滤（状态 / 年份 / 作者 / 指定论文）
uv run paperbase search "transformer architecture" --limit 20
uv run paperbase search "SLAM" --year-min 2020 --year-max 2024 --state ready
uv run paperbase search "threshold" --paper-id "doi:10.1109/tro.2008.2004520"
uv run paperbase search "navigation" --author "Smith"

# 知识图谱参数化查询（推荐 depth=2，通过共享概念发现相关论文）
uv run paperbase query related "doi:10.48550/arXiv.1706.03762" --depth 2
uv run paperbase query topic "bathymetric SLAM"

# 状态查看与图谱维护
uv run paperbase status
uv run paperbase status --state normalized
uv run paperbase graph status
uv run paperbase graph update --incremental   # 手动 Headless 本地 LLM 备用路径
uv run paperbase graph update --force         # 强制全量重建图谱

# 删除论文（支持 Paper ID、Storage ID p_xxx 及未入库残留目录；同步清理 FTS 与孤立 PDF）
uv run paperbase remove "<PAPER_ID_OR_STORAGE_ID>"
uv run paperbase remove "<PAPER_ID_OR_STORAGE_ID>" --interactive

# 索引同步、重建与环境自检
uv run paperbase sync --dry-run
uv run paperbase sync
uv run paperbase index
uv run paperbase doctor
uv run paperbase config show
```

<details>
<summary>展开：Headless 模式的 LLM 配置说明（仅手动执行 <code>graph update</code> 或 <code>--headless-graph</code> 时需要）</summary>

PaperBase 的核心能力（摄入、规范化、SQLite FTS5 检索）以及 **Agent 推荐建图路径**均不依赖本地 LLM API 配置。只有手动运行 headless `paperbase graph update` 时，才需要为 Graphify 提供 LLM 凭据。

**方式 1：系统环境变量（推荐，优先级最高）**

```bash
# Linux / macOS
export OPENAI_API_KEY="sk-..."
export OPENAI_BASE_URL="https://api.openai.com/v1"  # 可选
export OPENAI_MODEL="gpt-4o-mini"                   # 可选

# Windows PowerShell
$env:OPENAI_API_KEY = "sk-..."
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:OPENAI_MODEL = "gpt-4o-mini"
```

**方式 2：`config/paperbase.yaml`（持久化配置，支持环境变量占位符）**

```yaml
llm:
  api_key: ${PAPERBASE_LLM_API_KEY}
  base_url: ${PAPERBASE_LLM_BASE_URL}
  model: ${PAPERBASE_LLM_MODEL}
```

运行时 PaperBase 会自动将 `llm.*` 映射为 Graphify 识别的 `OPENAI_*` 环境变量（优先级：系统环境变量 `OPENAI_*` > `config/paperbase.yaml`）。配置后运行 `uv run paperbase doctor` 验证，详见 [Graphify 集成指南](docs/guides/graphify-integration-guide.md) 与 [`.env.example`](.env.example)。

</details>

---

## AI Agent 集成

PaperBase 内置全局 `/paperbase` Skill（兼容 **Codex** 与 **Claude Code**），自动定位知识库并智能路由**结构化查询（Registry）**与**语义查询（Graphify）**：

```bash
# Linux / macOS
./skills/paperbase/install.sh

# Windows PowerShell（默认安装到 Codex，可选 claude / both）
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1 -Agent claude
powershell -ExecutionPolicy Bypass -File .\skills\paperbase\install.ps1 -Agent both
```

安装后即可在任意 AI Agent 会话中使用自然语言或结构化语法交互：

```text
/paperbase ingest --zotero-recent 5     # 导入 Zotero 最近论文
/paperbase doi:10.1038/nature12373      # 自动路由至 Registry 精确查询
/paperbase state:ready                  # 列出已入图谱的可用论文
/paperbase 总结水下测深 SLAM 的核心方法脉络  # 自动路由至 Graphify 语义检索
```

详见 [skills/paperbase/README.md](skills/paperbase/README.md) 与 [AGENTS.md](AGENTS.md)。

---

## 仓库结构

```text
PaperBase/
├── src/paperbase/              # Python 核心包（core / schemas / adapters / cli / utils）
├── config/
│   └── paperbase.yaml          # 主配置文件（路径、适配器、图谱与可选 LLM 配置）
├── library/                    # 知识库主体（真实论文仅留本地，不入 Git）
│   ├── sources/pdf/            # SHA256 内容寻址 PDF 缓存池（去重共享）
│   ├── papers/
│   │   ├── .graphifyignore     # 重新纳入本地 p_*.md 并精确排除 BLOCKED 文件
│   │   ├── p_<storage_id>.md   # Canonical Markdown（唯一内容真相源）
│   │   └── p_<storage_id>/     # 单篇论文伴生目录
│   │       ├── manifest.json   # 状态机、元数据与溯源记录
│   │       ├── source/         # 原始 PDF 副本
│   │       ├── assets/         # 相对路径图表资产（./assets/...）
│   │       ├── chunks.jsonl    # 检索分块（派生）
│   │       └── references.jsonl# 结构化引用（派生）
│   ├── audits-stash/           # 删除论文时暂存的视觉审计缓存（重摄入可复用）
│   ├── collections/            # 用户集合（规划中）
│   └── notes/                  # 用户笔记（规划中）
├── registry/papers.db          # SQLite 元数据索引（派生，可重建）
├── index/fts.db                # SQLite FTS5 全文检索索引（派生，可重建）
├── graph/                      # Graphify 正式图谱产物（派生，可重建）
├── skills/paperbase/           # 全局 AI Agent Skill（Codex / Claude Code）
├── docs/                       # 架构、集成、使用与故障排查专题文档
└── tests/                      # 单元与集成测试套件
```

<details>
<summary>展开：<code>config/paperbase.yaml</code> 核心配置参考</summary>

```yaml
project:
  name: "PaperBase"
  version: "0.1.0"

paths:
  library: "library"
  registry: "registry"
  graph: "graph"

adapters:
  paper_fetch:
    enabled: true
  zotero:
    enabled: true
    local_mode: true
  scansci:
    enabled: false
    scihub_enabled: false          # 严禁通过自动化流程绕过付费墙
    require_authorized_access: true

graphify:
  auto_update: true
  ignore_patterns:
    - "sources/"
    - "registry/"
```

</details>

---

## 文档导航

| 主题 | 文档链接 | 内容概览 |
| :--- | :--- | :--- |
| **安装与运行时** | [docs/installation.md](docs/installation.md) | 完整安装步骤、环境变量与 Graphify 多来源选择 |
| **Zotero 集成** | [docs/integrations/zotero.md](docs/integrations/zotero.md) | 本地模式配置、附件读取与批量导入指南 |
| **远程 PDF 解析** | [docs/remote-document-parsing.md](docs/remote-document-parsing.md) | OXR 服务链配置、顺延策略与显式触发方式 |
| **全文检索指南** | [docs/usage/search.md](docs/usage/search.md) | FTS5 布尔查询、过滤参数与最佳实践 |
| **图谱更新策略** | [docs/graph-update-strategy.md](docs/graph-update-strategy.md) | Agent-first 建图协议、扫描根约定与增量更新 |
| **Graphify 集成** | [docs/guides/graphify-integration-guide.md](docs/guides/graphify-integration-guide.md) | Graphify 技术集成细节与 Headless LLM 配置 |
| **存储布局与校验** | [docs/architecture/storage-layout.md](docs/architecture/storage-layout.md) · [docs/schemas/validation-rules.md](docs/schemas/validation-rules.md) | 目录契约、文件格式、Schema 校验规则 |
| **故障排查** | [Graphify 问题](docs/troubleshooting/graphify-issues.md) · [LLM 配置](docs/troubleshooting/llm-config-issues.md) · [在线抓取局限](docs/troubleshooting/online-fetch-limitations.md) | 常见报错诊断顺序与修复方案 |
| **Agent 协作契约** | [AGENTS.md](AGENTS.md) · [CLAUDE.md](CLAUDE.md) | 不可违反的架构不变量与 Agent 工作规范 |

---

## 常见问题与排查

<details>
<summary><strong>Q1：不使用 Graphify（或不配 LLM），能用 PaperBase 吗？</strong></summary>

可以。论文摄入、Canonical Markdown 转换、Schema 校验和 `SQLite FTS5` 全文检索完全不依赖 Graphify 或 LLM。若使用支持 Graphify Skill 的 AI Agent，采用 `preflight → /graphify . --update --no-viz → adopt` 也不需要单独配置本地 LLM API Key；只有离线 Headless 建图时才需要配置本地 LLM。

</details>

<details>
<summary><strong>Q2：在线抓取（DOI/arXiv）为什么只拿到了摘要没有全文？</strong></summary>

受出版商付费墙限制，IEEE、Elsevier、SAGE 等非开放获取论文无法通过在线抓取获得全文，PaperBase 也严格禁止自动化绕过付费墙（`scihub_enabled: false`）。推荐先通过机构权限在 **Zotero** 中保存 PDF 附件，再使用 `paperbase ingest --zotero-key` 或 `--file paper.pdf` 导入完整全文。详见 [在线获取论文的局限性](docs/troubleshooting/online-fetch-limitations.md)。

</details>

<details>
<summary><strong>Q3：PDF 转换结果为空或论文卡在 <code>BLOCKED</code> / <code>NEEDS_REVIEW</code> 怎么办？</strong></summary>

1. 运行 `uv run paperbase status <paper_id>` 查看状态与 `library/papers/p_<storage_id>/manifest.json` 中的错误记录。
2. 若为扫描版 PDF，可尝试 `--pdf-parser remote`（配置 OXR 后）或先经 OCR 预处理；若为加密 PDF，请先解除限制后重新导入。
3. 修复正文或更换来源后，重新运行 `paperbase ingest` 或更新状态继续推进。

</details>

<details>
<summary><strong>Q4：Registry 或 FTS 索引与本地文件不同步怎么办？</strong></summary>

```bash
# 查看并清理孤立的 Registry 记录
uv run paperbase sync --dry-run
uv run paperbase sync

# 重建本地 FTS5 全文索引
uv run paperbase index
```

</details>

<details>
<summary><strong>Q5：Graphify 建图没扫描到论文，或速度太慢？</strong></summary>

- 先按顺序运行 `uv run paperbase graph runtime`、`uv run paperbase graph preflight` 与 `uv run paperbase doctor` 检查扫描根与 `.graphifyignore`。
- 务必在 `library/papers` 目录下执行增量建图（`/graphify . --update --no-viz` 或 `paperbase graph update --incremental`），避免全量重跑。详见 [Graphify 故障排查指南](docs/troubleshooting/graphify-issues.md)。

</details>

---

## 开发与贡献

欢迎提交 Issue 与 Pull Request！提交前请确保本地测试与代码风格检查全部通过：

```bash
# 运行完整测试套件
uv run pytest

# 运行代码规范检查与自动修复
uv run ruff check src/
uv run ruff check --fix src/
```

---

## 许可与致谢

本项目基于 [MIT License](LICENSE) 开源。

感谢以下优秀开源项目为 PaperBase 提供底层支撑与生态能力：
[uv](https://github.com/astral-sh/uv) · [Pydantic](https://docs.pydantic.dev/) · [PyMuPDF](https://pymupdf.readthedocs.io/) · [markitdown](https://github.com/microsoft/markitdown) · [Graphify](https://github.com/Graphify-Labs/graphify) · [Zotero](https://www.zotero.org/) · [Zotero MCP](https://github.com/54yyyu/zotero-mcp) · [paper-fetch-skill](https://github.com/Dictation354/paper-fetch-skill) · [Ruff](https://github.com/astral-sh/ruff) · [pytest](https://docs.pytest.org/)

---

<div align="center">

Made with ❤️ by researchers, for researchers.

</div>
