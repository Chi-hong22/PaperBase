# 图谱更新策略

## 概述

PaperBase 的知识图谱由 Graphify 生成。CLI 与 Agent 有两条明确分工的路径：

1. **Agent 路径（推荐）**：`preflight → /graphify . --update --no-viz → adopt`（/graphify 在仓库内 `library/papers` 目录下运行）
2. **Headless CLI 路径**：`paperbase graph update`，读取 `config/paperbase.yaml` 的本地 LLM 配置
3. **显式备用路径**：只有 `--headless-graph` 或直接执行 `paperbase graph update` 才使用本地 LLM

## 更新时机说明

### CLI 默认行为：交接给 Agent 建图

直接运行 CLI 摄入且未指定图谱参数时，会更新全文索引并输出 Agent 建图步骤，不调用本地 LLM：

```text
paperbase ingest paper.pdf
-> paperbase graph preflight
-> （在 library/papers 目录下）/graphify . --update --no-viz
-> paperbase graph adopt
```

**适用场景**：
- Agent/自然语言工作流
- 单篇、批量、Zotero 和本地 PDF 摄入

宿主 Agent 接到交接后必须继续执行预检、Graphify semantic extraction 和 `adopt`，不能只停在文件检测。语义 Agent 只负责编排、合并和验收，不直接读取正文：semantic queue 有 2 篇及以上时，必须在同一轮调用至少 2 个 subagents 并行抽取；只有 1 篇时也必须交给 subagent。若宿主不支持 subagents，应报告阻塞，不得静默改用本地 LLM。

