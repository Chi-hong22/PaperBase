"""Graph Query Tests

测试图谱查询功能
"""

import json

import pytest
from click.testing import CliRunner

from paperbase.cli.main import main
from paperbase.core.graph_query import (
    find_papers_by_topic,
    find_related_papers,
    load_graph,
    node_storage_id,
    resolve_paper_graph_node_ids,
)
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import PaperState


@pytest.fixture
def mock_graph_dir(tmp_path):
    """创建 mock graph 目录和数据"""
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()

    # 创建 mock graph.json
    # 基于 Graphify/NetworkX node-link 标准格式
    mock_graph = {
        "directed": False,
        "multigraph": False,
        "graph": {},
        "nodes": [
            {
                "id": "p_001_paper",
                "label": "Attention Is All You Need",
                "norm_label": "attention is all you need",
                "file_type": "paper",
            },
            {
                "id": "p_002_paper",
                "label": "BERT: Pre-training of Deep Bidirectional Transformers",
                "norm_label": "bert: pre-training of deep bidirectional transformers",
                "file_type": "paper",
            },
            {
                "id": "p_003_paper",
                "label": "GPT-3: Language Models are Few-Shot Learners",
                "norm_label": "gpt-3: language models are few-shot learners",
                "file_type": "paper",
            },
            {
                "id": "p_004_paper",
                "label": "ResNet: Deep Residual Learning",
                "norm_label": "resnet: deep residual learning",
                "file_type": "paper",
            },
            {
                "id": "p_005_paper",
                "label": "Vision Transformer",
                "norm_label": "vision transformer",
                "file_type": "paper",
            }
        ],
        "links": [
            {
                "source": "p_001_paper",
                "target": "p_002_paper",
                "label": "CITES",
                "confidence": "EXTRACTED"
            },
            {
                "source": "p_002_paper",
                "target": "p_003_paper",
                "label": "RELATED_TO",
                "confidence": "INFERRED"
            },
            {
                "source": "p_001_paper",
                "target": "p_005_paper",
                "label": "CITES",
                "confidence": "EXTRACTED"
            },
            {
                "source": "p_004_paper",
                "target": "p_005_paper",
                "label": "RELATED_TO",
                "confidence": "INFERRED"
            }
        ]
    }

    graph_file = graph_dir / "graph.json"
    graph_file.write_text(json.dumps(mock_graph, indent=2), encoding="utf-8")

    return graph_dir


def test_find_related_papers_depth_1(mock_graph_dir):
    """测试查找直接相关的论文（depth=1）"""
    related = find_related_papers(
        graph_dir=mock_graph_dir,
        paper_id="p_001_paper",
        depth=1
    )

    # p_001_paper 直接连接到 p_002_paper 和 p_005_paper
    assert isinstance(related, list)
    assert len(related) == 2
    assert "p_002_paper" in related
    assert "p_005_paper" in related


def test_find_related_papers_depth_2(mock_graph_dir):
    """测试查找二度相关的论文（depth=2）"""
    related = find_related_papers(
        graph_dir=mock_graph_dir,
        paper_id="p_001_paper",
        depth=2
    )

    # p_001_paper -> p_002_paper -> p_003_paper
    # p_001_paper -> p_005_paper -> p_004_paper
    assert isinstance(related, list)
    assert len(related) >= 3
    assert "p_002_paper" in related
    assert "p_003_paper" in related
    assert "p_005_paper" in related


def test_find_related_papers_nonexistent(mock_graph_dir):
    """测试查找不存在的论文"""
    related = find_related_papers(
        graph_dir=mock_graph_dir,
        paper_id="paper_999",
        depth=1
    )

    assert isinstance(related, list)
    assert len(related) == 0


def test_find_papers_by_topic_single_match(mock_graph_dir):
    """测试按主题查找论文（单个匹配）"""
    papers = find_papers_by_topic(
        graph_dir=mock_graph_dir,
        topic="bert"
    )

    assert isinstance(papers, list)
    assert len(papers) == 1
    assert "p_002_paper" in papers


def test_find_papers_by_topic_multiple_matches(mock_graph_dir):
    """测试按主题查找论文（多个匹配）"""
    papers = find_papers_by_topic(
        graph_dir=mock_graph_dir,
        topic="transformer"
    )

    assert isinstance(papers, list)
    assert len(papers) == 2
    assert "p_002_paper" in papers
    assert "p_005_paper" in papers


def test_find_papers_by_topic_case_insensitive(mock_graph_dir):
    """测试主题查找大小写不敏感"""
    papers_lower = find_papers_by_topic(
        graph_dir=mock_graph_dir,
        topic="transformer"
    )
    papers_upper = find_papers_by_topic(
        graph_dir=mock_graph_dir,
        topic="TRANSFORMER"
    )

    assert papers_lower == papers_upper


