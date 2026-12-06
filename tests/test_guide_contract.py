"""三层控密契约：guide-manifest、密度门禁、环与上帝模块。

夹具只用公开的 mini-shop 和内存里的虚构模块名。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from archatlas.drift_checker.observed import ImportEvidence
from archatlas.guide.budget import (
    evaluate_budget,
    extract_view_bodies,
    find_partial_expansion,
    lint_tagged_views,
    lint_view_predicate,
)
from archatlas.guide.diagnostics import (
    classify_drift,
    fan_in_threshold,
    find_god_modules,
    parse_forbid_directives,
    reverse_edges,
    strongly_connected_components,
)
from archatlas.guide.layered import project_layered, render_layered_c4
from archatlas.guide.manifest import SCHEMA_VERSION, reject_confirmed
from archatlas.init_gen.generator import Draft, EdgeCandidate, ModuleCandidate

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"


def _init_layered(repo: Path, out: Path) -> subprocess.CompletedProcess[str]:
    """在复制出来的公开夹具上跑 ``init --layered``。"""
    return subprocess.run(
        [sys.executable, "-m", "archatlas.init_gen", "--repo", str(repo), "--out", str(out), "--layered"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _copy_shop(tmp_path: Path) -> Path:
    """复制 mini-shop，去掉已有模型，当作还没接入的仓库。"""
    repo = tmp_path / "mini-shop"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("arch", "__pycache__"))
    return repo


def _evidence() -> ImportEvidence:
    """虚构的一条 import 证据，只给不落盘的投影测试用。"""
    return ImportEvidence("m00/a.py", 1, "import m00", "m00")


def _draft(modules: list[ModuleCandidate], edges: list[EdgeCandidate]) -> Draft:
    """组装一份不扫描真实目录的草稿。源码路径都只有两段，不会去探测子目录。"""
    return Draft(Path("."), modules, edges, [], [], [], [])


def test_layered_init_writes_manifest_and_keeps_zero_drift(tmp_path: Path):
    repo = _copy_shop(tmp_path)
    out = repo / "arch" / "model.c4"

    process = _init_layered(repo, out)

    assert process.returncode == 0, process.stderr
    assert "self_check=no drift" in process.stdout
    assert "STATUS: CANDIDATE" in out.read_text(encoding="utf-8")
    manifest_path = repo / "arch" / "guide-manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schemaVersion"] == SCHEMA_VERSION
    assert manifest["predicateLint"] == []
    assert manifest["diagnostics"]["drift"] == {
        "undeclared": 0,
        "missing": 0,
        "forbidden": 0,
        "undeclaredEdges": [],
        "missingEdges": [],
        "forbiddenEdges": [],
    }
    assert manifest["diagnostics"]["cycles"] == []
    assert [item["id"] for item in manifest["diagnostics"]["godModules"]] == ["module:shared"]
    overview = next(view for view in manifest["views"] if view["id"] == "overview")
    assert overview["layer"] == "overview"
    assert overview["narrationEvidence"] == "inferred"
    assert overview["nodeBudget"]["passed"] is True
    assert overview["nodeBudget"]["actualNodes"] == 6
    assert overview["nodeBudget"]["actualEdges"] == 8
    assert overview["nodeBudget"]["containerCounts"] is True
    assert overview["nodeIds"]
    assert any(node_id.startswith("app:") for node_id in overview["nodeIds"])
    assert all("nodeIds" in view for view in manifest["views"])
    for view in manifest["views"]:
        if view["layer"] != "module":
            continue
        assert view["nodeBudget"]["passed"] is True
        assert view["nodeBudget"]["actualNodes"] <= 8
        assert view["nodeBudget"]["actualEdges"] <= 8
        assert all(edge["kind"] == "biz" for edge in view["edges"])
    story = next(view for view in manifest["views"] if view["layer"] == "story")
    assert story["id"] == "story_pending"
    assert story["narrationEvidence"] == "inferred"
    text = json.dumps(manifest, ensure_ascii=False)
    assert '"evidence": "confirmed"' not in text
    assert '"narrationEvidence": "confirmed"' not in text
    assert '"sourceEvidence": "confirmed"' not in text
    model = out.read_text(encoding="utf-8")
    assert "\ndynamic view " not in model
    assert not any(line.strip().startswith("dynamic view ") for line in model.splitlines())
    assert "include **" not in model
    assert "include -> *" not in model
    assert "archatlas:layer=overview" in model
    assert "exclude * -> * where kind is detail" in model
    view_ids = [view_id for view_id, _body in extract_view_bodies(model)]
    manifest_ids = [view["id"] for view in manifest["views"] if view["id"] != "story_pending"]
    assert view_ids == manifest_ids


def test_default_init_does_not_write_guide(tmp_path: Path):
    repo = _copy_shop(tmp_path)
    out = repo / "arch" / "model.c4"
    process = subprocess.run(
        [sys.executable, "-m", "archatlas.init_gen", "--repo", str(repo), "--out", str(out)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert process.returncode == 0, process.stderr
    assert not (repo / "arch" / "guide-manifest.json").exists()
    assert "guide=" not in process.stdout


def test_guide_requires_layered_flag(tmp_path: Path):
    repo = _copy_shop(tmp_path)
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "archatlas.init_gen",
            "--repo",
            str(repo),
            "--out",
            str(tmp_path / "model.c4"),
            "--guide",
            str(tmp_path / "guide.json"),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert process.returncode == 1
    assert "--guide" in process.stderr


def test_overview_over_budget_is_reported_not_hidden():
    modules = [
        ModuleCandidate(f"m{index:02d}", 1, [f"m{index:02d}/a.py"], [f"m{index:02d}/a.py"]) for index in range(10)
    ]
    edges = [EdgeCandidate(f"m{index:02d}", "m00", [_evidence()]) for index in range(1, 10)]
    projection = project_layered(_draft(modules, edges), "application")

    overview = next(view for view in projection.views if view.layer == "overview")
    assert overview.budget.passed is False
    assert overview.budget.actual_nodes == 11
    assert overview.omitted == ()
    module_views = [view for view in projection.views if view.layer == "module"]
    assert module_views
    assert all(view.budget.passed and view.budget.actual_nodes <= 8 for view in module_views)


def test_module_view_drops_neighbor_to_neighbor_edges():
    modules = [ModuleCandidate(name, 1, [f"{name}/a.py"], [f"{name}/a.py"]) for name in ("hub", "left", "right")]
    edges = [
        EdgeCandidate("hub", "left", [_evidence()]),
        EdgeCandidate("hub", "right", [_evidence()]),
        EdgeCandidate("left", "right", [_evidence()]),
    ]
    draft = _draft(modules, edges)
    projection = project_layered(draft, "application")

    hub = next(view for view in projection.views if view.id == "module_hub")
    pairs = {(edge.source, edge.target) for edge in hub.edges}
    assert ("module:hub", "module:left") in pairs
    assert ("module:hub", "module:right") in pairs
    assert ("module:left", "module:right") not in pairs
    text = render_layered_c4(draft, "application", Path("model.c4"))
    assert "exclude application.left -> application.right" in text
    assert lint_tagged_views(text) == []


def test_detail_edge_fails_human_layer_budget():
    result = evaluate_budget("module", ["module:a", "module:b"], [("module:a", "module:b", "detail")])

    assert result.passed is False
    assert any("detail" in item for item in result.violations)


def test_audit_layer_is_exempt_from_node_cap():
    nodes = [f"module:m{index}" for index in range(12)]
    result = evaluate_budget("audit", nodes, [])

    assert result.passed is True
    assert result.max_nodes is None
    assert result.actual_nodes == 12


def test_predicate_lint_rejects_descendant_plus_neighbor_and_missing_detail_exclude():
    body = """
    // archatlas:layer=module
    include **
    include -> *
    include A
    include A.a1
    """

    findings = lint_view_predicate("module_a", "module", body)

    assert any("子孙" in item for item in findings)
    assert any("detail" in item for item in findings)
    assert find_partial_expansion("module_a", body)


def test_predicate_lint_ignores_untagged_and_comments():
    source = """
    views {
      view index {
        include **
        include -> *
      }
      view overview {
        // archatlas:layer=overview
        // include **
        // include -> *
        include application
        include application.*
        exclude * -> * where kind is detail
      }
    }
    """

    assert lint_tagged_views(source) == []


def test_scc_reverse_edges_and_god_modules():
    nodes = ["a", "b", "c", "d"]
    edges = [("a", "b"), ("b", "c"), ("c", "a"), ("d", "d"), ("a", "d")]

    assert strongly_connected_components(nodes, edges) == [["a", "b", "c"], ["d"]]
    assert reverse_edges(nodes, edges) == [("a", "b"), ("b", "c"), ("c", "a"), ("d", "d")]
    assert strongly_connected_components(["a", "b"], [("a", "b")]) == []
    assert reverse_edges(["a", "b"], [("a", "b")]) == []
    gods = find_god_modules(["hub", "a", "b", "c", "d"], [("a", "hub"), ("b", "hub"), ("c", "hub"), ("d", "hub")])
    assert gods == [{"name": "hub", "inDegree": 4, "threshold": fan_in_threshold(5), "evidence": "observed"}]
    assert find_god_modules(["a", "b"], [("a", "b")]) == []


def test_forbid_directive_counts_only_edges_that_exist_in_code():
    text = """
    model { }
    // archatlas:forbid inventory -> payments
    // not a directive: archatlas:forbid a -> b
    """

    forbidden = parse_forbid_directives(text)
    stats = classify_drift(
        undeclared=[("inventory", "payments")],
        missing=[("orders", "shared")],
        matched=[("orders", "inventory")],
        forbidden=forbidden,
    )

    assert forbidden == {("inventory", "payments")}
    assert stats["forbidden"] == 1
    assert stats["undeclared"] == 1
    assert stats["missing"] == 1
    assert stats["forbiddenEdges"][0]["evidence"] == "observed"
    assert stats["missingEdges"][0]["evidence"] == "declared"


def test_reject_confirmed_evidence():
    with pytest.raises(ValueError, match="confirmed"):
        reject_confirmed({"nodes": {"module:a": {"evidence": "confirmed"}}})


def test_render_marks_candidate_and_not_confirmed_status(tmp_path: Path):
    modules = [ModuleCandidate("orders", 1, ["orders/a.py"], ["orders/a.py"])]
    edges = [EdgeCandidate("orders", "payments", [_evidence()])]
    modules.append(ModuleCandidate("payments", 1, ["payments/a.py"], ["payments/a.py"]))
    text = render_layered_c4(_draft(modules, edges), "shop", tmp_path / "arch" / "model.c4")

    assert "STATUS: CANDIDATE" in text
    assert "requires human confirmation" in text
    assert "evidence_layer: confirmed" not in text
    assert "size xl" in text
    assert "textSize lg" in text
    specification = text.split("model {", 1)[0]
    assert specification.count("size lg") == 1
    assert "textSize md" in specification
    assert "-[biz]->" in text
    assert lint_tagged_views(text) == []
