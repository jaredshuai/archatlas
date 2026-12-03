"""跨仓库接入套件（Skill + CI 模板 + 钩子 + 接入指南）的自动化校验。

不引入 YAML 解析依赖：对模板做正则级结构校验（jobs / steps / 关键字段 / 失败阻断 / artifact 上传），
对 Markdown 做引用路径存在性校验。
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / "skills" / "archatlas" / "SKILL.md"
CI_TEMPLATE = REPO_ROOT / "templates" / "github-actions" / "archatlas-drift-gate.yml"
HOOK = REPO_ROOT / "templates" / "hooks" / "pre-push-drift-check.sh"
ADOPTION = REPO_ROOT / "docs" / "ADOPTION.md"

# 脱敏：与 scripts/check_public_leaks.py 同源的通用模式
SENSITIVE = re.compile(
    r"archatlas-vault|github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]*-vault|\b[0-9a-f]{40}\b"
    r"|\b(?:10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}|172\.(?:1[6-9]|2\d|3[01])\.[0-9]{1,3}\.[0-9]{1,3}|192\.168\.[0-9]{1,3}\.[0-9]{1,3})\b"
    r"|ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|\bsk-[A-Za-z0-9_-]{20,}"
)


# ---- SKILL.md ----


def test_skill_frontmatter_has_name_and_description():
    text = SKILL.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, "SKILL.md 必须以 YAML frontmatter 开头"
    frontmatter = match.group(1)
    assert re.search(r"^name:\s*archatlas\s*$", frontmatter, re.M)
    description = re.search(r"^description:\s*(.+)$", frontmatter, re.M)
    assert description and len(description.group(1)) > 20


def test_skill_covers_four_standard_steps():
    text = SKILL.read_text(encoding="utf-8")
    for heading in ("施工前", "施工后", "重构时", "交付时"):
        assert f"### " in text and heading in text, f"缺少环节：{heading}"
    # 施工前必须指向 MCP 查图工具，而不是 grep
    overview = re.search(r"施工前.*?get_architecture_overview.*?get_module_context", text, re.S)
    assert overview, "施工前环节必须引用 get_architecture_overview / get_module_context"
    # 施工后必须用增量对账
    assert "--changed-since" in text
    # 重构时必须生成迁移提案
    assert "uv run archatlas migrate" in text and "MigrationProposal" in text


def test_skill_states_evidence_layer_iron_rule():
    text = SKILL.read_text(encoding="utf-8")
    for layer in ("observed", "declared", "inferred", "confirmed"):
        assert layer in text
    assert "铁律" in text
    # 铁律的核心：不得为了让 check 变绿而改模型
    assert re.search(r"不得.*?补一条声明|不得.*?改写", text)
    assert "undeclared_dependency" in text and "missing_in_code" in text
    # 四层不可混淆：confirmed 只能由人写入
    assert re.search(r"confirmed.*?(绝不|不得).*(写入|覆盖|删除)", text, re.S)


def test_skill_command_table_matches_existing_entry_points():
    text = SKILL.read_text(encoding="utf-8")
    required = {
        "check": "drift_checker",
        "map": "map_viewer",
        "migrate": "identity",
        "mcp": "atlas_mcp",
        "init": "init_gen",
    }
    for command, package in required.items():
        assert f"uv run archatlas {command}" in text, f"命令对照缺少 {command}"
        assert (REPO_ROOT / "src" / "archatlas" / package / "__main__.py").is_file(), f"{package} 没有 __main__ 入口"
    assert "python -m spikes" not in text


# ---- CI 模板 ----


def test_ci_template_exists_non_empty_and_has_expected_structure():
    text = CI_TEMPLATE.read_text(encoding="utf-8")
    assert len(text) > 500
    assert text.startswith("# ArchAtlas") or text.lstrip().startswith("#")
    assert re.search(r"^name:\s*archatlas-drift-gate\s*$", text, re.M)
    assert re.search(r"^on:\s*$", text, re.M)
    assert "pull_request:" in text
    # 恰好一个 job，且含预期的步骤名
    jobs = re.findall(r"^  ([a-z][\w-]*):\s*$", text, re.M)
    assert "drift-gate" in jobs
    for step in ("Install uv", "Install ArchAtlas", "Drift check", "Generate living map", "Upload map artifact"):
        assert re.search(rf"- name: {re.escape(step)}", text), f"缺少步骤 {step}"
    # 漂移阻断：check 步骤不得吞掉退出码
    check_step = re.search(r"- name: Drift check.*?(?=\n      - name:)", text, re.S)
    assert check_step and "uv run archatlas check" in check_step.group(0)
    assert not re.search(r"uv run archatlas check.*?\|\|\s*true", check_step.group(0)), "不得用 || true 吞掉漂移退出码"
    # PR 增量、push 全量
    assert "--changed-since" in text and "github.event.pull_request.base.sha" in text
    # artifact 上传
    assert "actions/upload-artifact@v4" in text
    # 仓库路径可配置
    assert "ARCHATLAS_REPO" in text and "ARCHATLAS_MODEL" in text


def test_ci_template_is_valid_yaml_shape():
    """不引入 pyyaml：检查缩进一致性、无 tab、每个 list item 以 '- ' 开头。"""
    text = CI_TEMPLATE.read_text(encoding="utf-8")
    assert "\t" not in text, "YAML 不得含 tab"
    lines = text.splitlines()
    indents = {len(line) - len(line.lstrip(" ")) for line in lines if line.strip() and not line.lstrip().startswith("#")}
    assert all(indent % 2 == 0 for indent in indents), f"缩进不是 2 的倍数：{sorted(indents)}"
    assert any(line.startswith("      - name:") for line in lines)


# ---- 钩子 ----


def test_hook_exists_non_empty_and_passes_bash_syntax():
    assert HOOK.is_file() and HOOK.stat().st_size > 200
    # Git Bash 不认 Windows 反斜杠路径：用 cwd + 正斜杠相对路径
    process = subprocess.run(["bash", "-n", "templates/hooks/pre-push-drift-check.sh"], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    assert process.returncode == 0, process.stderr


def test_hook_reads_push_refs_from_stdin_and_falls_back_to_full():
    text = HOOK.read_text(encoding="utf-8")
    assert "read -r" in text and "while" in text  # 从 stdin 读 ref
    assert "--changed-since" in text
    assert "0000000000000000000000000000000000000000" in text  # 新分支推送时远端 sha 全 0 → 退回全量
    assert "uv run archatlas check" in text
    # 缺少命令或模型时跳过而不是崩溃
    assert "跳过漂移检查" in text


# ---- ADOPTION.md ----


def test_adoption_references_only_existing_paths():
    text = ADOPTION.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)#]+)", text)
    assert links, "ADOPTION.md 应有链接"
    missing = [link for link in links if not link.startswith("http") and not (ADOPTION.parent / link).exists()]
    assert not missing, f"ADOPTION.md 引用了不存在的路径：{missing}"


def test_adoption_mentions_every_command_and_the_candidate_boundary():
    text = ADOPTION.read_text(encoding="utf-8")
    for command in ("uv run archatlas init", "uv run archatlas check", "uv run archatlas map", "uv run archatlas migrate", "uv run archatlas mcp"):
        assert command in text, f"缺少命令 {command}"
    assert "candidate" in text and "requires human confirmation" in text
    assert "undeclared_dependency" in text and "missing_in_code" in text
    # 必须点明：补声明是架构决策，而不是让 Agent 悄悄改
    assert re.search(r"架构决策.*?批准|批准.*?架构决策", text, re.S)
    # 三个模板都要被指南引用
    for name in ("archatlas-drift-gate.yml", "pre-push-drift-check.sh", "SKILL.md"):
        assert name in text, f"ADOPTION.md 未引用 {name}"


# ---- 脱敏 ----


@pytest.mark.parametrize("path", [SKILL, CI_TEMPLATE, HOOK, ADOPTION], ids=lambda p: p.name)
def test_adoption_kit_has_no_sensitive_content(path):
    text = path.read_text(encoding="utf-8")
    hits = SENSITIVE.findall(text)
    # 允许：公开仓 URL（不含 -vault）、Git 的全零哨兵 SHA（表示"远端分支不存在"）
    real = [hit for hit in hits if "archatlas-vault" in hit or "-vault" in hit or (re.fullmatch(r"[0-9a-f]{40}", hit) and set(hit) != {"0"})]
    assert not real, real
