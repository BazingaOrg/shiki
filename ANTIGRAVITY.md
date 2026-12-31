# Antigravity App 桌面版配置

桌面端从 [GEMINI.md](./antigravity/GEMINI.md) 加载 Shiki 的九条常驻工作原则。主会话默认直接负责设计、修改、测试与交付，**无需安装自定义三件套子代理**：

- **独立只读调查 / 新鲜上下文审查**：直接调用 Antigravity 内置的 `research` 子代理（`Model: "inherit"`，自带只读沙箱，支持读文件与只读检索，无文件写入工具）。
- **并发写入隔离 / 长日志隔离**：按需调用 Antigravity 内置的 `self` 子代理（并发写入使用 `Workspace: "branch"` 创建独立 Git worktree；长测试日志隔离使用 `Workspace: "inherit"`）。

## 安装

在 Shiki 仓库根目录运行下面的命令。若已有同名文件，在覆盖提示处选 `n`，比较后手动合并。

```sh
cp -i antigravity/GEMINI.md ~/.gemini/GEMINI.md
```

若规则仅用于单个项目，放到项目根目录的 `GEMINI.md`（桌面端也会发现 `AGENTS.md`）。已有用户级全局规则时，项目级只补该项目独有的约束。[规则发现](https://antigravity.google/docs/rules/) · [配置来源与优先级](https://antigravity.google/docs/customization-discovery/)

如需按需启用仓库附带的三个 Skill（`product-ux-review`、`verified-review`、`audit-agent-instructions`），可将 `skills/*` 复制到跨客户端共享的 `~/.agents/skills/`（或项目 `.agents/skills/`）。

## 在桌面端验证

1. 打开 **Settings → Projects → 当前项目 → Customizations**，确认全局 `GEMINI.md` 与已安装的 Skills 被发现。
2. 在新对话中按需测试独立只读审查：将一份真实改动和验收条件交给新启动的内置 `research` 子代理（只读、继承主模型），确认它能独立读取源码、检索上下文并返回 `PASS/FAIL` 与具体发现，而不修改文件。
