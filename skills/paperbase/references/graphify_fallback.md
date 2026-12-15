# 外部 Graphify Skill 兜底适配（Windows / PowerShell & 纯 Agent）

当外部 `/graphify` Skill 模板滞后（如旧版 `0.8.35`）、被 `graphify install` 覆盖，或在 Windows/PowerShell 宿主下出现 Bash 语法错误、纯 Agent 事后改社区名缺少中间文件时，**按本文直接兜底执行，不等待上游修复**。

> 所有步骤默认在 PaperBase 仓库的 **`library/papers` 目录下**执行（扫描根固定为 `.`）。

## 1. 四条强制覆写约束（优先于外部 `/graphify` 模板）

无论外部 `/graphify` 模板怎么写，在 PaperBase 中运行图谱更新都必须满足以下 4 条：

1. **解释器由 PaperBase 解析**：通过 `resolveGraphifyRuntime().python` 写入 `graphify-out/.graphify_python`，不靠 `which`/`python3` 或命令父目录猜测，也不复用异机 `.graphify_python`。
2. **`build_merge` 只裁剪已删除文件**：`prune_sources` **只能传 `deleted_files`**，严禁把 `changed` / `new_files` 放进 `prune_sources`（否则旧版或未保护路径会删掉刚合并的新节点），且必须显式传 `root='.'`。
3. **`save_manifest` 必须传 `root='.'`**：全量与增量两处写 manifest 都必须传 `root='.'`，保证 `manifest.json` 键保持裸文件名 `p_xxx.md`；**不要用脚本手工裁剪前缀键**。
4. **`cluster-only` 后不重跑 Step 5–9**：`graphify cluster-only . --no-viz` 会独立完成重聚类与报告刷新，不得再运行依赖 `.graphify_extract.json` / `.graphify_analysis.json` 的 Step 5–9。

## 2. 初始化解释器与扫描根（PowerShell）

在 `library/papers` 目录下执行（需可调用 PaperBase 仓库的 `uv` 环境）：

```powershell
New-Item -ItemType Directory -Force -Path graphify-out | Out-Null
$py = (uv run --project ..\.. python -c "from paperbase.adapters.graphify_runtime import resolveGraphifyRuntime; print(resolveGraphifyRuntime().python)").Trim()
if (-not $py) { throw "无法解析 Graphify Python，请先运行 uv run paperbase graph runtime" }
$py | Out-File -FilePath graphify-out\.graphify_python -Encoding utf8 -NoNewline
(Resolve-Path .).Path | Out-File -FilePath graphify-out\.graphify_root -Encoding utf8 -NoNewline
```

## 3. Bash → PowerShell 速查替换表

遇到外部 `/graphify` 文档（包括非 Windows 平台主模板如 `skill-pi.md`/`skill-codex.md`，以及 `0.9.42` 打包的 `skills/windows/references/*.md`）中的以下 Bash 写法时，按右侧直接改写：

| 外部模板中的 Bash 写法 | Windows / PowerShell 兜底写法 |
|---|---|
| `which graphify` / `python3`（解释器检测） | 改用第 2 节 `resolveGraphifyRuntime().python` 写入 `graphify-out\.graphify_python` |
| `mkdir -p <dir>` | `New-Item -ItemType Directory -Force -Path <dir> \| Out-Null` |
| `$(cat graphify-out/.graphify_python) -c "..."` | `@'` + 多行 Python（双引号不加 `\` 转义）+ `'@ \| & (Get-Content graphify-out\.graphify_python) -` |
| `$(cat graphify-out/.graphify_python) -m <mod> ...` | `& (Get-Content graphify-out\.graphify_python) -m <mod> ...` |
| `if [ ! -f <path> ]; then ... fi` | `if (-not (Test-Path <path>)) { ... }` |
| `cp <a> <b>` | `Copy-Item <a> <b>` |
| `rm -f <files>` | `Remove-Item -Force -ErrorAction SilentlyContinue <files>` |
| `find <dir> -maxdepth 1 -name '<pat>' -delete` | `Get-ChildItem <dir> -Filter '<pat>' -File -ErrorAction SilentlyContinue \| Remove-Item -Force` |
| `export GRAPHIFY_WHISPER_MODEL=base` | `$env:GRAPHIFY_WHISPER_MODEL = "base"` |

## 4. 增量合并与保存 manifest 安全片段（PowerShell）

在 `library/papers` 目录完成增量抽取（已生成 `graphify-out/.graphify_incremental.json` 与 `graphify-out/.graphify_extract.json`）后使用；若本次只有删除文件，先补空抽取文件：

