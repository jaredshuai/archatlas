"""把 LikeC4 模型编译成 ReactLikeC4 单文件薄导览壳。

流程：定位仓内 ``guide_shell``，必要时用 pnpm 安装依赖，``likec4 gen react`` 生成绑定了模型的
组件，把 ``guide-manifest.json``（没有就从视图标题合成一份）放进临时目录，再用 Vite
单文件插件打包。交付前清掉 CSS ``url(http`` 并跑离线审计。门禁失败不写 ``--out``。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from archatlas.guide.budget import extract_view_bodies
from archatlas.guide.manifest import SCHEMA_VERSION
from archatlas.likec4_gate.false_green import scan_likec4_streams
from archatlas.likec4_gate.offline import audit_offline_html, neutralize_external_css_urls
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
        cleaned = neutralize_external_css_urls(html_path.read_text(encoding="utf-8"))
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
    """读取模型旁边的 ``guide-manifest.json``。没有文件时从视图标题合成一份只读旁白。"""
    directory = model if model.is_dir() else model.parent
    candidate = directory / "guide-manifest.json"
    if candidate.is_file():
        loaded = json.loads(candidate.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
    return synthesize_guide_manifest(model)


def synthesize_guide_manifest(model: Path) -> dict[str, Any]:
    """从 ``.c4`` 的 view 标题和描述抽出旁白。节点清单留空，不编造 nodeIds。"""
    source = _read_project_source(model)
    found = extract_view_bodies(source)
    views: list[dict[str, Any]] = []
    for view_id, body in found:
        title = _first_group(_TITLE, body) or view_id
        narration = _unescape(_first_group(_DESCRIPTION, body) or "")
        views.append(
            {
                "id": view_id,
                "title": _unescape(title),
                "layer": _guess_layer(view_id, body),
                "narration": narration or "这张视图没有写 description。",
                "narrationEvidence": "inferred",
                "nodeIds": [],
                "nodeBudget": {"passed": True, "actualNodes": 0, "countSource": "projected"},
                "edges": [],
                "recommendedNext": [],
            }
        )
    for view in views:
        view["recommendedNext"] = [
            {"viewId": other["id"], "label": other["title"]} for other in views if other["id"] != view["id"]
        ][:4]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generator": "archatlas-map-guide-synthesize",
        "views": views,
        "nodes": {},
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
        "needsConfirmation": ["未找到 guide-manifest.json，右栏只有从 .c4 标题抽出的旁白。"],
    }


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
