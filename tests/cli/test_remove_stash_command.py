"""测试 remove 命令的视觉审计缓存 stash 行为"""

import pytest
from click.testing import CliRunner

from paperbase.cli.main import main
from paperbase.core.manifest import save_manifest
from paperbase.core.paths import PaperPaths
from paperbase.core.registry import PaperRegistry
from paperbase.schemas.manifest import ManifestSchema, PaperState

AUDIT_ID = "abcdef123456-abcdef123456-1"


def _register_paper(tmp_path, paper_id: str, storage_id: str) -> None:
    registry_path = tmp_path / "registry" / "papers.db"
    registry_path.parent.mkdir(exist_ok=True)
    with PaperRegistry(registry_path) as registry:
        registry.register_paper(
            paper_id=paper_id,
            storage_id=storage_id,
            state=PaperState.NORMALIZED,
            title="Paper to remove",
        )


def _make_audit_dir(paths: PaperPaths) -> None:
    audit_dir = paths.paper_dir / ".visual-auto-audit" / AUDIT_ID
    audit_dir.mkdir(parents=True)
    (audit_dir / "result.json").write_text('{"state": "completed"}', encoding="utf-8")


def _invoke_remove(tmp_path, identifier: str, *options: str, user_input: str | None = None):
    # COLUMNS 调大避免 rich 换行截断输出中较长的 stash 路径
    return CliRunner().invoke(
        main,
        ["--base-dir", str(tmp_path), "remove", identifier, "--yes", *options],
        input=user_input,
        env={"COLUMNS": "400"},
    )


def test_remove_stashes_visual_auto_audit_directory(tmp_path):
    paper_id = "doi:10.1234/remove-stash"
    paths = PaperPaths(storage_id="p_stash000001", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")
    _make_audit_dir(paths)
    _register_paper(tmp_path, paper_id, paths.storage_id)

    stash_target = tmp_path / "library" / "audits-stash" / paths.storage_id

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 0, result.output
    assert not paths.paper_dir.exists()
    stashed_result = stash_target / AUDIT_ID / "result.json"
    assert stashed_result.read_text(encoding="utf-8") == '{"state": "completed"}'
    assert str(stash_target) in result.output
    assert "重摄入同一 PDF 前" in result.output
    assert f"library/papers/{paths.storage_id}/.visual-auto-audit" in result.output
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper_id) is None


