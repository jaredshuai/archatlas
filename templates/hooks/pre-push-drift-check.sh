#!/usr/bin/env bash
# ArchAtlas pre-push 钩子：推送前核验漂移，有漂移就拦住。
#
# 安装：cp templates/hooks/pre-push-drift-check.sh .git/hooks/pre-push && chmod +x .git/hooks/pre-push
# 绕过（仅限明知有漂移、准备在 PR 里说明的情况）：git push --no-verify
#
# 行为：以本地远端分支为基线做增量对账；远端分支不存在（首次推送）时退回全量。
# 退出码：0 放行；非 0 拦截并提示。

set -euo pipefail

REPO="${ARCHATLAS_REPO:-.}"
MODEL="${ARCHATLAS_MODEL:-arch/model.c4}"

if ! command -v uv >/dev/null 2>&1; then
  echo "pre-push: 未找到 uv 命令，跳过漂移检查（安装 uv 后在项目环境中添加 ArchAtlas）" >&2
  exit 0
fi

if [ ! -f "$MODEL" ]; then
  echo "pre-push: 未找到 $MODEL，跳过漂移检查（可运行 uv run archatlas init 生成候选图）" >&2
  exit 0
fi

# 从 stdin 读取被推送的 ref：<local ref> <local sha> <remote ref> <remote sha>
BASE=""
while read -r _local_ref _local_sha remote_ref _remote_sha; do
  if [ -n "$_remote_sha" ] && [ "$_remote_sha" != "0000000000000000000000000000000000000000" ]; then
    BASE="$_remote_sha"
    break
  fi
done

echo "pre-push: uv run archatlas check（基线：${BASE:-无，退回全量}）" >&2
if [ -n "$BASE" ]; then
  uv run archatlas check --repo "$REPO" --model "$MODEL" --changed-since "$BASE"
else
  uv run archatlas check --repo "$REPO" --model "$MODEL"
fi
