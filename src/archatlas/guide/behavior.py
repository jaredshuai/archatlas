"""业务流转（``flows``）与局部状态机（``stateMachines``）的契约解析与防漂移校验。

这两段契约是 ``guide-manifest.json`` 在 ``archatlas.guide/0.3`` 里的可选扩展：

- ``flows`` 描述一条真实业务链路的分步流程，带角色/子系统泳道；
- ``stateMachines`` 描述某个模块内部实体的状态迁移，挂在模块或视图上。

两条硬规则：

1. **引用必须存在**。步骤的起止端点、泳道成员、状态机挂载的模块，都必须能在
   ``model.c4`` 里找到；只有 ``kind = actor`` 的外部角色泳道允许指向模型之外的元素。
   元素改名后行为图不会静默脱节，而是报成一条明确的对账结论。
2. **证据不伪造**。步骤的 ``observedMatch`` 只做只读核对：起止两端落在不同模块时，
   看代码里是否真的有这条静态依赖；没有就说 ``conceptual_only``，绝不补成 ``matched``。

模型侧用**宽容扫描**而不是对账器那套严格子集：对账器要的是「宁可报错不可漏读」，
行为视图只需要「元素、视图、link」三样事实，用同一套子集会把带自定义元素种子的
合法模型判成解析错误。扫描漏读元素只会让校验报「引用缺失」（假阳性方向），
不会把缺失的引用判成存在。
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import Token, resolve_link_path, tokenize
from archatlas.drift_checker.observed import ObservedGraph, extract_observed
from archatlas.guide.budget import extract_view_bodies

#: 泳道种类：外部角色、业务子系统、模块。
LANE_KINDS = frozenset({"actor", "system", "module"})

#: 步骤种类：同步调用、异步消息、返回、事件。
STEP_KINDS = frozenset({"sync", "async", "return", "event"})

#: 状态种类：初态、常规态、终态、异常态。
STATE_KINDS = frozenset({"initial", "normal", "terminal", "error"})

#: 端点与模型的核对结论。
MATCH_MATCHED = "matched"
MATCH_CONCEPTUAL = "conceptual_only"
MATCH_MISSING = "missing_in_model"

#: 契约里允许的证据级别。``confirmed`` 只能由人写入，本模块自己从不写。
EVIDENCE_LEVELS = frozenset({"observed", "declared", "inferred", "confirmed"})

#: LikeC4 元素体里出现的属性关键字。其余的「词 词」按嵌套元素处理。
_PROPERTY_KEYWORDS = frozenset(
    {"description", "technology", "link", "tags", "note", "notes", "sponsor", "owner"}
)


class BehaviorError(Exception):
    """行为视图契约本身不合法（缺字段、类型不对、枚举越界）。"""


@dataclass(frozen=True)
class FlowLane:
    """一条泳道：角色、业务子系统或模块。"""

    id: str
    label: str
    kind: str
    members: tuple[str, ...]

    @property
    def external(self) -> bool:
        """外部角色泳道：成员可以指向模型之外的元素，不参与模型存在性校验。"""
        return self.kind == "actor"


@dataclass(frozen=True)
class FlowStep:
    """一个有序步骤。``source``/``target`` 先按模型元素全限定名解析，再按泳道 id 解析。"""

    seq: int
    source: str
    target: str
    action: str
    note: str | None = None
    lane_from: str | None = None
    lane_to: str | None = None
    kind: str | None = None


@dataclass(frozen=True)
class Flow:
    """一条业务流转。"""

    id: str
    title: str
    summary: str
    evidence: str
    view_id: str | None
    lanes: tuple[FlowLane, ...]
    steps: tuple[FlowStep, ...]


@dataclass(frozen=True)
class MachineState:
    """状态机里的一个状态。"""

    id: str
    label: str
    kind: str
    note: str | None = None


@dataclass(frozen=True)
class MachineTransition:
    """状态之间的一次迁移。"""

    source: str
    target: str
    event: str
    guard: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class StateMachine:
    """挂在某个模块或视图下的局部状态机。"""

    id: str
    title: str
    entity: str
    summary: str
    evidence: str
    module_id: str | None
    view_id: str | None
    states: tuple[MachineState, ...]
    transitions: tuple[MachineTransition, ...]


@dataclass(frozen=True)
class BehaviorContract:
    """解析后的行为视图契约。"""

    flows: tuple[Flow, ...] = ()
    state_machines: tuple[StateMachine, ...] = ()


@dataclass(frozen=True)
class BehaviorFinding:
    """一条防漂移结论。``hard`` 为真表示契约引用在模型里找不到，必须修。"""

    kind: str
    message: str
    hard: bool = True
    flow_id: str | None = None
    step_seq: int | None = None
    machine_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"kind": self.kind, "message": self.message, "hard": self.hard}
        if self.flow_id is not None:
            payload["flowId"] = self.flow_id
        if self.step_seq is not None:
            payload["stepSeq"] = self.step_seq
        if self.machine_id is not None:
            payload["stateMachineId"] = self.machine_id
        return payload


@dataclass(frozen=True)
class BehaviorReport:
    """一次行为视图核对的完整结果。"""

    findings: tuple[BehaviorFinding, ...] = ()
    observed_match: Mapping[tuple[str, int], str] = field(default_factory=dict)

    @property
    def hard_findings(self) -> tuple[BehaviorFinding, ...]:
        return tuple(item for item in self.findings if item.hard)

    @property
    def has_drift(self) -> bool:
        """存在引用缺失时才算漂移：概念步骤缺静态依赖是事实，不是错误。"""
        return bool(self.hard_findings)

    def match_of(self, flow_id: str, seq: int) -> str:
        return self.observed_match.get((flow_id, seq), MATCH_CONCEPTUAL)

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings": [item.to_dict() for item in self.findings],
            "hardFindings": len(self.hard_findings),
            "observedMatch": [
                {"flowId": flow_id, "stepSeq": seq, "match": match}
                for (flow_id, seq), match in sorted(self.observed_match.items())
            ],
        }


@dataclass(frozen=True)
class ModelElement:
    """模型里的一个元素。"""

    fqn: str
    kind: str
    name: str
    links: tuple[str, ...]
    parent: str | None = None


@dataclass(frozen=True)
class ModelFacts:
    """模型侧的事实：元素、视图 id。"""

    elements: dict[str, ModelElement]
    views: tuple[str, ...]


# ---------------------------------------------------------------- 模型扫描


def scan_model(source: str) -> ModelFacts:
    """从 LikeC4 源码里扫出元素与视图 id。

    只取三样事实：元素全限定名、元素自己的 ``link``、视图 id。
    """
    tokens = tokenize(source)
    elements: dict[str, ModelElement] = {}
    index = 0
    length = len(tokens)
    while index < length:
        token = tokens[index]
        if token.kind == "word" and token.text == "model":
            brace = index + 1
            if brace < length and tokens[brace].kind == "brace" and tokens[brace].text == "{":
                _scan_scope(tokens, brace + 1, "", elements)
                index = brace
        index += 1
    views = tuple(view_id for view_id, _body in extract_view_bodies(source))
    return ModelFacts(elements=elements, views=views)


def _scan_scope(
    tokens: list[Token],
    index: int,
    scope: str,
    elements: dict[str, ModelElement],
) -> int:
    """扫描一个作用域内的元素声明，返回闭合花括号之后的位置。"""
    length = len(tokens)
    while index < length:
        token = tokens[index]
        if token.kind == "brace":
            if token.text == "}":
                return index + 1
            index = _skip_block(tokens, index)
            continue
        if token.kind != "word":
            index += 1
            continue
        if token.text == "link":
            index = _skip_link(tokens, index + 1)
            continue
        if token.text in _PROPERTY_KEYWORDS:
            index = _skip_property_value(tokens, index + 1)
            continue
        # 「种类 名字」是一个元素声明；关系箭头由下一轮跳过。
        nxt = index + 1
        if nxt >= length or tokens[nxt].kind != "word":
            index += 1
            continue
        kind = token.text
        name = tokens[nxt].text
        fqn = f"{scope}.{name}" if scope else name
        cursor = nxt + 1
        if cursor < length and tokens[cursor].kind == "string":
            cursor += 1  # 标题
        links: list[str] = []
        if cursor < length and tokens[cursor].kind == "brace" and tokens[cursor].text == "{":
            cursor = _scan_body(tokens, cursor + 1, fqn, elements, links)
        elements[fqn] = ModelElement(
            fqn=fqn, kind=kind, name=name, links=tuple(links), parent=scope or None
        )
        index = cursor
    return index


def _scan_body(
    tokens: list[Token],
    index: int,
    scope: str,
    elements: dict[str, ModelElement],
    links: list[str],
) -> int:
    """扫描元素体：收集 ``link``，并递归登记嵌套元素。"""
    length = len(tokens)
    while index < length:
        token = tokens[index]
        if token.kind == "brace":
            if token.text == "}":
                return index + 1
            index = _skip_block(tokens, index)
            continue
        if token.kind != "word":
            index += 1
            continue
        if token.text == "link":
            value = _read_link(tokens, index + 1)
            if value is not None:
                links.append(value)
            index += 2
            continue
        if token.text in _PROPERTY_KEYWORDS:
            index = _skip_property_value(tokens, index + 1)
            continue
        nxt = index + 1
        if nxt >= length or tokens[nxt].kind != "word":
            index += 1
            continue
        name = tokens[nxt].text
        fqn = f"{scope}.{name}"
        cursor = nxt + 1
        if cursor < length and tokens[cursor].kind == "string":
            cursor += 1
        nested_links: list[str] = []
        if cursor < length and tokens[cursor].kind == "brace" and tokens[cursor].text == "{":
            cursor = _scan_body(tokens, cursor + 1, fqn, elements, nested_links)
        elements[fqn] = ModelElement(
            fqn=fqn, kind=tokens[index].text, name=name, links=tuple(nested_links), parent=scope or None
        )
        index = cursor
    return index


def _read_link(tokens: list[Token], index: int) -> str | None:
    """读出一个 ``link`` 的值。"""
    if index >= len(tokens):
        return None
    token = tokens[index]
    if token.kind in {"word", "string"}:
        return token.text
    return None


def _skip_link(tokens: list[Token], index: int) -> int:
    """跳过 ``link`` 关键字与它的值。"""
    if index < len(tokens) and tokens[index].kind in {"word", "string"}:
        return index + 1
    return index


def _skip_property_value(tokens: list[Token], index: int) -> int:
    """跳过属性值：字符串整体跳过，词值只吃到行尾。"""
    length = len(tokens)
    if index >= length:
        return index
    token = tokens[index]
    if token.kind == "string":
        return index + 1
    line = token.line
    cursor = index
    while cursor < length and tokens[cursor].kind == "word" and tokens[cursor].line == line:
        cursor += 1
    return cursor if cursor > index else index + 1


def _skip_block(tokens: list[Token], index: int) -> int:
    """跳过一个 ``{ ... }`` 块。"""
    length = len(tokens)
    depth = 0
    cursor = index
    while cursor < length:
        token = tokens[cursor]
        if token.kind == "brace":
            depth += 1 if token.text == "{" else -1
            cursor += 1
            if depth == 0:
                return cursor
            continue
        cursor += 1
    return cursor


# ---------------------------------------------------------------- 解析


def parse_behavior(document: Mapping[str, Any]) -> BehaviorContract:
    """从 manifest 文档里解析 ``flows`` 与 ``stateMachines``。

    缺这两段时返回空契约（``archatlas.guide/0.2`` 的 manifest 照常可读）。
    字段类型不对、枚举越界、id 重复一律报 :class:`BehaviorError`，不做静默兜底。
    """
    flows = _parse_flows(document.get("flows"))
    machines = _parse_state_machines(document.get("stateMachines"))
    return BehaviorContract(flows, machines)


def _parse_flows(raw: Any) -> tuple[Flow, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BehaviorError("flows 必须是数组")
    flows: list[Flow] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"flows[{index}] 必须是对象")
        flow_id = _require_str(item, "id", f"flows[{index}]")
        if flow_id in seen:
            raise BehaviorError(f"flows 里出现重复的 id：{flow_id!r}")
        seen.add(flow_id)
        lanes = _parse_lanes(item.get("lanes"), flow_id)
        lane_ids = {lane.id for lane in lanes}
        steps = _parse_steps(item.get("steps"), flow_id, lane_ids)
        flows.append(
            Flow(
                id=flow_id,
                title=_require_str(item, "title", f"flows[{flow_id}]"),
                summary=_optional_str(item, "summary", f"flows[{flow_id}]") or "",
                evidence=_parse_evidence(item, f"flows[{flow_id}]"),
                view_id=_optional_str(item, "viewId", f"flows[{flow_id}]"),
                lanes=lanes,
                steps=steps,
            )
        )
    return tuple(flows)


def _parse_lanes(raw: Any, flow_id: str) -> tuple[FlowLane, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BehaviorError(f"flows[{flow_id}].lanes 必须是数组")
    lanes: list[FlowLane] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"flows[{flow_id}].lanes[{index}] 必须是对象")
        lane_id = _require_str(item, "id", f"flows[{flow_id}].lanes[{index}]")
        if lane_id in seen:
            raise BehaviorError(f"flows[{flow_id}] 里出现重复的泳道 id：{lane_id!r}")
        seen.add(lane_id)
        kind = _require_str(item, "kind", f"flows[{flow_id}].lanes[{lane_id}]")
        if kind not in LANE_KINDS:
            raise BehaviorError(
                f"flows[{flow_id}].lanes[{lane_id}] 的 kind 必须是 {'/'.join(sorted(LANE_KINDS))}，"
                f"实际是 {kind!r}"
            )
        members_raw = item.get("members") or []
        if not isinstance(members_raw, list):
            raise BehaviorError(f"flows[{flow_id}].lanes[{lane_id}].members 必须是数组")
        members = tuple(str(member) for member in members_raw)
        lanes.append(
            FlowLane(
                id=lane_id,
                label=_optional_str(item, "label", f"flows[{flow_id}].lanes[{lane_id}]") or lane_id,
                kind=kind,
                members=members,
            )
        )
    return tuple(lanes)


def _parse_steps(raw: Any, flow_id: str, lane_ids: set[str]) -> tuple[FlowStep, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BehaviorError(f"flows[{flow_id}].steps 必须是数组")
    steps: list[FlowStep] = []
    seen: set[int] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"flows[{flow_id}].steps[{index}] 必须是对象")
        seq = item.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            raise BehaviorError(f"flows[{flow_id}].steps[{index}].seq 必须是整数")
        if seq in seen:
            raise BehaviorError(f"flows[{flow_id}] 里出现重复的步骤序号：{seq}")
        seen.add(seq)
        kind = _optional_str(item, "kind", f"flows[{flow_id}].steps[{seq}]")
        if kind is not None and kind not in STEP_KINDS:
            raise BehaviorError(
                f"flows[{flow_id}].steps[{seq}].kind 必须是 {'/'.join(sorted(STEP_KINDS))}，实际是 {kind!r}"
            )
        for key in ("laneFrom", "laneTo"):
            lane_ref = _optional_str(item, key, f"flows[{flow_id}].steps[{seq}]")
            if lane_ref is not None and lane_ref not in lane_ids:
                raise BehaviorError(f"flows[{flow_id}].steps[{seq}].{key} 指向不存在的泳道 {lane_ref!r}")
        steps.append(
            FlowStep(
                seq=seq,
                source=_require_str(item, "from", f"flows[{flow_id}].steps[{seq}]"),
                target=_require_str(item, "to", f"flows[{flow_id}].steps[{seq}]"),
                action=_require_str(item, "action", f"flows[{flow_id}].steps[{seq}]"),
                note=_optional_str(item, "note", f"flows[{flow_id}].steps[{seq}]"),
                lane_from=_optional_str(item, "laneFrom", f"flows[{flow_id}].steps[{seq}]"),
                lane_to=_optional_str(item, "laneTo", f"flows[{flow_id}].steps[{seq}]"),
                kind=kind,
            )
        )
    return tuple(sorted(steps, key=lambda step: step.seq))


def _parse_state_machines(raw: Any) -> tuple[StateMachine, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BehaviorError("stateMachines 必须是数组")
    machines: list[StateMachine] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"stateMachines[{index}] 必须是对象")
        machine_id = _require_str(item, "id", f"stateMachines[{index}]")
        if machine_id in seen:
            raise BehaviorError(f"stateMachines 里出现重复的 id：{machine_id!r}")
        seen.add(machine_id)
        states = _parse_states(item.get("states"), machine_id)
        transitions = _parse_transitions(item.get("transitions"), machine_id, {state.id for state in states})
        machines.append(
            StateMachine(
                id=machine_id,
                title=_require_str(item, "title", f"stateMachines[{machine_id}]"),
                entity=_require_str(item, "entity", f"stateMachines[{machine_id}]"),
                summary=_optional_str(item, "summary", f"stateMachines[{machine_id}]") or "",
                evidence=_parse_evidence(item, f"stateMachines[{machine_id}]"),
                module_id=_optional_str(item, "moduleId", f"stateMachines[{machine_id}]"),
                view_id=_optional_str(item, "viewId", f"stateMachines[{machine_id}]"),
                states=states,
                transitions=transitions,
            )
        )
    return tuple(machines)


def _parse_states(raw: Any, machine_id: str) -> tuple[MachineState, ...]:
    if raw is None:
        raise BehaviorError(f"stateMachines[{machine_id}] 缺少 states")
    if not isinstance(raw, list) or not raw:
        raise BehaviorError(f"stateMachines[{machine_id}].states 必须是非空数组")
    states: list[MachineState] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"stateMachines[{machine_id}].states[{index}] 必须是对象")
        state_id = _require_str(item, "id", f"stateMachines[{machine_id}].states[{index}]")
        if state_id in seen:
            raise BehaviorError(f"stateMachines[{machine_id}] 里出现重复的状态 id：{state_id!r}")
        seen.add(state_id)
        kind = _optional_str(item, "kind", f"stateMachines[{machine_id}].states[{state_id}]") or "normal"
        if kind not in STATE_KINDS:
            raise BehaviorError(
                f"stateMachines[{machine_id}].states[{state_id}].kind 必须是 "
                f"{'/'.join(sorted(STATE_KINDS))}，实际是 {kind!r}"
            )
        states.append(
            MachineState(
                id=state_id,
                label=_optional_str(item, "label", f"stateMachines[{machine_id}].states[{state_id}]") or state_id,
                kind=kind,
                note=_optional_str(item, "note", f"stateMachines[{machine_id}].states[{state_id}]"),
            )
        )
    return tuple(states)


def _parse_transitions(raw: Any, machine_id: str, state_ids: set[str]) -> tuple[MachineTransition, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise BehaviorError(f"stateMachines[{machine_id}].transitions 必须是数组")
    transitions: list[MachineTransition] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BehaviorError(f"stateMachines[{machine_id}].transitions[{index}] 必须是对象")
        source = _require_str(item, "from", f"stateMachines[{machine_id}].transitions[{index}]")
        target = _require_str(item, "to", f"stateMachines[{machine_id}].transitions[{index}]")
        for endpoint in (source, target):
            if endpoint not in state_ids:
                raise BehaviorError(
                    f"stateMachines[{machine_id}].transitions[{index}] 指向不存在的状态 {endpoint!r}"
                )
        transitions.append(
            MachineTransition(
                source=source,
                target=target,
                event=_require_str(item, "event", f"stateMachines[{machine_id}].transitions[{index}]"),
                guard=_optional_str(item, "guard", f"stateMachines[{machine_id}].transitions[{index}]"),
                note=_optional_str(item, "note", f"stateMachines[{machine_id}].transitions[{index}]"),
            )
        )
    return tuple(transitions)


def _require_str(item: Mapping[str, Any], key: str, where: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BehaviorError(f"{where}.{key} 必须是非空字符串")
    return value


def _optional_str(item: Mapping[str, Any], key: str, where: str) -> str | None:
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise BehaviorError(f"{where}.{key} 必须是字符串")
    return value


def _parse_evidence(item: Mapping[str, Any], where: str) -> str:
    """读证据级别。缺省是 ``inferred``：机器归纳的东西不会自己变成确认。"""
    value = _optional_str(item, "evidence", where)
    if value is None:
        return "inferred"
    if value not in EVIDENCE_LEVELS:
        raise BehaviorError(
            f"{where}.evidence 必须是 {'/'.join(sorted(EVIDENCE_LEVELS))}，实际是 {value!r}"
        )
    return value


# ---------------------------------------------------------------- 模块归属


def source_root(model_path: Path, facts: ModelFacts) -> Path | None:
    """模型里 ``link`` 到的源码文件的公共祖先目录。

    这是「模块」的根：模型里写着 ``admin`` 包里的类，根就是 ``admin`` 所在目录的父目录，
    于是跨包 import 按真实包边界核对，而不是按仓库一级目录。

    只看**文件**型 link：目录型 link 是模块绑定声明，它指向的是模块自己，
    把它算进公共祖先会把根拉高一级，模块名就错了。
    """
    parents = set(_file_parents(model_path, facts))
    if not parents:
        return None
    try:
        return Path(os.path.commonpath([str(parent) for parent in sorted(parents)]))
    except ValueError:  # pragma: no cover - Windows 上跨盘符才会走到
        return None


def _file_parents(model_path: Path, facts: ModelFacts) -> Iterable[Path]:
    """每个元素 ``link`` 到的源码文件所在的目录。目录型 link 不算：那是模块绑定，不是源码。"""
    model_dir = model_path.resolve().parent
    for element in facts.elements.values():
        for link in element.links:
            target = resolve_link_path(link, model_dir)
            if target is None or not target.is_file():
                continue
            yield target.parent


def element_modules(model_path: Path, facts: ModelFacts, root: Path | None) -> dict[str, str]:
    """元素全限定名 → 观测模块名。

    元素自己的 ``link`` 决定归属；自己没有就继承父元素。
    """
    model_dir = model_path.resolve().parent
    own: dict[str, str] = {}
    for element in facts.elements.values():
        for link in element.links:
            target = resolve_link_path(link, model_dir)
            if target is None or not target.is_file():
                continue
            module = _module_of(target.parent, root)
            if module is not None:
                own[element.fqn] = module
                break
    resolved: dict[str, str] = {}
    # 父元素先解析：没有自己的 link 时继承父元素归属。
    for fqn in _parents_first(facts.elements):
        if fqn in own:
            resolved[fqn] = own[fqn]
            continue
        parent = facts.elements[fqn].parent
        if parent is not None and parent in resolved:
            resolved[fqn] = resolved[parent]
    return resolved


def _parents_first(elements: Mapping[str, ModelElement]) -> list[str]:
    """按父先子后的顺序列出元素全限定名。"""
    ordered: list[str] = []
    seen: set[str] = set()

    def visit(fqn: str) -> None:
        if fqn in seen:
            return
        seen.add(fqn)
        parent = elements[fqn].parent
        if parent is not None and parent in elements:
            visit(parent)
        ordered.append(fqn)

    for fqn in elements:
        visit(fqn)
    return ordered


def _module_of(directory: Path, root: Path | None) -> str | None:
    if root is None:
        return None
    try:
        relative = directory.resolve().relative_to(root)
    except ValueError:
        return None
    parts = relative.parts
    return parts[0] if parts else None


def observed_graph(root: Path | None) -> ObservedGraph:
    """按模型推导出的模块根抽取静态依赖。根不存在时返回空图。"""
    if root is None or not root.is_dir():
        return ObservedGraph({})
    return extract_observed(root)


# ---------------------------------------------------------------- 核对


def analyze_behavior(
    document: Mapping[str, Any],
    model_path: Path,
    *,
    observed: ObservedGraph | None = None,
) -> BehaviorReport:
    """核对行为视图契约与模型、代码的一致性。

    ``observed`` 可以传入对账器已经算好的结果，避免重复扫描源码。
    """
    contract = parse_behavior(document)
    facts = scan_model(model_path.read_text(encoding="utf-8-sig"))
    root = source_root(model_path, facts)
    modules = element_modules(model_path, facts, root)
    graph = observed if observed is not None else observed_graph(root)
    findings: list[BehaviorFinding] = []
    matches: dict[tuple[str, int], str] = {}

    for flow in contract.flows:
        findings.extend(_check_flow(flow, facts, modules, graph, matches))

    for machine in contract.state_machines:
        findings.extend(_check_state_machine(machine, facts))

    return BehaviorReport(tuple(findings), matches)


def _check_flow(
    flow: Flow,
    facts: ModelFacts,
    modules: Mapping[str, str],
    graph: ObservedGraph,
    matches: dict[tuple[str, int], str],
) -> list[BehaviorFinding]:
    findings: list[BehaviorFinding] = []
    if flow.view_id is not None and flow.view_id not in facts.views:
        findings.append(
            BehaviorFinding(
                kind="unknown_view",
                message=f"flows[{flow.id}].viewId 指向模型里不存在的视图 {flow.view_id!r}",
                flow_id=flow.id,
            )
        )
    lanes = {lane.id: lane for lane in flow.lanes}
    for lane in flow.lanes:
        if lane.external:
            continue
        if not lane.members:
            findings.append(
                BehaviorFinding(
                    kind="missing_element",
                    message=(
                        f"flows[{flow.id}].lanes[{lane.id}] 是非 actor 泳道但没有成员，"
                        f"无法落到 model.c4 里的元素"
                    ),
                    flow_id=flow.id,
                )
            )
            continue
        for member in lane.members:
            if member not in facts.elements:
                findings.append(
                    BehaviorFinding(
                        kind="missing_element",
                        message=f"flows[{flow.id}].lanes[{lane.id}] 的成员 {member!r} 在 model.c4 里不存在",
                        flow_id=flow.id,
                    )
                )
    for step in flow.steps:
        sides: list[_Endpoint] = []
        for role, endpoint in (("from", step.source), ("to", step.target)):
            resolved = _resolve_endpoint(endpoint, lanes, facts)
            if resolved.status == "missing":
                findings.append(
                    BehaviorFinding(
                        kind="missing_element",
                        message=(
                            f"flows[{flow.id}].steps[{step.seq}].{role} 的 {endpoint!r} "
                            f"无法解析到 model.c4 里的元素（既不是已有元素，也不是成员齐全的泳道）"
                        ),
                        flow_id=flow.id,
                        step_seq=step.seq,
                    )
                )
            for element in resolved.elements:
                if element not in facts.elements:
                    findings.append(
                        BehaviorFinding(
                            kind="missing_element",
                            message=(
                                f"flows[{flow.id}].steps[{step.seq}].{role} 的 {element!r} "
                                f"在 model.c4 里不存在"
                            ),
                            flow_id=flow.id,
                            step_seq=step.seq,
                        )
                    )
            sides.append(resolved)
        matches[(flow.id, step.seq)] = _match_of(sides, modules, graph)
    return findings


@dataclass(frozen=True)
class _Endpoint:
    """一个步骤端点的解析结果。"""

    status: str  # resolved | external | missing
    elements: tuple[str, ...] = ()


def _resolve_endpoint(
    endpoint: str,
    lanes: Mapping[str, FlowLane],
    facts: ModelFacts,
) -> _Endpoint:
    """解析一个端点。

    先按模型元素全限定名解析；元素不存在时再按泳道 id 解析：外部角色泳道是
    ``external``，模型之外的元素不算缺失；其余泳道必须成员齐全且都能在
    ``model.c4`` 里找到，否则视为缺失（``missing``），让步骤核对落到
    ``missing_in_model``，而不是被误判成 ``conceptual_only``。
    """
    if endpoint in facts.elements:
        return _Endpoint("resolved", (endpoint,))
    lane = lanes.get(endpoint)
    if lane is not None:
        if lane.external:
            return _Endpoint("external")
        if not lane.members:
            return _Endpoint("missing")
        if any(member not in facts.elements for member in lane.members):
            return _Endpoint("missing")
        return _Endpoint("resolved", tuple(lane.members))
    return _Endpoint("missing")


def _match_of(
    sides: Sequence[_Endpoint],
    modules: Mapping[str, str],
    graph: ObservedGraph,
) -> str:
    """核对一个步骤与静态依赖的关系。

    两端都能落到模型元素、且落在不同模块、并且代码里真有这条静态依赖时才算
    ``matched``；端点在模型里找不到就是 ``missing_in_model``；其余情况
    （外部角色、模块内调用、代码里没有这条依赖）一律 ``conceptual_only``。
    """
    if any(side.status == "missing" for side in sides):
        return MATCH_MISSING
    source_modules = _distinct_modules(sides[0].elements, modules)
    target_modules = _distinct_modules(sides[1].elements, modules)
    if not source_modules or not target_modules:
        return MATCH_CONCEPTUAL
    for source in source_modules:
        for target in target_modules:
            if source == target:
                continue
            if (source, target) in graph.edges:
                return MATCH_MATCHED
    return MATCH_CONCEPTUAL


def _distinct_modules(elements: Sequence[str], modules: Mapping[str, str]) -> tuple[str, ...]:
    found = {modules[element] for element in elements if element in modules}
    return tuple(sorted(found))


def _check_state_machine(machine: StateMachine, facts: ModelFacts) -> list[BehaviorFinding]:
    findings: list[BehaviorFinding] = []
    if machine.module_id is not None and machine.module_id not in facts.elements:
        findings.append(
            BehaviorFinding(
                kind="missing_element",
                message=(
                    f"stateMachines[{machine.id}].moduleId 指向的 {machine.module_id!r} "
                    f"在 model.c4 里不存在"
                ),
                machine_id=machine.id,
            )
        )
    if machine.view_id is not None and machine.view_id not in facts.views:
        findings.append(
            BehaviorFinding(
                kind="unknown_view",
                message=f"stateMachines[{machine.id}].viewId 指向模型里不存在的视图 {machine.view_id!r}",
                machine_id=machine.id,
            )
        )
    return findings


# ---------------------------------------------------------------- 写回契约


def resolve_manifest_node(nodes: Mapping[str, Any], fqn: str) -> str | None:
    """模型元素全限定名 → manifest 里的节点 id。

    manifest 的节点 id 有两种写法：``module:orders`` 这种带前缀的短名，和
    ``minishop.orders`` 这种与模型同名的全限定名。先找完全相等的，再按最后一段
    匹配，取最长的那个，避免 ``module:minishop`` 抢走 ``module:orders``。
    """
    if fqn in nodes:
        return fqn
    tail = fqn.rsplit(".", 1)[-1]
    candidates = [
        node_id
        for node_id in nodes
        if node_id.rsplit(":", 1)[-1].rsplit(".", 1)[-1] == tail
    ]
    if not candidates:
        return None
    return max(candidates, key=len)


def resolve_node_label(nodes: Mapping[str, Any], node_id: str | None) -> str:
    """节点 id → 人话标签。找不到时原样返回 id，不编造名字。"""
    if node_id is None:
        return ""
    node = nodes.get(node_id)
    if not isinstance(node, Mapping):
        return node_id
    label = node.get("displayName")
    return str(label) if isinstance(label, str) and label else node_id


def enrich_manifest(document: Mapping[str, Any], report: BehaviorReport) -> dict[str, Any]:
    """把核对结论写回 manifest 副本。

    只新增字段，不改作者写的内容：

    - ``flows[].steps[].observedMatch`` 标出这条步骤有没有代码实证；
    - ``flows[].steps[].fromLabel`` / ``toLabel`` 是端点的人话名；
    - ``stateMachines[].mountNodeIds`` / ``mountViewIds`` 指出挂件挂在哪；
    - ``behavior`` 段列出全部核对结论。
    """
    enriched = dict(document)
    nodes: Mapping[str, Any] = (
        document["nodes"] if isinstance(document.get("nodes"), Mapping) else {}
    )
    views: list[Any] = document["views"] if isinstance(document.get("views"), list) else []

    flows_raw = document.get("flows")
    if isinstance(flows_raw, list):
        enriched_flows: list[Any] = []
        for item in flows_raw:
            if not isinstance(item, dict):
                enriched_flows.append(item)
                continue
            flow_id = str(item.get("id", ""))
            steps_raw = item.get("steps")
            if not isinstance(steps_raw, list):
                enriched_flows.append(item)
                continue
            steps: list[Any] = []
            for step in steps_raw:
                if not isinstance(step, dict):
                    steps.append(step)
                    continue
                seq = step.get("seq")
                if not isinstance(seq, int) or isinstance(seq, bool):
                    steps.append(step)
                    continue
                merged = dict(step)
                merged["observedMatch"] = report.match_of(flow_id, seq)
                for role, key in (("from", "fromNodeId"), ("to", "toNodeId")):
                    endpoint = step.get(role)
                    if not isinstance(endpoint, str):
                        continue
                    node_id = resolve_manifest_node(nodes, endpoint)
                    merged[key] = node_id
                    merged[f"{role}Label"] = resolve_node_label(nodes, node_id)
                steps.append(merged)
            merged_flow = dict(item)
            merged_flow["steps"] = steps
            enriched_flows.append(merged_flow)
        enriched["flows"] = enriched_flows

    machines_raw = document.get("stateMachines")
    if isinstance(machines_raw, list):
        enriched_machines: list[Any] = []
        for item in machines_raw:
            if not isinstance(item, dict):
                enriched_machines.append(item)
                continue
            merged = dict(item)
            mount_node = item.get("moduleId")
            node_id = resolve_manifest_node(nodes, str(mount_node)) if isinstance(mount_node, str) else None
            merged["mountNodeIds"] = [node_id] if node_id else []
            merged["mountViewIds"] = _views_containing(views, node_id)
            enriched_machines.append(merged)
        enriched["stateMachines"] = enriched_machines

    enriched["behavior"] = report.to_dict()
    return enriched


def _views_containing(views: Sequence[Any], node_id: str | None) -> list[str]:
    """包含某个节点的视图 id。"""
    if node_id is None:
        return []
    found: list[str] = []
    for view in views:
        if not isinstance(view, Mapping):
            continue
        node_ids = view.get("nodeIds")
        if isinstance(node_ids, list) and node_id in node_ids:
            view_id = view.get("id")
            if isinstance(view_id, str):
                found.append(view_id)
    return found
