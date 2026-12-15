# Graphify 故障排查指南

## 推荐诊断顺序

```powershell
uv run paperbase graph runtime
uv run paperbase graph preflight
# 在 library/papers 目录下运行；输出应等于可建图 p_*.md 数量
& (uv run python -c 'from paperbase.adapters.graphify_runtime import resolveGraphifyRuntime; print(resolveGraphifyRuntime().python)') -c 'from pathlib import Path; from graphify.detect import detect; print(sum(map(len, detect(Path("."))["files"].values())))'
uv run paperbase graph status
uv run paperbase doctor
```

PaperBase 的 Graphify 输入只应来自 `library/papers/p_*.md`。不要在图谱阶段直接读取 PDF、URL 或 Zotero 附件，也不要因为 Git 忽略了论文文件就强制暂存它们。

## 选择 Graphify 安装来源

`graph runtime` 显示本地、uv 安装的可用情况，以及最终选中的来源、版本和 Python。全局选项放在 `graph`、`doctor` 或 `ingest` 前面：

```powershell
# 自动选择：优先可用的本地安装，其次是已有 uv 工具
uv run paperbase --graphify-source auto graph runtime

# 明确使用已安装的 uv 工具
uv run paperbase --graphify-source uv graph update --incremental

# 明确使用独立本地 Python；替换为该电脑的真实路径
uv run paperbase --graphify-source local --graphify-python 'C:\path\to\python.exe' graph runtime

# 也可指定本地 Graphify 命令，与 --graphify-python 二选一
uv run paperbase --graphify-source local --graphify-command 'C:\path\to\graphify.exe' graph runtime
```

本地安装指非 uv tool 管理的 Python 安装，包括 pip、用户级 pip、pipx 和独立虚拟环境；不要求把 Graphify 加为 PaperBase 项目依赖。uv 工具暴露到 PATH 的 `graphify` 仍属于 uv，不能据此认定另有本地安装。

自动发现检查当前解释器、PATH 中的 Python / Graphify 入口，以及 `uv tool dir` 下声明 `graphify` 入口的已安装工具记录。不会遍历整块磁盘；未出现在这些位置的独立环境请显式指定 Python。脚本 shebang、常见 Windows Python launcher 和 POSIX 符号链接用于定位解释器，不再根据入口父目录猜路径；无法识别的包装命令也请改用 `--graphify-python`。

显式来源不可用、指定命令或 Python 无效时直接报错，不自动安装、不下载临时 uv 环境，也不换用另一来源。探测会验证模块与 CLI 入口；普通 Python 用户级包目录保持有效。

脚本及测试可使用同名环境变量，命令行优先：

```powershell
$env:PAPERBASE_GRAPHIFY_SOURCE = 'uv'  # auto / local / uv
uv run paperbase graph runtime
```

本地目标另用 `PAPERBASE_GRAPHIFY_PYTHON` 或 `PAPERBASE_GRAPHIFY_COMMAND`，二选一。切换到 uv 时清除本地目标变量，避免相互冲突。变量只属于本机环境，不写入共享论文配置。

这些设置用于 PaperBase 的 headless 执行、诊断、项目技能查询及相关测试。外部宿主直接运行 `/graphify` 时，宿主也必须采用此处解析到的解释器，不能假定全局 Graphify 技能会自动读取 PaperBase 的 CLI 选项。

如果旧测试报告“推导的解释器路径不存在”，先运行 `graph runtime`；有效的 uv 安装无需重装。命令入口和 Python 位于不同目录是正常情况。

## 问题 1：Graphify 未发现 Canonical Markdown

**症状**：在 library/papers 目录下运行下方检测命令输出 0 或明显少于 `p_*.md` 数量，或抽取后图谱为空。

**检查**：

```powershell
Get-ChildItem library/papers -Filter 'p_*.md' -File
Get-Content library/papers/.graphifyignore

# 先切到 library/papers 目录再运行（本机动态解析解释器）：
& (uv run python -c 'from paperbase.adapters.graphify_runtime import resolveGraphifyRuntime; print(resolveGraphifyRuntime().python)') -c 'from pathlib import Path; from graphify.detect import detect; print(sum(map(len, detect(Path("."))["files"].values())))'
```

`.gitignore` 与 `.graphifyignore` 职责不同：前者阻止真实论文进入 Git，后者决定 Graphify 是否扫描本地文件。PaperBase 的 `.graphifyignore` 必须包含 `!p_*.md`；需要阻塞的 Canonical 再用更靠后的精确规则排除。

## 问题 2：`NEEDS_REVIEW` 阻止更新或接纳

**症状**：`preflight` 报告正文不足，`graph update` 或 `graph adopt` 在调用/接纳 Graphify 前停止。

这是质量门的预期行为。修复对应 Canonical 的来源或正文，更新 manifest 哈希后重跑：

```powershell
uv run paperbase graph preflight
# 在本机 library/papers 目录下运行：/graphify . --update --no-viz
uv run paperbase graph adopt
```

