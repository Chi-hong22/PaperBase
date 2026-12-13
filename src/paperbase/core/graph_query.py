"""Graph Query

基于 graphify 输出的图谱实现查询功能
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

_STORAGE_ID_PREFIX_RE = re.compile(r"^(p_[0-9a-f]{12})(?:_|$)")


def load_graph(graph_dir: Path) -> Dict[str, Any]:
    """
    加载图谱 JSON 文件

    Args:
        graph_dir: graph 目录路径

    Returns:
        dict: 图谱数据 {"nodes": [...], "edges": [...]}

        注意：graphify 0.9.10+ 使用 hyperedges 格式，会自动转换为标准 edges
        注意：graphify 也可能使用 "links" 作为边的键名，会统一为 "edges"

    Raises:
        FileNotFoundError: 如果 graph.json 不存在
    """
    graph_file = graph_dir / "graph.json"

    if not graph_file.exists():
        raise FileNotFoundError(f"Graph file not found: {graph_file}")

    with open(graph_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 统一边的键名：links -> edges
    if "links" in data and "edges" not in data:
        data["edges"] = data["links"]

    # 如果是 graphify 0.9.10+ 的 hyperedges 格式，转换为标准 edges
    if "edges" not in data and "graph" in data and "hyperedges" in data["graph"]:
        data["edges"] = _convert_hyperedges_to_edges(data["graph"]["hyperedges"])

    return data


def node_storage_id(node: Dict[str, Any]) -> str | None:
    """优先依据 source_file 提取本地论文 storage_id，无 source_file 时回退节点 ID 前缀。"""
    node_id = node.get("id")
    if isinstance(node_id, str) and "_ref_" in node_id:
        return None

    source_file = node.get("source_file")
    if source_file:
        source_path = Path(str(source_file).strip().replace("\\", "/"))
        if source_path.suffix.lower() == ".md" and source_path.stem.startswith("p_") and "_ref_" not in source_path.stem:
            return source_path.stem

    if not isinstance(node_id, str) or not node_id:
        return None
    match = _STORAGE_ID_PREFIX_RE.match(node_id)
    if match:
        return match.group(1)
    if node_id.startswith("p_"):
        return node_id
    return None


def resolve_paper_graph_node_ids(graph_data: Dict[str, Any], storage_id: str) -> List[str]:
    """返回图中属于指定 storage_id 的所有节点 ID（按优先度排序）。"""
    matched: list[tuple[int, str]] = []
    for node in graph_data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id or "_ref_" in node_id:
            continue
        if node_storage_id(node) == storage_id or node_id == storage_id or node_id.startswith(storage_id + "_"):
            file_type = node.get("file_type")
            if node_id == storage_id:
                rank = 0
            elif file_type == "paper" or node_id.endswith("_paper"):
                rank = 1
            elif file_type == "document":
                rank = 2
            else:
                rank = 3
            matched.append((rank, node_id))
    matched.sort(key=lambda item: item[0])
    return [node_id for _, node_id in matched]


def _convert_hyperedges_to_edges(hyperedges: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    将 graphify 0.9.10+ 的 hyperedges 格式转换为标准 edges

    hyperedge 格式：{"nodes": [n1, n2, n3], "relation": "..."}
    转换为：多条边 [(n1, n2), (n1, n3), (n2, n3)]

    Args:
        hyperedges: hyperedges 列表

    Returns:
        list[dict]: 标准 edges 列表
    """
    edges = []

    for hedge in hyperedges:
        nodes = hedge.get("nodes", [])
        relation = hedge.get("relation", "related")

        # 将 hyperedge 转换为完全图（所有节点两两相连）
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                edges.append({
                    "source": nodes[i],
                    "target": nodes[j],
                    "relation": relation
                })

    return edges


