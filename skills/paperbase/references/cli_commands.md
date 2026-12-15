# PaperBase CLI Commands Reference

Complete reference for all PaperBase CLI commands.

## Graphify Global Options

```powershell
paperbase graph runtime
paperbase --graphify-source uv graph update --incremental
paperbase --graphify-source local --graphify-python 'C:\path\to\python.exe' graph runtime
```

全局选项必须放在子命令前：`--graphify-source auto|local|uv` 选择来源，`--graphify-python` 或 `--graphify-command` 二选一指定本地目标。auto 本地优先再 uv，显式缺失时停止且不安装、不换源。

对应环境变量是 `PAPERBASE_GRAPHIFY_SOURCE`、`PAPERBASE_GRAPHIFY_PYTHON`、`PAPERBASE_GRAPHIFY_COMMAND`；命令行优先。不设置时自动选择；`graph runtime` 只检查，不持久化选择。需跨命令沿用时设置环境变量。外部 `/graphify` 的宿主仍需采用选中的 Python。完整用户步骤见项目 `docs/installation.md`。

## Core Commands

### ingest - 摄入论文

将学术论文转化为结构化知识。

```bash
paperbase ingest <identifier>           # 摄入单篇论文
paperbase ingest --file <path>          # 摄入本地 PDF
paperbase ingest --batch <file>         # 批量摄入
paperbase ingest <id> --no-graph        # 跳过本次索引和图谱后续处理
paperbase ingest <id> --headless-graph  # 显式使用本地 LLM 备用路径
```

**支持的输入格式**：
- DOI: `10.1038/nature12373`
- arXiv: `arxiv:1706.03762` 或 `1706.03762`
- PMID: `pmid:12345678`
- URL: `https://www.nature.com/articles/...`
- 本地 PDF: `/path/to/paper.pdf`
- 批量文件: `papers.txt`（每行一个标识符）

**功能**：
- 自动检测重复论文（基于 DOI 和标题）
- 防止重复摄入相同论文
- 支持单篇、本地文件、批量处理
- 默认完成 FTS 后输出 Agent 建图交接，不调用本地 LLM
- 语义 Agent 只编排和验收；2 篇及以上由至少 2 个 subagents 并行抽取，单篇也必须委派

**示例**：
```bash
# 在线摄入
paperbase ingest "doi:10.1038/nature12373"
paperbase ingest "arxiv:1706.03762"
paperbase ingest "https://www.nature.com/articles/..."

# 本地 PDF
paperbase ingest --file ~/Downloads/paper.pdf

# 批量摄入（默认交接给 Agent）
paperbase ingest --batch papers.txt
# Agent 继续：preflight → /graphify . --update --no-viz（在 library/papers 目录下运行）→ adopt

# 只有需要本地 LLM 降级时才显式启用
paperbase ingest --batch papers.txt --headless-graph
```

---

### graph - 图谱管理

构建和管理知识图谱。

```bash
paperbase graph preflight                # 建图前检查 Canonical 正文质量
paperbase graph preflight --force        # 检查全部论文
paperbase graph adopt                   # 接纳 Agent 已生成的 graphify-out
paperbase graph adopt --force           # 接纳 Agent 全量图谱
paperbase graph update                  # 手动 headless 更新，读取本地 LLM
paperbase graph update --incremental    # 手动 headless 增量更新
paperbase graph update --force          # 手动 headless 强制全量重建
paperbase graph status                  # 查看图谱统计
```

**更新模式**：
- **Agent 模式**: Graphify skill 先生成 `library/papers/graphify-out/`，再用 `adopt` 做无 LLM 状态投影
- **手动默认模式**: `update` 调用 headless Graphify，读取 `config/paperbase.yaml` 的本地 LLM
- **增量模式** (`--incremental`): 通过 SHA256 检测内容变化；保留 `graphify-out/cache/` 供 Graphify 复用
- **强制模式** (`--force`): 删除 Graphify 缓存并全量重建
- **质量门**: metadata-only、abstract-only、无有效全文标记或正文不足的论文进入 `NEEDS_REVIEW`；正文级 fulltext 标记且长度达标可覆盖历史遗留 quality 标记
- **来源门**: `.pdf`、URL、`external_pdf:` 证据会让 adopt 整批失败，旧图保持不变
- **阻塞门**: 只要存在未修复的 `NEEDS_REVIEW`，`update`/`adopt` 会在调用或接纳 Graphify 前停止；先修复 Canonical 再重试
- **BLOCKED 排除**: `BLOCKED` 论文不进入增量候选，并应由 `.graphifyignore` 精确排除

**示例**：
```bash
# Agent 生成图谱后的接纳（推荐）
paperbase graph adopt

# 手动 headless 更新（处理新摄入的论文）
paperbase graph update

# 增量更新（日常维护，快 10 倍）
paperbase graph update --incremental

# 强制重建（修复图谱问题）
paperbase graph update --force
```

**Canonical-only 约束**：Graphify 建图阶段只读取 `library/papers/*.md`。PDF、网页和 Zotero 附件必须先经过摄入/修复流程写回 Canonical Markdown；Zotero 元数据优先，PDF 不得覆盖权威元数据。