所有 Agent 增量步骤必须把 `library/papers` 作为唯一扫描根：先切工作目录到本机 `library/papers`，再运行 `/graphify`；detect、semantic cache、`build_merge(root=...)` 与 `save_manifest(root=...)` 不得混用 PaperBase 仓库根；否则同一 Canonical 会产生两种 `source_file` 身份。`paperbase graph adopt` 已在代码级拒绝含目录前缀的 `source_file` 与 `manifest.json` 混用路径键；历史问题排查见 [Graphify 故障排查](troubleshooting/graphify-issues.md#问题-5增量合并出现路径根告警或节点碰撞)。

工具升级（当前核查基线为 Graphify `0.9.42`）或仓库 Skill 更新后，同步本机全局 `/graphify` 与 `/paperbase` Skill；外部 `/graphify` 模板滞后或 Windows/PowerShell 语法不兼容时，直接按 PaperBase Skill 内化的 [graphify_fallback.md](../skills/paperbase/references/graphify_fallback.md) 兜底执行。`paperbase graph preflight` 会提前提示 `library/papers/graphify-out/manifest.json` 的目录前缀键或读取异常，预检仍可完成。

### 跳过后续处理：--no-graph

使用 `--no-graph` 仅跳过本次图谱更新或交接，仍会刷新本地全文索引（`index/fts.db`）：

```bash
paperbase ingest paper.pdf --no-graph
```

**适用场景**：
- 连续摄入多篇论文
- 图谱更新失败但不想阻塞摄入流程
- 手动控制图谱更新时机

### 本地 LLM 备用：--headless-graph

只有明确需要降级到项目本地 LLM API 时使用：

```bash
paperbase ingest paper.pdf --headless-graph
```

该参数与 `--no-graph` 互斥，并读取 `config/paperbase.yaml`。Agent 正常路径不得自动添加它。

### 批量摄入模式：--batch

批量摄入会自动延迟图谱更新，所有论文摄入完成后统一更新：

```bash
# 创建批量文件 papers.txt
cat > papers.txt << EOF
/path/to/paper1.pdf
/path/to/paper2.pdf
/path/to/paper3.pdf
EOF

# 批量摄入（自动延迟图谱更新）
paperbase ingest --batch papers.txt
```

**批量文件格式**：
- 每行一个 PDF 路径（绝对或相对路径）
- 支持 `#` 注释行
- 空行会被忽略

**跳过批量图谱更新**：

```bash
paperbase ingest --batch papers.txt --no-graph
```

### 增量更新：--incremental

仅更新内容发生变化的论文，通过比对 `content_sha256_at_index` 检测变化：

```bash
paperbase graph update --incremental
```

**检测逻辑**：
1. 未图谱化的论文 → 需要更新
2. `canonical_md.sha256` 发生变化 → 需要更新
3. 缺少 `content_sha256_at_index`（旧数据）→ 需要更新

**适用场景**：
- 定期同步图谱
- 修改了部分论文的 frontmatter
- 大型知识库的日常维护

## 性能对比

| 场景 | 论文数 | 全量更新 | 增量更新 |
|------|--------|----------|----------|
| 新增 1 篇 | 100 | ~30s | ~3s |
| 新增 10 篇 | 100 | ~30s | ~8s |
| 修改 1 篇 | 100 | ~30s | ~3s |
| 无变化 | 100 | ~30s | <1s |

> 注：实际性能取决于论文长度和硬件性能。

## 最佳实践

### 日常使用

**单篇摄入**：使用默认 Agent 交接行为
```bash
paperbase ingest paper.pdf
```

**批量摄入**：使用 --batch
```bash
paperbase ingest --batch papers.txt
```

### 大规模初始化

摄入大量论文时，分阶段处理：

```bash
# 1. 批量摄入（默认完成后交接给 Agent）
paperbase ingest --batch papers.txt

# 2. Agent 继续执行输出的 preflight → /graphify → adopt
```

### 定期维护

使用增量更新保持图谱同步：

```bash
# 1. 先检查 Canonical Markdown 质量
paperbase graph preflight

# 2. Agent 优先：先切到本机 library/papers，只从 Canonical Markdown 建图
/graphify . --update --no-viz
paperbase graph adopt

# 手动 headless 备用路径，才读取本地 LLM
paperbase graph update --incremental
```

预检发现 `NEEDS_REVIEW` 时，PaperBase 会在耗时建图前停止并保留旧图；只修复对应论文的摄入/Canonical 内容后重跑，不在 Graphify 阶段直接读取 PDF 或原始 URL。`BLOCKED` 论文不进入增量候选，也应由 `.graphifyignore` 显式排除，直到阻塞原因被人工解除。

### 重跑时的耗时与稳定性优化

- **先预检再抽取**：先定位 metadata-only、abstract-only、解析失败和正文过短的论文，避免 Agent 读到一半才发现输入不可用。
- **正文进入 semantic queue**：Graphify detect 后只将 `document`、`paper`、`image` 类输入送入 semantic extraction；活动 `p_*.md` 必须出现在该集合中，不能只做文件检测或 AST 处理。
- **按论文/分块重试**：语义 Agent 结果先落盘为 chunk，单个 chunk 失败只重试该 chunk；不要重跑整库，也不要让长 JSON 依赖一次聊天响应传回。
- **复用两类缓存**：保留 `library/papers/graphify-out/cache/semantic/`，内容哈希未变化的论文直接复用；只有 Canonical 哈希变化才重新抽取。
- **失败不覆盖旧图**：Graphify 进程失败、来源门失败或健康检查失败时，保留当前 `graph/`；只有通过来源和质量门后才原子替换。
- **审核状态不重复消耗**：`NEEDS_REVIEW` 会记录审核时 Canonical 哈希；内容未修复前，增量更新跳过它，但 `preflight` 仍会持续显示它。
- **阻塞论文不建图**：`BLOCKED` 不属于可重试候选；增量检测跳过它，Graphify 扫描规则也必须排除对应 Canonical。
- **阻塞先停再建图**：只要本次变更或已有状态中存在 `NEEDS_REVIEW`，`update`/`adopt` 都不启动或接纳整库 Graphify；修复后一次重跑，避免先耗时再回滚。
- **配置层次分明**：`process_timeout` 控制外层进程，默认不限制；`api_timeout` 只控制单次 LLM 请求，避免把两种时间概念混成固定 300 秒。

### 本地私有语料与扫描规则

PaperBase 故意不让 Git 跟踪真实论文内容，但 Graphify 仍需读取本地 Canonical。两套 ignore 规则各司其职：

```text
.gitignore                         -> 排除 library/papers/p_*.md，避免论文进入提交和远程历史
library/papers/.graphifyignore    -> !p_*.md 重新纳入本地 Canonical，并排除 BLOCKED 文件
```

不要用 `git add -f` 解决 Graphify 扫描问题；应检查 `.graphifyignore` 的最后匹配规则。

### CI/CD 流水线

```bash
# 摄入新论文（跳过图谱）
paperbase ingest new-paper.pdf --no-graph

# 运行测试
pytest tests/

# 通过后更新图谱
paperbase graph update
```

## 内部机制

### 运行环境解析

PaperBase 在启动 Graphify 前调用 `resolveGraphifyRuntime()`，得到来源、实际 Python 和版本，随后以该 Python 执行 `-m graphify`。CLI 更新、doctor、项目技能查询和集成测试共享解析器；环境解析失败发生在建图和清理输出之前。

`auto` 先验证当前解释器与 PATH 中的非 uv 本地环境，再选择已有 uv 工具。命令入口通过 shebang 定位 Python，uv 工具还可通过 `uv tool dir` 与安装记录发现；解释器返回自身身份，并验证 detect、cache 和 CLI 入口。不会用命令父目录拼接 Python，也不会运行可能临时下载的 `uv tool run`。

显式 `local` 或 `uv` 不跨来源回退；指定本地 Python 或命令后也不再改用其他目标。Python 保留标准用户包搜索行为，支持 pip 用户级安装。选择不修改扫描根、论文数据或模型配置；外部宿主直接调用 `/graphify` 时仍需采用所选解释器。

选择步骤、三个环境变量及全局参数位置见 [安装与运行环境选择](installation.md#先检查已有安装再选择来源)。

### 变化检测

每次图谱更新时，PaperBase 会在 `manifest.json` 中记录：

```json
{
  "graph": {
    "indexed": true,
    "updated_at": "2026-07-07T12:00:00Z",
    "content_sha256_at_index": "abc123..."
  }
}
```

增量更新时，比对当前 `canonical_md.sha256` 与 `content_sha256_at_index`，检测内容变化。

### 向后兼容

旧版本数据缺少 `content_sha256_at_index` 字段，增量更新会将其视为需要更新，首次运行后会补齐字段。

### 幂等性保证

- 重复运行 `graph update` 是安全的
- 增量更新检测到无变化时会跳过 graphify
- 全量更新会覆盖现有图谱数据

## 故障排查

### 图谱更新失败

**症状**：摄入成功但图谱更新报错

**排查步骤**：
1. 检查 graphify 是否安装：`uv tool list`
2. 手动运行：`paperbase graph update`
3. 查看日志输出

**解决方案**：
- 使用 `--no-graph` 跳过自动更新
- 修复问题后手动运行 `graph update`

### 增量更新未检测到变化

**症状**：修改了 `library/papers/p_<storage_id>.md` 但增量更新跳过

**排查步骤**：
1. 检查 `manifest.json` 中的 `canonical_md.sha256`
2. 检查 `graph.content_sha256_at_index`
3. 确认修改后是否重新生成了 manifest

**解决方案**：
- 使用全量更新：`paperbase graph update`
- 或强制重建：`paperbase graph update --force`

### 批量摄入部分失败

**症状**：批量文件中某些 PDF 摄入失败

**表现**：
- 失败的论文会显示错误信息
- 成功的论文会继续处理
- 最后统计显示成功/失败数量

**解决方案**：
- 检查失败的 PDF 文件
- 修复后重新摄入失败的论文
- 或从批量文件中移除问题文件

## 相关命令

```bash
# 查看图谱状态
paperbase graph status

# 强制重建图谱
paperbase graph update --force

# 增量更新图谱
paperbase graph update --incremental

# 查看论文状态
paperbase status <paper_id>
```

## 参考

- [Canonical Schema](../src/paperbase/schemas/manifest.py)
- [Graph Updater](../src/paperbase/core/graph_updater.py)
- [Graphify Adapter](../src/paperbase/adapters/graphify_adapter.py)
