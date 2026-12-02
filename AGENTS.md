## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues and use the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, and `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Use the single-context domain layout with root `GLOSSARY.md` and `docs/adr/`. See `docs/agents/domain.md`.

<!-- lazypack:start block=resident-discipline src=DECISIONS.md@0.7.0 gen=743fede224a031e1 input=cb7dc5da614478d8 fp=6a4f8376ab719563 -->
## 工程纪律指针 (lazypack-discipline)

> 派生自 lazypack-discipline 固定层 DECISIONS.md@0.7.0（依据 lazypack-setup 内置快照编译，来源内容标识: 6f537b1ef390cbbfa9cea245fc615cb5f727fe2b；离线事实源查阅 lazypack-setup/references/DECISIONS.md）。本段为受管托管区，请勿手工破坏标记行。

- **纪律唯一事实源**：固定层规则跨项目不变。如需修改固定层，须走 [多 AI 讨论章程（§9）](docs/agents/section9-discussion-protocol.md)。
- **双角色门禁要求**：执行者和审查者都必须运行适用的质量门禁；未接线、不适用、运行失败等按事实报告，不宣称通过或已生效。
- **角色与职责**：查阅 [docs/agents/roles.md](docs/agents/roles.md)，遵循各角色防撞车边界与项目指引。
- **文档归属**：查阅 [docs/ARTIFACTS.md](docs/ARTIFACTS.md)，按登记的权威范围读取和维护产物。
- **编码标准**：代码实现与审查时查阅 [CODING_STANDARDS.md](CODING_STANDARDS.md)。
- **提交与发布**：提交或发版前查阅 [RELEASE.md](RELEASE.md)，按项目层方案与授权执行。
<!-- lazypack:end block=resident-discipline -->