**Semantic queue 约束**：活动 Canonical `.md` 必须进入 Graphify 的 `document`/`paper` semantic extraction 集合并产出语义节点/关系；仅 detect 或结构抽取不算完成。

**并行 subagents 约束**：语义 Agent 不直接读取正文。2 篇及以上必须在同一轮调用至少 2 个 subagents 并行处理，单篇也交给 subagent；等待全部结果并通过来源、schema、端点和置信度校验后才能合并。宿主不支持 subagents 时报告阻塞，不得自动使用本地 LLM。

**扫描根约束**：Agent 增量建图的 detect、semantic cache、`build_merge(root=...)` 和 `save_manifest(root=...)` 必须统一使用 `<base_dir>/library/papers`；调用 `/graphify` 前先把工作目录切到该目录，相关 Python 步骤也在该目录执行。若发现 `p_xxx.md` 与 `library/papers/p_xxx.md` 两种来源形式并存，立即停止合并和 `adopt`；权威工单为 `.scratch/graphify-scan-root-consistency/issues/01-enforce-scan-root-consistency.md`（`TD-GRAPH-001`）。

**Zotero item key 限制**：当前 item key 尚未持久化到 Manifest/Registry，摄入后不能保证反查 Zotero 条目。权威工单为 `.scratch/zotero-item-key-provenance/issues/01-persist-zotero-item-key.md`（`TD-ZOTERO-001`，`Status: open`）。

**Git 边界**：真实 Canonical、manifest、源 PDF、Registry 与图谱产物只保留在本地。`.gitignore` 决定是否进入版本库，`.graphifyignore` 决定是否进入 Graphify corpus。

---

### status - 状态查询

查看论文状态。

```bash
paperbase status                        # 列出所有论文
paperbase status <paper_id>             # 查询单篇论文
paperbase status --year <year>          # 按年份筛选（NEW）
paperbase status --state <state>        # 按状态筛选（NEW）
paperbase status --year 2021 --state ready  # 组合过滤（NEW）
```

**可用状态**：
- `normalized` - 已摄入并规范化（未加入图谱）
- `ready` - 已加入图谱，可供查询
- `needs_review` - 需要人工审核
- `blocked` - 处理被阻塞
- `failed_retryable` - 临时失败，可重试
- `failed_permanent` - 永久失败

**示例**：
```bash
# 列出所有论文
paperbase status

# 查询特定论文
paperbase status "doi:10.1038/nature12373"

# 按年份筛选（NEW）
paperbase status --year 2021

# 按状态筛选
paperbase status --state ready

# 组合过滤（NEW）
paperbase status --year 2021 --state normalized
```

```bash
# 筛选已就绪的论文
paperbase status --state ready

# 筛选待处理的论文
paperbase status --state normalized
```

---

### search - 全文检索

基于 SQLite FTS5 的全文检索。

```bash
paperbase search "<query>"              # 基本搜索
paperbase search "<query>" -n <limit>   # 限制结果数
```

**支持的运算符**：
- `AND` - 同时包含
- `OR` - 包含任一
- `NOT` - 不包含
- `"exact phrase"` - 精确短语

**示例**：
```bash
# 基本搜索
paperbase search "deep learning"

# Boolean 运算
paperbase search "transformer AND attention"
paperbase search "neural OR network"
paperbase search "machine learning NOT supervised"

# 精确短语
paperbase search '"generative adversarial network"'

# 限制结果
paperbase search "SLAM" -n 20
```

---

### query - 图谱查询

基于知识图谱的关系查询（需要 graphify）。

```bash
paperbase query related <paper_id> --depth <N>  # 查找相关论文
paperbase query topic "<topic>"                 # 按主题查找
paperbase query topic "<topic>" --include-refs  # 包含引用文献
```

**示例**：
```bash
# 查找直接相关的论文
paperbase query related "doi:10.1038/nature01"

# 查找二度相关的论文
paperbase query related "arxiv:1706.03762" --depth 2

# 按主题查找（仅本地论文）
paperbase query topic "deep learning"
paperbase query topic "underwater navigation"

# 扩展到引用文献
paperbase query topic "attention" --include-refs
# 输出：本地论文: 1 篇, 引用文献: 2 篇
```

**query topic 说明**：
- 支持多词查询（如 "deep learning"），任意词匹配即返回
- 默认只返回本地论文
- 使用 `--include-refs` 扩展到引用的外部文献
- 大小写不敏感

**query related 说明**：
- 基于知识图谱查找相关论文
- `--depth` 控制遍历深度（1=直接相关，2=二度相关）
- 结果包含本地论文和引用文献

---

### config - 配置管理

管理和诊断配置。

```bash
paperbase config show                   # 显示配置
paperbase config show              # 验证 LLM 配置
paperbase config path                   # 配置文件路径
```

**示例**：
```bash
# 显示完整配置
paperbase config show

# 验证 LLM 配置
paperbase config show

# 查看配置文件位置
paperbase config path
```

