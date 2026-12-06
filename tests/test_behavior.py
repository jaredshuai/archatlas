"""业务流转与局部状态机：契约解析、模型扫描、防漂移核对与契约保留。

夹具在临时目录里搭一个两模块小仓库：``orders`` 静态 import ``inventory``，
因此跨模块步骤能核成 ``matched``，外部角色与代码里没有的依赖只能是 ``conceptual_only``。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from archatlas.cli import main as cli_main
from archatlas.guide.behavior import (
    MATCH_CONCEPTUAL,
    MATCH_MATCHED,
    MATCH_MISSING,
    BehaviorError,
    analyze_behavior,
    enrich_manifest,
    parse_behavior,
    scan_model,
)
from archatlas.guide.check import run_guide_check
from archatlas.guide.manifest import attach_authored, reject_confirmed
from archatlas.init_gen.cli import read_authored_sections

MODEL = """\
specification {
  element application
  element module
  relationship biz
}

model {
  application shop 'Shop' {
    module orders 'Orders' {
      link repo/orders
      link repo/orders/service.py
    }
    module inventory 'Inventory' {
      link repo/inventory
      link repo/inventory/reservation.py
    }
    orders -[biz]-> inventory 'reserves stock'
  }
}

views {
  view overview {
    title 'Overview'
    include *
  }
}
"""


def _make_repo(tmp_path: Path) -> tuple[Path, Path]:
    """搭出 ``repo/`` 与 ``model.c4``，返回 (model, repo)。"""
    repo = tmp_path / "repo"
    (repo / "orders").mkdir(parents=True)
    (repo / "inventory").mkdir(parents=True)
    (repo / "orders" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "orders" / "service.py").write_text(
        "from inventory.reservation import StockReservation\n", encoding="utf-8"
    )
    (repo / "inventory" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "inventory" / "reservation.py").write_text(
        "class StockReservation:\n    pass\n", encoding="utf-8"
    )
    model = tmp_path / "model.c4"
    model.write_text(MODEL, encoding="utf-8")
    return model, repo


def _document() -> dict:
    """一份三种核对结果都覆盖到的契约：跨模块、外部角色、模型缺失。"""
    return {
        "schemaVersion": "archatlas.guide/0.3",
        "views": [{"id": "overview", "nodeIds": ["module:orders", "module:inventory"]}],
        "nodes": {
            "module:orders": {"id": "module:orders", "displayName": "订单"},
            "module:inventory": {"id": "module:inventory", "displayName": "库存"},
        },
        "flows": [
            {
                "id": "place-order",
                "title": "下单",
                "summary": "订单调用库存",
                "viewId": "overview",
                "lanes": [
                    {"id": "user", "label": "用户", "kind": "actor", "members": []},
                    {"id": "orders", "label": "订单", "kind": "module", "members": ["shop.orders"]},
                    {"id": "inventory", "label": "库存", "kind": "module", "members": ["shop.inventory"]},
                ],
                "steps": [
                    {"seq": 1, "from": "user", "to": "shop.orders", "action": "提交订单", "laneFrom": "user"},
                    {"seq": 2, "from": "shop.orders", "to": "shop.inventory", "action": "预占库存"},
                    {"seq": 3, "from": "shop.orders", "to": "shop.missing", "action": "未知端点"},
                ],
            }
        ],
        "stateMachines": [
            {
                "id": "order-lifecycle",
                "title": "订单状态",
                "entity": "Order",
                "moduleId": "shop.orders",
                "states": [
                    {"id": "placed", "label": "已下单", "kind": "initial"},
                    {"id": "cancelled", "label": "已取消", "kind": "terminal"},
                ],
                "transitions": [{"from": "placed", "to": "cancelled", "event": "cancel_order"}],
            }
        ],
    }


# ---------------------------------------------------------------- 解析


def test_parse_behavior_is_optional_for_0_2_manifests():
    contract = parse_behavior({"schemaVersion": "archatlas.guide/0.2"})

    assert contract.flows == ()
    assert contract.state_machines == ()


def test_parse_behavior_rejects_duplicate_ids_and_bad_enums():
    with pytest.raises(BehaviorError, match="重复的 id"):
        parse_behavior({"flows": [{"id": "f", "title": "a"}, {"id": "f", "title": "b"}]})

    with pytest.raises(BehaviorError, match="kind 必须是"):
        parse_behavior(
            {
                "flows": [
                    {
                        "id": "f",
                        "title": "a",
                        "lanes": [{"id": "l", "kind": "planet"}],
                    }
                ]
            }
        )

    with pytest.raises(BehaviorError, match="不存在的泳道"):
        parse_behavior(
            {
                "flows": [
                    {
                        "id": "f",
                        "title": "a",
                        "steps": [{"seq": 1, "from": "a", "to": "b", "action": "x", "laneFrom": "l"}],
                    }
                ]
            }
        )


def test_parse_behavior_rejects_transition_to_unknown_state():
    with pytest.raises(BehaviorError, match="不存在的状态"):
        parse_behavior(
            {
                "stateMachines": [
                    {
                        "id": "m",
                        "title": "t",
                        "entity": "E",
                        "states": [{"id": "a", "kind": "initial"}],
                        "transitions": [{"from": "a", "to": "b", "event": "go"}],
                    }
                ]
            }
        )


def test_parse_behavior_defaults_evidence_to_inferred():
    contract = parse_behavior({"flows": [{"id": "f", "title": "a"}]})

    assert contract.flows[0].evidence == "inferred"


# ---------------------------------------------------------------- 模型扫描


def test_scan_model_reads_nested_elements_links_and_views(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)

    facts = scan_model(model.read_text(encoding="utf-8"))

    assert set(facts.elements) == {"shop", "shop.orders", "shop.inventory"}
    assert facts.elements["shop.orders"].parent == "shop"
    assert facts.elements["shop.orders"].links == ("repo/orders", "repo/orders/service.py")
    assert facts.views == ("overview",)


# ---------------------------------------------------------------- 核对


def test_analyze_behavior_marks_matched_conceptual_and_missing(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)

    report = analyze_behavior(_document(), model)

    assert report.match_of("place-order", 1) == MATCH_CONCEPTUAL  # 外部角色
    assert report.match_of("place-order", 2) == MATCH_MATCHED  # orders import inventory
    assert report.match_of("place-order", 3) == MATCH_MISSING
    assert [finding.kind for finding in report.hard_findings] == ["missing_element"]
    assert any(finding.step_seq == 3 for finding in report.hard_findings)


def test_analyze_behavior_flags_empty_non_actor_lane(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)
    document = _document()
    document["flows"][0]["lanes"].append(
        {"id": "ghost", "label": "空泳道", "kind": "module", "members": []}
    )

    report = analyze_behavior(document, model)

    assert any(
        "ghost" in finding.message and "没有成员" in finding.message
        for finding in report.hard_findings
    )


def test_analyze_behavior_missing_lane_member_is_missing_in_model(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)
    document = _document()
    document["flows"][0]["lanes"].append(
        {"id": "ghost", "label": "幽灵", "kind": "module", "members": ["shop.ghost"]}
    )
    # 指向一个成员不在 model.c4 里的泳道：以前会被降级成 conceptual_only。
    document["flows"][0]["steps"][1]["to"] = "ghost"

    report = analyze_behavior(document, model)

    assert report.match_of("place-order", 2) == MATCH_MISSING
    assert any(
        finding.step_seq == 2 and finding.kind == "missing_element"
        for finding in report.hard_findings
    )


def test_analyze_behavior_checks_state_machine_mount_and_view(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)
    document = _document()
    document["stateMachines"][0]["moduleId"] = "shop.unknown"
    document["stateMachines"][0]["viewId"] = "nope"

    report = analyze_behavior(document, model)

    kinds = {(finding.kind, finding.machine_id) for finding in report.findings}
    assert ("missing_element", "order-lifecycle") in kinds
    assert ("unknown_view", "order-lifecycle") in kinds


def test_enrich_manifest_writes_match_labels_without_mutating_input(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)
    document = _document()
    report = analyze_behavior(document, model)

    enriched = enrich_manifest(document, report)

    steps = enriched["flows"][0]["steps"]
    assert steps[1]["observedMatch"] == MATCH_MATCHED
    assert steps[1]["fromLabel"] == "订单"
    assert steps[1]["toNodeId"] == "module:inventory"
    machine = enriched["stateMachines"][0]
    assert machine["mountNodeIds"] == ["module:orders"]
    assert machine["mountViewIds"] == ["overview"]
    assert enriched["behavior"]["hardFindings"] == 1
    # 原始文档不被改写。
    assert "observedMatch" not in document["flows"][0]["steps"][1]


# ---------------------------------------------------------------- 契约保留


def test_attach_authored_keeps_sections_and_rejects_confirmed(tmp_path: Path):
    document = {"schemaVersion": "archatlas.guide/0.2", "views": []}
    authored = {
        "flows": [{"id": "f", "title": "t", "evidence": "declared"}],
        "stateMachines": [],
    }

    attach_authored(document, authored)

    assert document["flows"][0]["id"] == "f"
    assert document["stateMachines"] == []

    confirmed = {"flows": [{"id": "f", "title": "t", "evidence": "confirmed"}]}
    with pytest.raises(ValueError, match="confirmed"):
        reject_confirmed({**confirmed})


def test_read_authored_sections_only_reads_behavior_fields(tmp_path: Path):
    guide = tmp_path / "guide-manifest.json"
    guide.write_text(
        json.dumps({"flows": [{"id": "f", "title": "t"}], "views": [], "nodes": {}}),
        encoding="utf-8",
    )

    assert read_authored_sections(guide) == {"flows": [{"id": "f", "title": "t"}]}
    assert read_authored_sections(None) == {}
    assert read_authored_sections(tmp_path / "missing.json") == {}


# ---------------------------------------------------------------- CLI


def test_guide_check_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    model, _repo = _make_repo(tmp_path)
    guide = tmp_path / "guide-manifest.json"

    guide.write_text(json.dumps(_document()), encoding="utf-8")
    # missing_in_model 是硬漂移：退出码 2。
    assert run_guide_check(model, guide, "json") == 2

    clean = _document()
    clean["flows"][0]["steps"] = clean["flows"][0]["steps"][:2]
    guide.write_text(json.dumps(clean), encoding="utf-8")
    capsys.readouterr()
    assert run_guide_check(model, guide, "json") == 0
    assert json.loads(capsys.readouterr().out)["hardFindings"] == 0

    guide.write_text(json.dumps({"flows": [{"id": "f", "title": "t", "steps": [{"seq": 1}]}]}), encoding="utf-8")
    assert run_guide_check(model, guide, "markdown") == 1


def test_cli_dispatches_guide_check(tmp_path: Path):
    model, _repo = _make_repo(tmp_path)
    clean = _document()
    clean["flows"][0]["steps"] = clean["flows"][0]["steps"][:2]
    guide = tmp_path / "guide-manifest.json"
    guide.write_text(json.dumps(clean), encoding="utf-8")

    assert cli_main(["guide-check", "--model", str(model), "--guide", str(guide), "--format", "json"]) == 0