```powershell
if (-not (Test-Path graphify-out\.graphify_extract.json)) {
    & (Get-Content graphify-out\.graphify_python) -c "import json; from pathlib import Path; Path('graphify-out/.graphify_extract.json').write_text(json.dumps({'nodes':[],'edges':[],'hyperedges':[],'input_tokens':0,'output_tokens':0}), encoding='utf-8')"
}

Copy-Item graphify-out\graph.json graphify-out\.graphify_old.json -ErrorAction SilentlyContinue

@'
import json
from pathlib import Path
from graphify.build import build_merge
from graphify.cli import _stamped_manifest_files
from graphify.detect import save_manifest

new_extraction = json.loads(Path("graphify-out/.graphify_extract.json").read_text(encoding="utf-8"))
incremental = json.loads(Path("graphify-out/.graphify_incremental.json").read_text(encoding="utf-8"))

# 只把真正删除的文件传入 prune_sources，严禁拼入 changed / new_files
deleted = list(incremental.get("deleted_files", []))
prune = deleted or None

G = build_merge(
    [new_extraction],
    graph_path="graphify-out/graph.json",
    prune_sources=prune,
    root=".",
)

merged_out = {
    "nodes": [{"id": n, **d} for n, d in G.nodes(data=True)],
    "edges": [
        {
            **{k: val for k, val in d.items() if k not in ("_src", "_tgt", "source", "target")},
            "source": d.get("_src", u),
            "target": d.get("_tgt", v),
        }
        for u, v, d in G.edges(data=True)
    ],
    "hyperedges": list(G.graph.get("hyperedges", [])),
    "input_tokens": new_extraction.get("input_tokens", 0),
    "output_tokens": new_extraction.get("output_tokens", 0),
}
Path("graphify-out/.graphify_extract.json").write_text(
    json.dumps(merged_out, ensure_ascii=False), encoding="utf-8"
)

# 按扫描根 "." 保存相对键，只标记本轮实际产出的语义文件
manifest_files = _stamped_manifest_files(incremental["files"], new_extraction, Path("."))
sem_types = ("document", "paper", "image")
dispatched = {f for t, fl in incremental.get("new_files", {}).items() if t in sem_types for f in fl}
stamped = {f for fl in manifest_files.values() for f in fl}
cleared = dispatched - stamped
scan_corpus = {f for fl in incremental["files"].values() for f in fl}
save_manifest(manifest_files, root=".", scan_corpus=scan_corpus, clear_semantic=cleared or None)
print(f"[paperbase fallback] Merged {G.number_of_nodes()} nodes, {G.number_of_edges()} edges; manifest saved with root='.'")
'@ | & (Get-Content graphify-out\.graphify_python) -
```

全量重建或 Step 9 再次写 manifest 时，同样必须传入 `root="."`。完成后返回仓库根执行 `uv run paperbase graph adopt` 与 `uv run paperbase doctor`。

## 5. 纯 Agent 事后改社区名（无本地 LLM）

Step 9 已清理 `.graphify_extract.json` / `.graphify_analysis.json` 时，直接编辑 `library/papers/graphify-out/.graphify_labels.json`（保留原整数社区编号），再在 `library/papers` 目录下基于 `graph.json` 重生 `GRAPH_REPORT.md`：

```powershell
@'
import json
from collections import defaultdict
from pathlib import Path
from networkx.readwrite import json_graph
from graphify.analyze import god_nodes, suggest_questions, surprising_connections
from graphify.cluster import score_all
from graphify.report import generate

data = json.loads(Path("graphify-out/graph.json").read_text(encoding="utf-8"))
G = json_graph.node_link_graph(data, edges="links")

communities = defaultdict(list)
for nid, attrs in G.nodes(data=True):
    cid = attrs.get("community")
    if cid is not None:
        communities[int(cid)].append(nid)
communities = dict(communities)

labels_path = Path("graphify-out/.graphify_labels.json")
raw_labels = json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
labels = {cid: raw_labels.get(str(cid), f"Community {cid}") for cid in communities}

cohesion = score_all(G, communities)
gods = god_nodes(G)
surprises = surprising_connections(G, communities)
questions = suggest_questions(G, communities, labels)

sources = sorted({str(d.get("source_file")) for _, d in G.nodes(data=True) if d.get("source_file")})
detection = {"total_files": len(sources), "total_words": 0, "files": {"document": sources}}
cost_path = Path("graphify-out/cost.json")
tokens = {"input": 0, "output": 0}
if cost_path.exists():
    runs = json.loads(cost_path.read_text(encoding="utf-8")).get("runs", [])
    if runs:
        tokens = {"input": runs[-1].get("input_tokens", 0), "output": runs[-1].get("output_tokens", 0)}

report = generate(G, communities, cohesion, labels, gods, surprises, detection, tokens, ".", suggested_questions=questions)
Path("graphify-out/GRAPH_REPORT.md").write_text(report, encoding="utf-8")
print(f"[paperbase fallback] Regenerated GRAPH_REPORT.md with {len(labels)} community label(s)")
'@ | & (Get-Content graphify-out\.graphify_python) -
```

如需将新报告同步到仓库 `graph/`，可在确认论文状态无变更或按需执行 `paperbase graph adopt --force`（或仅在图谱变更后正常 `adopt`）。