def test_remove_stash_appends_suffix_when_target_exists(tmp_path):
    paper_id = "doi:10.1234/remove-stash-suffix"
    paths = PaperPaths(storage_id="p_stash000002", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")
    _make_audit_dir(paths)
    _register_paper(tmp_path, paper_id, paths.storage_id)

    stash_root = tmp_path / "library" / "audits-stash"
    existing_stash = stash_root / paths.storage_id
    existing_stash.mkdir(parents=True)
    (existing_stash / "keep.txt").write_text("previous stash", encoding="utf-8")

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 0, result.output
    assert not paths.paper_dir.exists()
    assert (existing_stash / "keep.txt").read_text(encoding="utf-8") == "previous stash"
    new_stash = stash_root / f"{paths.storage_id}-2"
    assert (new_stash / AUDIT_ID / "result.json").exists()
    assert str(new_stash) in result.output


def test_remove_without_visual_auto_audit_keeps_previous_behavior(tmp_path):
    paper_id = "doi:10.1234/remove-stash-none"
    paths = PaperPaths(storage_id="p_stash000003", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")
    _register_paper(tmp_path, paper_id, paths.storage_id)

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 0, result.output
    assert not paths.paper_dir.exists()
    assert not (tmp_path / "library" / "audits-stash").exists()
    assert "视觉审计" not in result.output
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper_id) is None


def test_remove_skips_stash_for_symlinked_audit_directory(tmp_path):
    paper_id = "doi:10.1234/remove-stash-link"
    paths = PaperPaths(storage_id="p_stash000004", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")

    real_audit = tmp_path / "audit-real"
    real_audit.mkdir()
    (real_audit / "result.json").write_text('{"state": "completed"}', encoding="utf-8")
    audit_dir = paths.paper_dir / ".visual-auto-audit"
    try:
        audit_dir.symlink_to(real_audit, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not available on this platform")

    _register_paper(tmp_path, paper_id, paths.storage_id)

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 0, result.output
    assert not paths.paper_dir.exists()
    assert not (tmp_path / "library" / "audits-stash").exists()
    assert "视觉审计缓存已保留" not in result.output
    assert (real_audit / "result.json").exists()


def test_stash_failure_does_not_block_removal(monkeypatch, tmp_path):
    """审计缓存移动失败时仅打印警告，删除流程继续完成。"""
    paper_id = "doi:10.1234/remove-stash-failure"
    paths = PaperPaths(storage_id="p_stash000009", base_dir=tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Canonical paper", encoding="utf-8")
    _make_audit_dir(paths)
    _register_paper(tmp_path, paper_id, paths.storage_id)

    def _raise_move(*args, **kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr("paperbase.cli.commands.remove.shutil.move", _raise_move)

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 0, result.output
    assert not paths.paper_dir.exists()
    assert "视觉审计缓存暂存失败" in result.output
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper_id) is None


@pytest.mark.parametrize("use_storage_id", [True, False], ids=["storage-id", "paper-id"])
@pytest.mark.parametrize("has_registry", [False, True], ids=["no-registry", "registry-miss"])
def test_remove_unregistered_blocked_paper_stashes_audit(tmp_path, use_storage_id, has_registry):
    paper_id = "doi:10.1234/blocked"
    paths = PaperPaths("p_blocked000001", tmp_path)
    paths.create_directories()
    paths.paper_md.write_text("# Unregistered paper", encoding="utf-8")
    save_manifest(
        ManifestSchema(paper_id=paper_id, storage_id=paths.storage_id, state=PaperState.BLOCKED),
        paths.manifest_json,
    )
    _make_audit_dir(paths)
    visual_run = paths.paper_dir / ".visual-runs" / "run-1"
    visual_run.mkdir(parents=True)
    (visual_run / "result.json").write_text("{}", encoding="utf-8")
    if has_registry:
        _register_paper(tmp_path, "doi:10.1234/keep", "p_keep")

    identifier = paths.storage_id if use_storage_id else paper_id
    result = _invoke_remove(tmp_path, identifier, "-i", user_input=f"{paper_id}\n")

    assert result.exit_code == 0, result.output
    assert f"请输入 Paper ID {paper_id}" in result.output
    assert "状态: blocked" in result.output
    assert "更新知识图谱" not in result.output
    assert "paperbase graph update --force" not in result.output
    assert not paths.paper_dir.exists()
    assert not paths.paper_md.exists()
    assert not visual_run.exists()
    stash_target = tmp_path / "library" / "audits-stash" / paths.storage_id
    assert (stash_target / AUDIT_ID / "result.json").is_file()
    assert not (stash_target / ".visual-runs").exists()
    assert not (tmp_path / "index" / "fts.db").exists()
    registry_path = tmp_path / "registry" / "papers.db"
    assert registry_path.exists() == has_registry
    if has_registry:
        with PaperRegistry(registry_path) as registry:
            assert registry.get_paper("doi:10.1234/keep") is not None


@pytest.mark.parametrize("manifest_content", [None, "{invalid json"], ids=["missing", "corrupt"])
def test_remove_residue_without_readable_manifest_uses_storage_id(tmp_path, manifest_content):
    paths = PaperPaths("p_residue000001", tmp_path)
    paths.create_directories()
    _make_audit_dir(paths)
    if manifest_content is not None:
        paths.manifest_json.write_text(manifest_content, encoding="utf-8")

    rejected = _invoke_remove(tmp_path, paths.storage_id, "-i", user_input="wrong-id\n")
    assert rejected.exit_code == 1, rejected.output
    assert paths.paper_dir.is_dir()
    assert not (tmp_path / "library" / "audits-stash").exists()

    result = _invoke_remove(
        tmp_path, paths.storage_id, "--interactive", user_input=f"{paths.storage_id}\n"
    )

    assert result.exit_code == 0, result.output
    assert "Paper ID: N/A" in result.output
    assert f"请输入 Storage ID {paths.storage_id}" in result.output
    assert not paths.paper_dir.exists()
    stash_target = tmp_path / "library" / "audits-stash" / paths.storage_id
    assert (stash_target / AUDIT_ID / "result.json").is_file()


@pytest.mark.parametrize(
    "identifier", ["p_", "non_p_dir", "doi:10.1234/non-p", "p_child/../p_keep", r"p_child\..\p_keep"]
)
def test_remove_rejects_non_storage_directories_and_traversal(tmp_path, identifier):
    papers_dir = tmp_path / "library" / "papers"
    bare_p_dir = papers_dir / "p_"
    bare_p_dir.mkdir(parents=True)
    non_p_dir = papers_dir / "non_p_dir"
    non_p_dir.mkdir(parents=True)
    save_manifest(
        ManifestSchema(
            paper_id="doi:10.1234/non-p", storage_id=non_p_dir.name, state=PaperState.BLOCKED
        ),
        non_p_dir / "manifest.json",
    )
    (papers_dir / "p_child").mkdir()
    keep_dir = papers_dir / "p_keep"
    keep_dir.mkdir()

    result = _invoke_remove(tmp_path, identifier)

    assert result.exit_code == 1, result.output
    assert f"❌ 论文不存在: {identifier}" in result.output
    assert bare_p_dir.is_dir()
    assert non_p_dir.is_dir()
    assert keep_dir.is_dir()


def _create_linked_paper_dir(tmp_path, paper_id: str, storage_id: str = "p_linked000001"):
    paths = PaperPaths(storage_id, tmp_path)
    paths.paper_dir.parent.mkdir(parents=True)
    target = tmp_path / "linked-target"
    target.mkdir()
    save_manifest(
        ManifestSchema(paper_id=paper_id, storage_id=paths.storage_id, state=PaperState.BLOCKED),
        target / "manifest.json",
    )
    paths.paper_md.write_text("# Keep canonical", encoding="utf-8")
    try:
        paths.paper_dir.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not available on this platform")
    return paths, target


def test_remove_rejects_linked_registered_paper_directory(tmp_path):
    paper_id = "doi:10.1234/linked"
    paths, target = _create_linked_paper_dir(tmp_path, paper_id)
    _register_paper(tmp_path, paper_id, paths.storage_id)

    result = _invoke_remove(tmp_path, paper_id)

    assert result.exit_code == 1, result.output
    assert "拒绝删除链接或重解析点" in result.output
    assert paths.paper_dir.is_symlink()
    assert paths.paper_md.is_file()
    assert (target / "manifest.json").is_file()
    with PaperRegistry(tmp_path / "registry" / "papers.db") as registry:
        assert registry.get_paper(paper_id) is not None


@pytest.mark.parametrize(
    ("use_storage_id", "expected_error"),
    [(True, "拒绝删除链接或重解析点"), (False, "论文不存在: doi:10.1234/linked")],
    ids=["storage-id", "manifest"],
)
def test_remove_rejects_linked_unregistered_paper_directory(
    tmp_path, use_storage_id, expected_error
):
    paper_id = "doi:10.1234/linked"
    paths, target = _create_linked_paper_dir(tmp_path, paper_id)
    identifier = paths.storage_id if use_storage_id else paper_id

    result = _invoke_remove(tmp_path, identifier)

    assert result.exit_code == 1, result.output
    assert expected_error in result.output
    assert paths.paper_dir.is_symlink()
    assert paths.paper_md.is_file()
    assert (target / "manifest.json").is_file()