---

### doctor - 环境诊断

检查环境和依赖。

```bash
paperbase doctor
```

**检查项目**：
- Python 版本（需要 >= 3.11）
- uv 包管理器
- graphify 安装状态（可选）
- SQLite 版本和 FTS5 支持
- 知识库状态（优先使用 Registry 统计论文数量，Fallback 到目录统计）
- Registry 数据库状态

**示例输出**：
```
✅ Python 3.11.5
✅ uv 0.5.0
⚠️  graphify 未找到（可选）
✅ SQLite 3.45.0 (FTS5 支持)
✅ 知识库: 12 篇论文
✅ Registry: papers.db (45.3 KB)
✅ 图谱: 3 个文件
```

---

### remove - 删除论文

按 Paper ID 或 Storage ID（目录名 `p_xxx`）永久删除论文。未登记在 Registry 的残留目录也可删除，例如 `blocked` 或 `failed_*` 状态留下的目录。若 manifest 缺失或损坏，请传入 Storage ID。

```bash
paperbase remove "doi:10.1038/nature12373"  # 按 Paper ID 删除
paperbase remove p_b51845d13b73            # 按 Storage ID 删除
paperbase remove p_b51845d13b73 -i         # 交互式删除
```

默认直接删除。使用 `--interactive` / `-i` 时，输入提示中显示的 Paper ID 确认。若未入库且无法从 manifest 读取 Paper ID，则输入提示中的 Storage ID。保留 `--yes` / `-y` 和 `--force` / `-f` 供旧脚本使用。

删除时会将 `.visual-auto-audit/` 自动移到 `library/audits-stash/<storage_id>/`，供重摄入同一 PDF 时复用。命令还会删除论文目录和同名 Canonical Markdown、清理 Registry 记录，并在 Paper ID 可确定时清理 `index/fts.db` 中该论文的分块。仍被其他论文引用的源 PDF 会保留。

删除已入图谱的论文后，按提示通过 Agent 增量更新图谱。

1. 运行 `paperbase graph preflight`。
2. 在 `library/papers` 目录运行 `/graphify . --update --no-viz`。
3. 运行 `paperbase graph adopt`。

手动使用本地 LLM 的备用命令为 `paperbase graph update --force`。未入图谱的论文无需执行图谱更新。

---

### sync - 同步 Registry

同步 Registry 数据库与文件系统，清理孤立的索引记录。

```bash
paperbase sync                  # 同步并确认删除
paperbase sync --dry-run        # 仅显示孤立记录
paperbase sync --yes            # 跳过确认直接清理
```

**功能**：
- 检测 Registry 中存在但文件系统中不存在的论文记录
- 显示孤立记录列表（Paper ID、标题、状态）
- 提供清理选项（仅删除索引，不删除文件）

**使用场景**：
- 手动删除论文目录后清理索引
- Registry 与文件系统不一致时修复
- 定期维护知识库健康

**示例**：
```bash
# 检查孤立记录
paperbase sync --dry-run

# 清理孤立记录（需确认）
paperbase sync

# 自动清理（跳过确认）
paperbase sync --yes
```

---

## 命令组合

### 批量摄入 + 图谱构建

```bash
# 批量摄入（跳过图谱）
paperbase ingest --batch papers.txt --no-graph

# 统一构建图谱
paperbase graph update
```

### 日常维护

```bash
# 摄入新论文
paperbase ingest "doi:10.1234/abc"

# 增量更新图谱
paperbase graph update --incremental

# 检查状态
paperbase status
```

### 问题排查

```bash
# 运行诊断
paperbase doctor

# 检查 LLM 配置
paperbase config show

# 查看特定论文状态
paperbase status "doi:10.1234/abc"

# 强制重建图谱
paperbase graph update --force
```

---

## 退出码

- `0` - 成功
- `1` - 一般错误（文件不存在、配置错误等）
- `2` - 命令行参数错误

---

## 环境变量

```bash
# 知识库路径
export PAPERBASE_LIBRARY="/path/to/PaperBase"

# LLM 配置（用于 graphify）
export PAPERBASE_LLM_BASE_URL="https://api.openai.com/v1"
export PAPERBASE_LLM_API_KEY="sk-..."
export PAPERBASE_LLM_MODEL="gpt-4o-mini"
```

---

## 配置文件

`config/paperbase.yaml`:

```yaml
llm:
  base_url: ${PAPERBASE_LLM_BASE_URL}
  api_key: ${PAPERBASE_LLM_API_KEY}
  model: ${PAPERBASE_LLM_MODEL}
  advanced:
    timeout: 60
    max_input_tokens: 4000

graph:
  auto_update: on_ingest
  advanced:
    mode: incremental
```

---

## 性能建议

- 批量摄入时使用 `--no-graph`，最后统一更新图谱（快 3-5 倍）
- 日常维护使用 `--incremental` 模式（快 10 倍）
- 全文检索比图谱查询快，但语义理解能力弱
- 图谱查询需要 graphify 和 LLM，成本较高但语义理解能力强