def _build_adjacency_list(edges: List[Dict[str, Any]]) -> Dict[str, Set[str]]:
    """
    构建邻接表（无向图）

    Args:
        edges: 边列表

    Returns:
        dict: 邻接表 {node_id: {neighbor_id, ...}}
    """
    adj_list = {}

    for edge in edges:
        source = edge.get("source")
        target = edge.get("target")

        if not source or not target:
            continue

        # 无向图：双向添加
        if source not in adj_list:
            adj_list[source] = set()
        if target not in adj_list:
            adj_list[target] = set()

        adj_list[source].add(target)
        adj_list[target].add(source)

    return adj_list


def find_related_papers(
    graph_dir: Path,
    paper_id: str,
    depth: int = 1,
    *,
    graph_data: Dict[str, Any] | None = None,
) -> List[str]:
    """
    查找相关论文（通过图遍历）

    Args:
        graph_dir: graph 目录路径
        paper_id: 论文 ID
        depth: 遍历深度（1=直接相关，2=二度相关）
        graph_data: 可选，已加载的图谱数据（避免重复读盘）

    Returns:
        list[str]: 相关论文的 paper_id 列表

    Raises:
        FileNotFoundError: 如果 graph.json 不存在
    """
    # 加载图谱
    graph = graph_data if graph_data is not None else load_graph(graph_dir)
    edges = graph.get("edges", [])

    # 构建邻接表
    adj_list = _build_adjacency_list(edges)

    # 如果论文不在图中，返回空列表
    if paper_id not in adj_list:
        return []

    # BFS 遍历
    visited = set()
    current_level = {paper_id}
    visited.add(paper_id)

    for _ in range(depth):
        next_level = set()
        for node in current_level:
            if node in adj_list:
                for neighbor in adj_list[node]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        next_level.add(neighbor)
        current_level = next_level

    # 移除起始节点，返回相关节点
    visited.discard(paper_id)
    return sorted(list(visited))


def find_papers_by_topic(
    graph_dir: Path,
    topic: str,
    include_refs: bool = False,
    *,
    graph_data: Dict[str, Any] | None = None,
) -> List[str]:
    """
    按主题查找论文

    Args:
        graph_dir: graph 目录路径
        topic: 主题关键词（大小写不敏感）
               支持多词查询（如 "deep learning"），会分词匹配
        include_refs: 是否包含引用文献节点（默认 False，只返回本地论文）
        graph_data: 可选，已加载的图谱数据（避免重复读盘）

    Returns:
        list[str]: 匹配的节点 ID 列表

    Raises:
        FileNotFoundError: 如果 graph.json 不存在
    """
    # 加载图谱
    graph = graph_data if graph_data is not None else load_graph(graph_dir)
    nodes = graph.get("nodes", [])

    # 规范化主题（小写）
    topic_lower = topic.lower().strip()

    # 分词：按空格分割，过滤空字符串
    keywords = [kw for kw in topic_lower.split() if kw]

    # 查找匹配的论文节点
    matched_papers = set()

    for node in nodes:
        # 只处理 paper 类型的节点
        # graphify 0.9.10+ 使用 file_type 字段
        if node.get("file_type") != "paper":
            continue

        node_id = node.get("id")

        # 节点过滤逻辑
        if include_refs:
            # 包含引用文献：排除引用条目节点 (_ref_N)
            if not node_id or "_ref_" in node_id:
                continue
        else:
            # 仅本地论文：优先依据 source_file 识别，无 source_file 时回退 p_ 前缀
            if not node_id or node_storage_id(node) is None:
                continue
        label = node.get("label", "")
        norm_label = node.get("norm_label", "")

        # 构建搜索文本（合并多个字段）
        search_text = " ".join([
            label.lower(),
            norm_label.lower(),
        ])

        # 匹配策略：
        # 1. 如果只有一个关键词，直接子串匹配
        # 2. 如果有多个关键词，任意一个匹配即算匹配
        matched = False
        if len(keywords) == 1:
            # 单词查询：完整子串匹配
            if keywords[0] in search_text:
                matched = True
        else:
            # 多词查询：任意词匹配
            for kw in keywords:
                if kw in search_text:
                    matched = True
                    break

        if matched:
            matched_papers.add(node_id)

    return sorted(list(matched_papers))