不要在 Graphify 阶段旁路读取原始 PDF；否则 `adopt` 的来源门会拒绝整批投影并保留旧图。

## 问题 3：`BLOCKED` 论文仍被扫描

`BLOCKED` 论文不应进入增量候选，也不应进入 Graphify corpus。确认：

1. manifest 的状态确实为 `BLOCKED`；
2. `library/papers/.graphifyignore` 有该 Canonical 的精确排除规则；
3. 用上文的检测命令（在 library/papers 目录下运行）确认输出的文件数不包含该论文。

解除阻塞后，应先更新状态与 Canonical/manifest，再删除相应的精确排除规则。

## 问题 4：Registry 与文件系统不一致

```powershell
uv run paperbase status
uv run paperbase sync
uv run paperbase doctor
```

`sync` 负责从 Canonical 与 manifest 重建 Registry 投影。真实论文、Registry、`graph/` 和 `graphify-out/` 都是本地数据，不应加入 Git。

## `graphify-out` 的正确处理

`library/papers/graphify-out/` 是正常的 Graphify 输出和缓存目录。增量更新依赖其中的 manifest、graph 和 cache；不要把“目录存在”当作故障原因，也不要在每次运行前删除。只有确认需要全量重建且已接受成本时，才使用 Graphify/PaperBase 提供的强制重建流程。

## 问题 5：增量合并出现路径根告警或节点碰撞

**问题编号**：`TD-GRAPH-001`

**症状**：旧图以 `library/papers` 为扫描根，但增量步骤使用仓库根；同一文件同时出现 `p_xxx.md` 与 `library/papers/p_xxx.md` 两种 `source_file`，Graphify 报节点 ID 碰撞或合并后节点异常增长。

**原因**：Graphify 使用相对于 `root` 的来源路径参与文件和节点身份匹配。detect、cache、`build_merge`、`save_manifest` 的根不一致时，增量替换会把同一 Canonical 当成两个来源。节点数量没有下降时，shrink guard 不一定能发现这种错误。

**当前规避（操作级约定，见 `TD-GRAPH-002`）**：

1. 所有增量步骤先切工作目录到本机 `library/papers`，再运行 `/graphify . ...`；各主机路径本地解析，不硬编码绝对路径；
2. Graphify Python 步骤在 `library/papers` 目录执行，确保 manifest 写入正确的 `graphify-out/`；
3. 合并前备份旧 `graph.json`；
4. 接纳前验证来源集合只含活动 `p_*.md`，且不存在 PDF、URL、`p_xxx.md`/`library/papers/p_xxx.md` 混合形式；
5. 出现根不一致时停止接纳、恢复旧图，再用正确根重新合并；
6. `paperbase graph preflight` 会提前提示仓库根游离 `graphify-out/`、指向异机的 `.graphify_root`，以及 `library/papers/graphify-out/manifest.json` 含目录前缀键或无法读取。本机路径类文件（`.graphify_root`、`.graphify_python`、`cache/stat-index.json`）已从 Syncthing 同步中排除。
7. 升级 Graphify 后同步本机全局 `/graphify` Skill。旧版流程（如 `0.8.35`）可能漏传 `root='.'`，或把 `changed` 传给只应接收删除文件的 `prune_sources`。修复时在 `library/papers` 下用新版 Skill 以 `save_manifest(..., root='.')` 重写。不要用脚本硬剥离键前缀，裸键和带前缀键可能指向同一篇论文。

**未来修复**：权威工单为 `.scratch/graphify-scan-root-consistency/issues/01-enforce-scan-root-consistency.md`。代码应在写图前比较持久化扫描根与本次根，不一致时直接失败，并增加对应回归测试。

## 问题 6：Windows/PowerShell 下外部 Graphify Skill 语法报错或纯 Agent 事后改社区名

- **命令报错**：如果外部 `/graphify` 引用文档出现 `$(cat ...)`、`if [ ! -f ... ]` 或 `rm -f`，直接按 PaperBase Skill 内化的 [graphify_fallback.md](../../skills/paperbase/references/graphify_fallback.md)（PowerShell 兜底片段）执行，无需等待上游修复。
- **无本地 LLM 时改名**：编辑 `graphify-out/.graphify_labels.json`，保留原社区编号，按 `graph.json` 中节点的 `community` 字段恢复分组，使用 `graphify.report.generate` 重生 `GRAPH_REPORT.md`（可执行片段见 [graphify_fallback.md](../../skills/paperbase/references/graphify_fallback.md#5-纯-agent-事后改社区名无本地-llm)）。无需恢复 Step 9 已清理的 `.graphify_extract.json`。命令边界见 [Graphify 集成指南](../guides/graphify-integration-guide.md#7-图谱查询)。

## 相关文档

- [知识图谱更新策略](../graph-update-strategy.md)
- [Graphify 集成指南](../guides/graphify-integration-guide.md)
- [安装指南](../installation.md)