def test_find_papers_by_topic_no_match(mock_graph_dir):
    """测试查找不存在的主题"""
    papers = find_papers_by_topic(
        graph_dir=mock_graph_dir,
        topic="quantum_computing"
    )

    assert isinstance(papers, list)
    assert len(papers) == 0


def test_find_related_papers_no_graph_file(tmp_path):
    """测试 graph.json 不存在的情况"""
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    with pytest.raises(FileNotFoundError):
        find_related_papers(
            graph_dir=empty_dir,
            paper_id="p_001_paper",
            depth=1
        )


def test_find_papers_by_topic_no_graph_file(tmp_path):
    """测试 graph.json 不存在的情况"""
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()

    with pytest.raises(FileNotFoundError):
        find_papers_by_topic(
            graph_dir=empty_dir,
            topic="test"
        )


def test_source_file_maps_real_graphify_node_ids_and_loads_once(monkeypatch, tmp_path):
    """带 source_file 的真实 Graphify 节点 ID（如 library_papers_p_*）应可被识别且查询仅加载图谱一次。"""
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    graph_payload = {
        "nodes": [
            {
                "id": "library_papers_p_111111111111_bathymetric_slam",
                "label": "Bathymetric SLAM Paper",
                "norm_label": "bathymetric slam paper",
                "file_type": "paper",
                "source_file": "p_111111111111.md",
            },
            {
                "id": "library_papers_p_222222222222_factor_graph",
                "label": "Factor Graph SLAM",
                "norm_label": "factor graph slam",
                "file_type": "paper",
                "source_file": "p_222222222222.md",
            },
        ],
        "links": [
            {
                "source": "library_papers_p_111111111111_bathymetric_slam",
                "target": "library_papers_p_222222222222_factor_graph",
                "label": "RELATED_TO",
            }
        ],
    }
    (graph_dir / "graph.json").write_text(json.dumps(graph_payload), encoding="utf-8")

    registry_dir = tmp_path / "registry"
    registry_dir.mkdir()
    with PaperRegistry(registry_dir / "papers.db") as registry:
        registry.register_paper(
            paper_id="doi:10.1000/one",
            storage_id="p_111111111111",
            state=PaperState.READY,
            title="Bathymetric SLAM Paper",
            authors=["Ada Lovelace"],
            year=2025,
        )
        registry.register_paper(
            paper_id="doi:10.1000/two",
            storage_id="p_222222222222",
            state=PaperState.READY,
            title="Factor Graph SLAM",
            authors=["Alan Turing"],
            year=2026,
        )

    assert node_storage_id(graph_payload["nodes"][0]) == "p_111111111111"
    assert resolve_paper_graph_node_ids(graph_payload, "p_111111111111") == [
        "library_papers_p_111111111111_bathymetric_slam"
    ]
    assert find_papers_by_topic(graph_dir, "bathymetric") == [
        "library_papers_p_111111111111_bathymetric_slam"
    ]

    load_calls = 0
    original_load = load_graph

    def counting_load(gdir):
        nonlocal load_calls
        load_calls += 1
        return original_load(gdir)

    monkeypatch.setattr("paperbase.cli.commands.query.load_graph", counting_load)
    monkeypatch.setenv("COLUMNS", "140")
    runner = CliRunner()
    rel = runner.invoke(main, ["--base-dir", str(tmp_path), "query", "related", "doi:10.1000/one"])
    assert rel.exit_code == 0, rel.output
    assert "Factor Graph SLAM" in rel.output
    assert "Alan Turing" in rel.output
    assert "doi:10.1000/two" in rel.output
    assert load_calls == 1

    top = runner.invoke(main, ["--base-dir", str(tmp_path), "query", "topic", "factor"])
    assert top.exit_code == 0, top.output
    assert "Factor Graph SLAM" in top.output
    assert "Alan Turing" in top.output
    assert "doi:10.1000/two" in top.output
    assert "2026" in top.output
    assert load_calls == 2


def test_node_storage_id_and_topic_ignore_ref_nodes_even_with_source_file(tmp_path):
    ref_node = {
        "id": "p_abc123456789_ref_1",
        "source_file": "p_abc123456789.md",
        "file_type": "paper",
        "label": "Ref SLAM Paper",
    }
    local_node = {
        "id": "library_papers_p_abc123456789_root",
        "source_file": "p_abc123456789.md",
        "file_type": "paper",
        "label": "Local SLAM Paper",
    }
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "graph.json").write_text(
        json.dumps({"nodes": [ref_node, local_node], "links": []}),
        encoding="utf-8",
    )

    assert node_storage_id(ref_node) is None
    assert node_storage_id(local_node) == "p_abc123456789"
    assert resolve_paper_graph_node_ids(load_graph(graph_dir), "p_abc123456789") == [
        "library_papers_p_abc123456789_root"
    ]
    assert find_papers_by_topic(graph_dir, "SLAM", include_refs=False) == [
        "library_papers_p_abc123456789_root"
    ]
