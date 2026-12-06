"""用官方 LikeC4 1.61.1 把模型编译成单文件 HTML，并套上两道硬门禁。

``validate`` 和 ``build`` 都要扫描 stdout / stderr。通过之后去掉 CSS 里的 http 字体地址，
再审计交付文件。门禁失败时不把 HTML 写到 ``--out``。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Protocol

from archatlas.likec4_gate.false_green import scan_likec4_streams
from archatlas.likec4_gate.offline import (
    audit_offline_html,
    neutralize_external_css_urls,
    neutralize_external_dynamic_imports,
)

LIKEC4_VERSION = "1.61.1"
# 冷启动 npx 下载加上中等模型的 validate/build。单次调用超过这个时间就当成门禁失败。
LIKEC4_COMMAND_TIMEOUT_SECONDS = 300


class CommandResult(Protocol):
    """``subprocess.CompletedProcess`` 里编译通道实际读到的三个字段。"""

    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str], Path], CommandResult]


class Likec4GateError(Exception):
    """编译通道被门禁拒绝，或本机没有可用的 LikeC4 1.61.1。"""

    def __init__(self, message: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.report = report or {"ok": False, "hits": []}


def resolve_likec4_invocation() -> list[str] | None:
    """返回钉死 1.61.1 的命令。没有 npx、也没有 likec4 可执行文件时返回 None。"""
    npx = shutil.which("npx")
    if npx:
        return [npx, "-y", f"likec4@{LIKEC4_VERSION}"]
    binary = shutil.which("likec4")
    if binary:
        return [binary]
    return None


def run_subprocess(
    argv: list[str],
    cwd: Path,
    *,
    env: dict[str, str] | None = None,
    timeout: float | None = LIKEC4_COMMAND_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    """运行命令并捕获文本。Windows 上的 ``npx.cmd`` 经 ``cmd /c`` 转发，避免找不到批处理。

    超时会变成结构化 ``Likec4GateError``，而不是把 ``TimeoutExpired`` 直接抛给 CLI。
    """
    command: list[str] | str
    use_shell = False
    if os.name == "nt" and Path(argv[0]).suffix.lower() in {".cmd", ".bat"}:
        command = subprocess.list2cmdline(argv)
        use_shell = True
    else:
        command = argv
    try:
        return subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            shell=use_shell,
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        limit = int(timeout or 0)
        raise Likec4GateError(
            f"命令超时（{limit} 秒）",
            {"ok": False, "stage": "timeout", "hits": [], "timeoutSeconds": limit},
        ) from exc


def compile_single_file(
    model: Path,
    out: Path,
    *,
    runner: Runner = run_subprocess,
    invocation: list[str] | None = None,
) -> dict[str, Any]:
    """编译 ``model`` 所在目录，并把通过门禁的 HTML 写到 ``out``。

    返回结构化报告。调用方在 ``Likec4GateError`` 时不必再写文件。
    """
    project = model if model.is_dir() else model.parent
    if not project.exists():
        raise Likec4GateError(f"模型目录不存在：{project}", {"ok": False, "stage": "prepare", "hits": []})
    command = list(invocation) if invocation is not None else resolve_likec4_invocation()
    if not command:
        raise Likec4GateError(
            "未找到 npx 或 likec4，无法调用 LikeC4 1.61.1",
            {"ok": False, "stage": "prepare", "hits": []},
        )
    _assert_version(command, runner, project)
    validate = runner([*command, "validate", "--json", "."], project)
    validate_report = scan_likec4_streams(validate.stdout or "", validate.stderr or "", validate.returncode)
    if not validate_report.ok:
        report = validate_report.to_dict()
        report["stage"] = "validate"
        raise Likec4GateError("likec4 validate 未通过硬门禁（退出码或 stderr 诊断）", report)
    with tempfile.TemporaryDirectory(prefix="archatlas-likec4-") as tmp:
        build_dir = Path(tmp)
        build = runner(
            [*command, "build", "--output-single-file", "--use-hash-history", "-o", str(build_dir), "."],
            project,
        )
        build_report = scan_likec4_streams(build.stdout or "", build.stderr or "", build.returncode)
        if not build_report.ok:
            report = build_report.to_dict()
            report["stage"] = "build"
            raise Likec4GateError("likec4 build 未通过硬门禁（退出码或 stderr 诊断）", report)
        html_path = _find_html(build_dir)
        cleaned = neutralize_external_dynamic_imports(
            neutralize_external_css_urls(html_path.read_text(encoding="utf-8"))
        )
        offline_hits = audit_offline_html(cleaned)
        if offline_hits:
            raise Likec4GateError(
                "生成的 HTML 仍有外链，离线门禁失败",
                {
                    "ok": False,
                    "stage": "offline",
                    "exitCode": 0,
                    "hits": [hit.to_dict() for hit in offline_hits],
                    "jsonValid": None,
                    "totalErrors": None,
                },
            )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(cleaned, encoding="utf-8")
    passed = validate_report.to_dict()
    passed["stage"] = "done"
    passed["offlineHits"] = []
    return passed


def _assert_version(command: list[str], runner: Runner, cwd: Path) -> None:
    """``npx -y likec4@1.61.1`` 已经钉死版本。裸 ``likec4`` 必须自报这个版本。"""
    if any(part.startswith("likec4@") for part in command):
        return
    proc = runner([*command, "--version"], cwd)
    text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    if LIKEC4_VERSION not in text:
        found = " ".join(text.split())[:120] or "未知版本"
        raise Likec4GateError(
            f"需要 LikeC4 {LIKEC4_VERSION}，当前是 {found}",
            {"ok": False, "stage": "version", "hits": [], "exitCode": proc.returncode},
        )


def _find_html(directory: Path) -> Path:
    """在构建目录里找单文件 HTML，优先 ``index.html``。"""
    files = sorted(path for path in directory.rglob("*.html") if path.is_file())
    if not files:
        raise Likec4GateError(
            "likec4 build 没有产出 HTML",
            {"ok": False, "stage": "build", "hits": []},
        )
    for path in files:
        if path.name == "index.html":
            return path
    return files[0]
