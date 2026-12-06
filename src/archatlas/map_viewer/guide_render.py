"""把 LikeC4 模型编译成 ReactLikeC4 单文件薄导览壳。

流程：定位仓内 ``guide_shell``，必要时用 pnpm 安装依赖，``likec4 gen react`` 生成绑定了模型的
组件，把 ``guide-manifest.json``（没有就从视图标题和 include 谓词合成一份）放进临时目录，再用 Vite
单文件插件打包。交付前清掉 CSS ``url(http`` 和已知的 mermaid CDN 动态 import，再跑离线审计。
门禁失败不写 ``--out``。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import Element, ModelError, _Parser, _resolve, tokenize
from archatlas.guide.behavior import BehaviorError, analyze_behavior, enrich_manifest
from archatlas.guide.budget import extract_view_bodies
from archatlas.guide.manifest import AUTHORED_SECTIONS, SCHEMA_VERSION
from archatlas.likec4_gate.false_green import scan_likec4_streams
from archatlas.likec4_gate.offline import (
    audit_offline_html,
    neutralize_external_css_urls,
    neutralize_external_dynamic_imports,
)
from archatlas.map_viewer.model_tree import _element_descriptions
from archatlas.map_viewer.likec4_render import (
    CommandResult,
    Likec4GateError,
    resolve_likec4_invocation,
    run_subprocess,
)

# 薄壳还要跑 gen react 和 Vite，比一次 validate 更久。
GUIDE_COMMAND_TIMEOUT_SECONDS = 600

_TITLE = re.compile(r"""\btitle\s+'((?:\\'|[^'\n])*)'|\btitle\s+"((?:\\"|[^"\n])*)\"""")
_DESCRIPTION = re.compile(
    r"""\bdescription\s+'((?:\\'|[^'])*)'|\bdescription\s+"((?:\\"|[^"])*)\"""",
    re.DOTALL,
)
_LAYER = re.compile(r"archatlas:layer=(overview|module|subpackage|story|audit)\b")
_VIEW_OF = re.compile(r"\bview\s+([A-Za-z_]\w*)\s+of\s+([A-Za-z_][\w.]*)")
_PREDICATE = re.compile(r"(include|exclude)\s+(.+)")
_WHERE = re.compile(r"\s+where\b")
_WITH = re.compile(r"\s+with\b")
_QUOTED = re.compile(r"""'((?:\\'|[^'\n])*)'|"((?:\\"|[^"\n])*)\"""")


def guide_shell_dir() -> Path:
    """薄壳工程目录。安装后的 wheel 和源码树都把前端放在包内。"""
    return Path(__file__).resolve().parents[1] / "guide_shell"


def resolve_package_manager() -> list[str] | None:
    """优先 pnpm，其次 npm。两者都没有时薄壳无法构建。"""
    pnpm = shutil.which("pnpm")
    if pnpm:
        return [pnpm]
    npm = shutil.which("npm")
    if npm:
        return [npm]
    return None


def compile_guide_html(
    model: Path,
    out: Path,
    *,
    runner: Any = run_subprocess,
    shell_dir: Path | None = None,
    invocation: list[str] | None = None,
    package_manager: list[str] | None = None,
) -> dict[str, Any]:
    """编译薄导览壳并写入通过离线审计的 HTML。

    ``runner`` 的签名与 ``run_subprocess`` 相同，测试可以注入假命令。
    """
    shell = shell_dir or guide_shell_dir()
    if not (shell / "package.json").is_file():
        raise Likec4GateError(
            "找不到薄导览壳工程",
            {"ok": False, "stage": "prepare", "hits": []},
        )
    project = model if model.is_dir() else model.parent
    if not project.exists():
        raise Likec4GateError(f"模型目录不存在：{project}", {"ok": False, "stage": "prepare", "hits": []})
    pm = list(package_manager) if package_manager is not None else resolve_package_manager()
    if not pm:
        raise Likec4GateError(
            "未找到 pnpm 或 npm，无法构建 ReactLikeC4 薄导览壳",
            {"ok": False, "stage": "prepare", "hits": []},
        )
    command = list(invocation) if invocation is not None else resolve_likec4_invocation()
    if not command:
        raise Likec4GateError(
            "未找到 npx 或 likec4，无法调用 LikeC4 1.61.1",
            {"ok": False, "stage": "prepare", "hits": []},
        )
    if not (shell / "node_modules" / "vite").is_dir():
        _run_checked(runner, _install_argv(pm, shell), shell, "install", "前端依赖安装失败")
    # 生成文件必须落在工程内，Vite 才能从这里向上找到 react。用完即删，避免模型文本留在树里。
    generated = shell / "src" / "generated"
    if generated.exists():
        shutil.rmtree(generated)
    generated.mkdir(parents=True)
    try:
        return _compile_into(model, out, runner, shell, command, project, generated, pm)
    finally:
        shutil.rmtree(generated, ignore_errors=True)


def _compile_into(
    model: Path,
    out: Path,
    runner: Any,
    shell: Path,
    command: list[str],
    project: Path,
    generated: Path,
    pm: list[str],
) -> dict[str, Any]:
    """在已经建好的生成目录里跑 gen react 和 Vite，并做离线审计。"""
    with tempfile.TemporaryDirectory(prefix="archatlas-guide-") as tmp:
        outfile = generated / "likec4.generated.jsx"
        _run_checked(
            runner,
            [*command, "gen", "react", "-o", str(outfile), "."],
            project,
            "gen-react",
            "likec4 gen react 未通过",
            scan=True,
        )
        if not outfile.is_file():
            raise Likec4GateError(
                "likec4 gen react 没有产出组件",
                {"ok": False, "stage": "gen-react", "hits": []},
            )
        manifest = load_guide_manifest(model)
        (generated / "guide-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False),
            encoding="utf-8",
        )
        dist = Path(tmp) / "dist"
        env = os.environ.copy()
        env["ARCHATLAS_GENERATED"] = str(generated)
        env["ARCHATLAS_OUTDIR"] = str(dist)
        _run_checked(runner, _vite_argv(pm), shell, "vite", "薄导览壳构建失败", env=env)
        html_path = dist / "index.html"
        if not html_path.is_file():
            raise Likec4GateError(
                "Vite 没有产出 index.html",
                {"ok": False, "stage": "vite", "hits": []},
            )
        cleaned = neutralize_external_dynamic_imports(
            neutralize_external_css_urls(html_path.read_text(encoding="utf-8"))
        )
        hits = audit_offline_html(cleaned)
        if hits:
            raise Likec4GateError(
                "薄导览壳 HTML 仍有外链，离线门禁失败",
                {
                    "ok": False,
                    "stage": "offline",
                    "exitCode": 0,
                    "hits": [hit.to_dict() for hit in hits],
                    "jsonValid": None,
                    "totalErrors": None,
                },
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(cleaned, encoding="utf-8")
    return {"ok": True, "stage": "done", "offlineHits": [], "renderer": "guide"}


def load_guide_manifest(model: Path) -> dict[str, Any]:
    """读取模型旁边的 ``guide-manifest.json``。没有文件时从视图标题合成一份只读旁白。

    契约里若带 ``flows`` / ``stateMachines``，先与模型做一次只读核对，把 ``observedMatch``、
    端点标签和状态机挂载位置写进副本，再交给前端；契约不合法时直接失败，不渲染半份图。
    """
    directory = model if model.is_dir() else model.parent
    candidate = directory / "guide-manifest.json"
    if candidate.is_file():
        loaded = json.loads(candidate.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return enrich_loaded_manifest(loaded, model)
    return synthesize_guide_manifest(model)


def enrich_loaded_manifest(document: dict[str, Any], model: Path) -> dict[str, Any]:
    """把行为视图的核对结论写进契约副本，作者写的内容保持不动。"""
    if not any(document.get(key) for key in AUTHORED_SECTIONS):
        return document
    if not model.is_file():
        raise Likec4GateError(
            "契约里有 flows / stateMachines，但 --model 不是可核对的 .c4 文件",
            {"ok": False, "stage": "behavior", "hits": []},
        )
    try:
        report = analyze_behavior(document, model)
    except BehaviorError as exc:
        raise Likec4GateError(
            f"行为视图契约不合法：{exc}",
            {"ok": False, "stage": "behavior", "hits": []},
        ) from exc
    return enrich_manifest(document, report)


def synthesize_guide_manifest(model: Path) -> dict[str, Any]:
    """从 ``.c4`` 的视图标题、描述和 include 谓词合成只读旁白。

    没有旁边的 ``guide-manifest.json`` 时，每张视图的 ``nodeIds`` 按谓词展开成模型里的真实 FQN。
    这些句子和节点清单的证据级别是 inferred，本函数不写 confirmed。
    """
    source = _read_project_source(model)
    found = extract_view_bodies(source)
    facts = _try_model_facts(source)
    scopes = _view_scopes(source)
    views: list[dict[str, Any]] = []
    for view_id, body in found:
        title = _first_group(_TITLE, body) or view_id
        narration = _unescape(_first_group(_DESCRIPTION, body) or "")
        node_ids = _node_ids_for_view(body, scopes.get(view_id), facts) if facts else []
        views.append(
            {
                "id": view_id,
                "title": _unescape(title),
                "layer": _guess_layer(view_id, body),
                "narration": narration or "这张视图没有写 description。",
                "narrationEvidence": "inferred",
                "nodeIds": node_ids,
                "nodeBudget": {"passed": True, "actualNodes": len(node_ids), "countSource": "projected"},
                "edges": [],
                "recommendedNext": [],
            }
        )
    for view in views:
        view["recommendedNext"] = [
            {"viewId": other["id"], "label": other["title"]} for other in views if other["id"] != view["id"]
        ][:4]
    if facts is None:
        note = "未找到 guide-manifest.json，模型语法超出解析子集，右栏只有从 .c4 标题抽出的旁白。"
    else:
        note = "未找到 guide-manifest.json。旁白来自视图标题，nodeIds 按 include 谓词从模型展开，证据级别是 inferred。"
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generator": "archatlas-map-guide-synthesize",
        "views": views,
        "nodes": _nodes_from_facts(facts) if facts else {},
        "diagnostics": {
            "cycles": [],
            "reverseEdges": [],
            "godModules": [],
            "drift": {
                "undeclared": 0,
                "missing": 0,
                "forbidden": 0,
                "undeclaredEdges": [],
                "missingEdges": [],
                "forbiddenEdges": [],
            },
        },
        "needsConfirmation": [note],
    }


@dataclass
class _ModelFacts:
    """合成 manifest 时用到的模型索引。关系端点已经解析成 FQN。"""

    elements: dict[str, Element]
    relations: list[tuple[str, str]]
    titles: dict[str, str]
    descriptions: dict[str, str]


def _try_model_facts(source: str) -> _ModelFacts | None:
    """解析元素、标题和关系。语法超出对账器子集时返回 None，旁白仍然可以生成。"""
    try:
        tokens = tokenize(source)
        parser = _Parser(tokens)
        parser.parse()
    except ModelError:
        return None
    relations: list[tuple[str, str]] = []
    for raw in parser.relations:
        try:
            source_element = _resolve(parser.elements, raw.source, raw.scope, raw.line)
            target_element = _resolve(parser.elements, raw.target, raw.scope, raw.line)
        except ModelError:
            continue
        relations.append((source_element.fqn, target_element.fqn))
    return _ModelFacts(
        elements=parser.elements,
        relations=relations,
        titles=_titles_on_name_lines(source, parser.elements),
        descriptions=_element_descriptions(tokens),
    )


def _titles_on_name_lines(source: str, elements: dict[str, Element]) -> dict[str, str]:
    """元素名字那一行上的第一段引号是 LikeC4 标题。没有标题时调用方回退到元素名。"""
    lines = source.splitlines()
    titles: dict[str, str] = {}
    for element in elements.values():
        if element.line < 1 or element.line > len(lines):
            continue
        match = _QUOTED.search(lines[element.line - 1])
        if not match:
            continue
        raw = next(group for group in match.groups() if group is not None)
        titles[element.fqn] = _unescape(raw)
    return titles


def _view_scopes(source: str) -> dict[str, str]:
    """读取 ``view id of element`` 里的元素引用。没有 ``of`` 的视图不在结果里。"""
    return {match.group(1): match.group(2) for match in _VIEW_OF.finditer(source)}


def _node_ids_for_view(body: str, scope_ref: str | None, facts: _ModelFacts) -> list[str]:
    """按 include / exclude 的书写顺序展开这一屏上的元素 FQN。

    无作用域的 ``include *`` 只取顶层元素；``parent.*`` 只取直接子元素。
    ``view id of element`` 还会补上连到这组节点、但自己不在组里的关系端点。
    """
    scope = _resolve_ref(scope_ref, None, facts.elements) if scope_ref else None
    selected: set[str] = set()
    excluded: set[str] = set()
    for operation, predicate in _predicate_lines(body):
        ids = _expand_predicate(predicate, scope, facts.elements)
        if operation == "exclude":
            selected -= ids
            excluded |= ids
        else:
            selected |= ids
    if scope:
        selected |= _boundary_neighbors(selected, facts.relations) - excluded
    return sorted(selected)


def _predicate_lines(body: str) -> list[tuple[str, str]]:
    """抽出视图正文里的 include / exclude 谓词，忽略行注释。"""
    found: list[tuple[str, str]] = []
    for raw in body.splitlines():
        code = raw.split("//", 1)[0].strip()
        match = _PREDICATE.match(code)
        if match:
            found.append((match.group(1), match.group(2).strip()))
    return found


def _expand_predicate(predicate: str, scope: str | None, elements: dict[str, Element]) -> set[str]:
    """展开一条谓词。``where`` / ``with`` 过滤不在这里求值，只展开它前面的选择器。"""
    head = _WHERE.split(predicate, maxsplit=1)[0]
    head = _WITH.split(head, maxsplit=1)[0].strip()
    if "->" in head:
        found: set[str] = set()
        for side in (part.strip() for part in head.split("->", 1)):
            if not side or side == "*":
                found.update(_wildcard_star(scope, elements))
            else:
                found.update(_expand_selector(side, scope, elements))
        return found
    found = set()
    for part in head.split(","):
        selector = part.strip()
        if selector:
            found.update(_expand_selector(selector, scope, elements))
    return found


def _expand_selector(selector: str, scope: str | None, elements: dict[str, Element]) -> set[str]:
    """把 ``*``、``name.*``、``name.**`` 或具体元素名展开成 FQN。"""
    if selector == "*":
        return _wildcard_star(scope, elements)
    if selector.endswith(".**"):
        root = _resolve_ref(selector[:-3], scope, elements)
        return _with_descendants(root, elements) if root else set()
    if selector.endswith(".*") or selector.endswith("._"):
        root = _resolve_ref(selector[:-2], scope, elements)
        if root is None or root not in elements:
            return set()
        return {child.fqn for child in elements[root].children}
    resolved = _resolve_ref(selector, scope, elements)
    return {resolved} if resolved else set()


def _wildcard_star(scope: str | None, elements: dict[str, Element]) -> set[str]:
    """``include *``：有作用域时是该元素加直接子元素，否则是全部顶层元素。"""
    if scope and scope in elements:
        parent = elements[scope]
        return {parent.fqn, *(child.fqn for child in parent.children)}
    return {element.fqn for element in elements.values() if element.parent is None}


def _with_descendants(fqn: str, elements: dict[str, Element]) -> set[str]:
    """返回元素自己和全部后代。"""
    found = {fqn}
    stack = [fqn]
    while stack:
        current = elements.get(stack.pop())
        if current is None:
            continue
        for child in current.children:
            if child.fqn not in found:
                found.add(child.fqn)
                stack.append(child.fqn)
    return found


def _resolve_ref(name: str | None, scope: str | None, elements: dict[str, Element]) -> str | None:
    """从作用域向外解析元素引用。短名只有唯一后缀匹配时才采用。"""
    if not name:
        return None
    if name in elements:
        return name
    prefix = scope.split(".") if scope else []
    while True:
        candidate = ".".join([*prefix, name]) if prefix else name
        if candidate in elements:
            return candidate
        if not prefix:
            break
        prefix.pop()
    suffix = f".{name}"
    matches = [fqn for fqn in elements if fqn == name or fqn.endswith(suffix)]
    if len(matches) == 1:
        return matches[0]
    return None


def _boundary_neighbors(selected: set[str], relations: list[tuple[str, str]]) -> set[str]:
    """补上连到已选节点、但自己不在选中集合里的关系端点。"""
    extra: set[str] = set()
    for source, target in relations:
        source_in = _touches(source, selected)
        target_in = _touches(target, selected)
        if source_in and not target_in:
            extra.add(target)
        elif target_in and not source_in:
            extra.add(source)
    return extra


def _touches(fqn: str, selected: set[str]) -> bool:
    """FQN 自己在集合里，或是集合中某个元素的后代。"""
    if fqn in selected:
        return True
    return any(fqn.startswith(item + ".") for item in selected)


def _nodes_from_facts(facts: _ModelFacts) -> dict[str, dict[str, str]]:
    """为模型里的每个元素写一张 inferred 卡片。显示名优先用标题。"""
    nodes: dict[str, dict[str, str]] = {}
    for element in facts.elements.values():
        nodes[element.fqn] = {
            "id": element.fqn,
            "displayName": facts.titles.get(element.fqn) or element.name,
            "responsibility": facts.descriptions.get(element.fqn, ""),
            "evidence": "inferred",
        }
    return nodes


def _read_project_source(model: Path) -> str:
    """读入 LikeC4 项目里的全部 ``.c4``。多文件模型的视图不一定写在入口那一个文件里。"""
    directory = model if model.is_dir() else model.parent
    files = sorted(path for path in directory.glob("*.c4") if path.is_file())
    if not files and model.is_file():
        return model.read_text(encoding="utf-8")
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def _guess_layer(view_id: str, body: str) -> str:
    """优先用生成器写下的 layer 标记，否则按视图 id 归到教材层级。"""
    marked = _LAYER.search(body)
    if marked:
        return marked.group(1)
    if view_id in {"index", "overview"}:
        return "overview"
    if view_id.startswith("subpackage_"):
        return "subpackage"
    if view_id.startswith("story"):
        return "story"
    if view_id.startswith("audit") or view_id.startswith("eng_"):
        return "audit"
    if view_id.startswith("module_"):
        return "module"
    return "module"


def _first_group(pattern: re.Pattern[str], text: str) -> str:
    """取第一个捕获组里实际写了字的那一组。"""
    match = pattern.search(text)
    if not match:
        return ""
    return next((group for group in match.groups() if group), "")


def _unescape(value: str) -> str:
    """还原 LikeC4 单引号字符串里的转义。"""
    return value.replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\")


def _install_argv(pm: list[str], shell: Path) -> list[str]:
    """有锁文件就按锁安装，避免薄壳构建时悄悄升级依赖。"""
    name = Path(pm[0]).name.lower()
    if name.startswith("pnpm") and (shell / "pnpm-lock.yaml").is_file():
        return [*pm, "install", "--frozen-lockfile"]
    if name.startswith("npm") and (shell / "package-lock.json").is_file():
        return [*pm, "ci"]
    return [*pm, "install"]


def _vite_argv(pm: list[str]) -> list[str]:
    """调用项目本地的 Vite。npm 需要 ``--`` 才不会把 build 当成自己的参数。"""
    name = Path(pm[0]).name.lower()
    if name.startswith("npm"):
        return [*pm, "exec", "--", "vite", "build"]
    return [*pm, "exec", "vite", "build"]


def _run_checked(
    runner: Any,
    argv: list[str],
    cwd: Path,
    stage: str,
    message: str,
    *,
    env: dict[str, str] | None = None,
    scan: bool = False,
) -> CommandResult:
    """跑一条命令。``scan`` 为真时连同假绿文本一起拒绝。"""
    proc = runner(argv, cwd, env=env, timeout=GUIDE_COMMAND_TIMEOUT_SECONDS)
    if scan:
        report = scan_likec4_streams(proc.stdout or "", proc.stderr or "", proc.returncode)
        if not report.ok:
            payload = report.to_dict()
            payload["stage"] = stage
            raise Likec4GateError(message, payload)
        return proc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().replace("\n", " ")[:400]
        raise Likec4GateError(
            f"{message}：{tail}" if tail else message,
            {"ok": False, "stage": stage, "hits": [], "exitCode": proc.returncode},
        )
    return proc
