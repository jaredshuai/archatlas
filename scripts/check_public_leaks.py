#!/usr/bin/env python3
"""公开仓脱敏守卫：扫描全部 git 跟踪文件，命中敏感模式即失败（退出码 1）。

只使用**通用正则**，不硬编码任何真实私有仓库名、IP 或密钥；本文件自身的模式定义
通过路径排除，避免自命中。CI 与本地均可运行：

    uv run python scripts/check_public_leaks.py
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

# (名称, 正则, 说明)。全部是通配模式；具体值不得写入公开仓。
PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "private-ipv4-rfc1918",
        re.compile(r"\b(?:10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2})\b"),
        "RFC1918 私网 IPv4 地址",
    ),
    (
        "github-token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        "GitHub Token / Fine-grained PAT",
    ),
    (
        "aws-access-key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "AWS Access Key ID",
    ),
    (
        "openai-style-key",
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
        "OpenAI 风格 API Key",
    ),
    (
        "slack-token-or-hook",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b|https://hooks\.slack\.com/"),
        "Slack Token 或 Incoming Webhook",
    ),
    (
        "private-key-block",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        "PEM 私钥块",
    ),
    (
        "vault-archive-url",
        re.compile(r"https?://(?:www\.)?github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]*-vault(?:\.git)?/?\b"),
        "指向 *-vault 私有归档仓的完整 GitHub URL",
    ),
]

# 二进制或不需要扫描的扩展名
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".lock", ".woff", ".woff2", ".ttf"}


def tracked_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    ).stdout
    return [REPO_ROOT / entry.decode("utf-8") for entry in output.split(b"\0") if entry]


def main() -> int:
    findings: list[str] = []
    scanned = 0
    for path in tracked_files():
        if path == SELF or path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        for name, pattern, description in PATTERNS:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                # 报告位置与模式名，不回显匹配到的敏感值本身
                findings.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{line}  [{name}] {description}")

    if findings:
        print(f"脱敏守卫失败：{len(findings)} 处命中（扫描 {scanned} 个文件）", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"脱敏守卫通过：扫描 {scanned} 个跟踪文件，零命中")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
