"""本地热更新：把 LikeC4 模型生成到 ``guide_shell/src/generated``，再起 Vite dev server。

和 ``archatlas map --renderer guide`` 走同一套生成与门禁（``likec4 gen react`` + 假绿扫描 +
``guide-manifest.json``），只是最后不打包单文件 HTML，方便在 IDE 里改 ``App.tsx`` /
``styles.css`` 时实时看效果。

用法（在仓库根目录）::

    uv run python scripts/guide_dev.py                    # 生成 + 起 dev server
    uv run python scripts/guide_dev.py --generate-only    # 只重新生成，模型改了之后在另一个终端跑

``--generate-only`` 不会删掉生成目录，只覆盖两个文件，这样正在运行的 Vite 能靠 HMR 接住改动。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = REPO_ROOT / "examples" / "mini-shop" / "arch" / "model.c4"
GEN_TIMEOUT_SECONDS = 600

sys.path.insert(0, str(REPO_ROOT / "src"))

from archatlas.likec4_gate.false_green import scan_likec4_streams  # noqa: E402
from archatlas.map_viewer.guide_render import (  # noqa: E402
    _install_argv,
    guide_shell_dir,
    load_guide_manifest,
    resolve_package_manager,
)
from archatlas.map_viewer.likec4_render import (  # noqa: E402
    Likec4GateError,
    resolve_likec4_invocation,
    run_subprocess,
)


def local_likec4(shell: Path) -> list[str] | None:
    """优先用薄壳里 pnpm 装好的 1.61.1，避免每次重新生成都走 npx 冷启动下载。"""
    name = "likec4.cmd" if os.name == "nt" else "likec4"
    binary = shell / "node_modules" / ".bin" / name
    return [str(binary)] if binary.is_file() else None


def generate(model: Path, shell: Path) -> Path:
    """生成 ``likec4.generated.jsx`` 和 ``guide-manifest.json``，返回生成目录。"""
    if not model.exists():
        raise SystemExit(f"error: 模型不存在：{model}")
    project = model if model.is_dir() else model.parent
    generated = shell / "src" / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    outfile = generated / "likec4.generated.jsx"
    command = local_likec4(shell) or resolve_likec4_invocation()
    if not command:
        raise SystemExit("error: 未找到 likec4，也没有 npx；先在 guide_shell 里跑 pnpm install")
    proc = run_subprocess([*command, "gen", "react", "-o", str(outfile), "."], project, timeout=GEN_TIMEOUT_SECONDS)
    report = scan_likec4_streams(proc.stdout or "", proc.stderr or "", proc.returncode)
    if not report.ok:
        raise SystemExit(f"error: likec4 gen react 未通过硬门禁\n{json.dumps(report.to_dict(), ensure_ascii=False)}")
    if not outfile.is_file():
        raise SystemExit("error: likec4 gen react 没有产出组件")
    manifest = load_guide_manifest(model)
    (generated / "guide-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    print(f"generated: {outfile.relative_to(REPO_ROOT)}  views={len(manifest.get('views', []))}")
    return generated


def serve(shell: Path, generated: Path, port: int) -> int:
    """起 Vite dev server。输出直接继承终端，Ctrl+C 退出。

    显式绑 127.0.0.1：Vite 默认的 ``localhost`` 在 Windows 上常常只解析到 ``::1``，
    IPv4 客户端会连不上。
    """
    pm = resolve_package_manager()
    if not pm:
        raise SystemExit("error: 未找到 pnpm 或 npm")
    env = os.environ.copy()
    env["ARCHATLAS_GENERATED"] = str(generated)
    argv = [*pm, "exec", "vite", "--host", "127.0.0.1", "--port", str(port), "--strictPort"]
    if os.name == "nt" and Path(argv[0]).suffix.lower() in {".cmd", ".bat"}:
        return subprocess.run(subprocess.list2cmdline(argv), cwd=shell, env=env, shell=True, check=False).returncode
    return subprocess.run(argv, cwd=shell, env=env, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    """生成模型绑定组件，然后按需起 dev server。"""
    parser = argparse.ArgumentParser(description="ArchAtlas 薄导览壳本地热更新")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="LikeC4 模型文件或目录")
    parser.add_argument("--port", type=int, default=5173, help="Vite dev server 端口")
    parser.add_argument("--generate-only", action="store_true", help="只重新生成，不起 dev server")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    shell = guide_shell_dir()
    if not (shell / "node_modules" / "vite").is_dir():
        pm = resolve_package_manager()
        if not pm:
            raise SystemExit("error: 未找到 pnpm 或 npm，无法安装薄壳依赖")
        print("installing guide_shell dependencies ...")
        subprocess.run(_install_argv(pm, shell), cwd=shell, check=True)
    generated = generate(args.model.resolve(), shell)
    if args.generate_only:
        return 0
    print(f"dev server: http://127.0.0.1:{args.port}/  (Ctrl+C 退出)")
    return serve(shell, generated, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
