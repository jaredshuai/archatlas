"""公开仓脱敏守卫（scripts/check_public_leaks.py）的自动化测试。

全部探针均在运行期拼接生成，避免测试文件自身触发正则扫描误报。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts import check_public_leaks

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_public_leaks.py"


def _init_git_repo(root: Path, files: dict[str, bytes | str]) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def test_real_repository_passes_and_scans_lockfile():
    tracked = {p.relative_to(REPO_ROOT).as_posix() for p in check_public_leaks.tracked_files(REPO_ROOT)}
    assert "uv.lock" in tracked

    scanned, findings, errors = check_public_leaks.scan_repo(REPO_ROOT)
    assert errors == []
    assert findings == []
    assert scanned >= len(tracked) - 1  # 除自身外全部纯文本跟踪文件（含 uv.lock）均被扫描

    process = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert process.returncode == 0, process.stderr
    assert "零命中" in process.stdout


def test_detects_all_synthetic_secret_probes_without_echoing_values(tmp_path):
    probes = {
        "private-ipv4-rfc1918": [
            "10." + "0.1.42",
            "172." + "16.5.9",
            "192." + "168.10.20",
        ],
        "github-token": [
            "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6",
            "github_pat_" + "11ABCDEFG_" + "x" * 24,
        ],
        "aws-access-key": [
            "AKIA" + "IOSFODNN7EXAMPLE",
        ],
        "aws-secret-key": [
            "AWS_SECRET_" + "ACCESS_KEY=" + "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        ],
        "openai-style-key": [
            "sk-" + "proj_" + "AbCdEfGhIjKlMnOpQrStUvWxYz",
        ],
        "slack-token-or-hook": [
            "xoxb-" + "1234567890-abcdef",
            "https://hooks." + "slack.com/services/T000/B000/XXXX",
        ],
        "private-key-block": [
            "-----BEGIN " + "RSA PRIVATE KEY-----",
        ],
        "vault-archive-url": [
            "https://github.com/example-org/" + "demo-vault",
        ],
    }

    all_values = [val for vals in probes.values() for val in vals]
    content = "\n".join(all_values) + "\n"
    _init_git_repo(tmp_path, {"notes.txt": content})

    scanned, findings, errors = check_public_leaks.scan_repo(tmp_path, exclude_paths=set())
    assert scanned == 1
    assert errors == []
    assert len(findings) == len(all_values)
    joined = "\n".join(findings)
    for pattern_name in probes:
        assert f"[{pattern_name}]" in joined
    # 严禁回显命中到的敏感原文
    for secret_val in all_values:
        assert secret_val not in joined


def test_lockfile_is_scanned_for_leaks(tmp_path):
    secret = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
    _init_git_repo(tmp_path, {"uv.lock": f'# url = "https://{secret}@example.com"\n'})

    scanned, findings, errors = check_public_leaks.scan_repo(tmp_path, exclude_paths=set())
    assert scanned == 1
    assert errors == []
    assert len(findings) == 1
    assert "uv.lock:1" in findings[0]
    assert "[github-token]" in findings[0]
    assert secret not in findings[0]


def test_non_utf8_file_is_not_skipped_fail_open(tmp_path):
    probe_ip = "192." + "168.88.99"
    raw = b"\xff\xfe\x00\x00\n# comment\n" + probe_ip.encode("ascii") + b"\n"
    _init_git_repo(tmp_path, {"binaryish.txt": raw})

    scanned, findings, errors = check_public_leaks.scan_repo(tmp_path, exclude_paths=set())
    assert scanned == 1
    assert errors == []
    assert len(findings) == 1
    assert "binaryish.txt:3" in findings[0]
    assert "[private-ipv4-rfc1918]" in findings[0]


def test_read_error_fails_closed(tmp_path, monkeypatch, capsys):
    _init_git_repo(tmp_path, {"a.txt": "safe\n"})
    original_read_bytes = Path.read_bytes

    def fail_for_a(self: Path) -> bytes:
        if self.name == "a.txt":
            raise PermissionError("simulated read failure")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", fail_for_a)

    rc = check_public_leaks.main(tmp_path)
    captured = capsys.readouterr()
    assert rc == 1
    assert "读取失败" in captured.err
    assert "a.txt" in captured.err
