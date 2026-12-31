# Claude Code 可选 Hooks 模板

本目录提供两个**仅适用于 Claude Code** 的可选本地 hook 脚本，把部分确定性检查和常见误操作从纯提示词升级为自动触发：

- `pretool_guard.py`（`PreToolUse`）：拦截常见的 `git push --force` / `-f` / `--force-with-lease` / `+refspec`，以及通过 `Edit`/`Write`/`MultiEdit`/`NotebookEdit` 对 `USER.md` 或常见密钥/环境文件（`.env`、`.env.*`（不含 `.example`/`.sample`/`.template`/`.dist`）、`*.pem`/`*.key`/`*.p12`/`*.pfx`、`id_rsa`/`id_ed25519`/`id_ecdsa`/`credentials.json`）的自动修改。命中时向 `stderr` 输出原因并以退出码 `2` 阻止执行。
- `stop_check.py`（`Stop`）：在 Git 工作区内自动运行 `git diff --check` 与 `git diff --cached --check`；发现尾随空格或冲突标记时返回 `{"decision": "block", "reason": "..."}` 阻止直接结束，且严格尊重 `stop_hook_active: true` 以防止无限循环。

## 平台与安全边界

- **仅限 Claude Code**：Antigravity App、Codex、Grok Build 的扩展机制不同，不应假设本模板跨平台等价。
- **不是权限隔离**：本地 hook 只用于早期防呆和确定性提醒，不是 OS 沙箱、凭据边界或 ACL（例如 `Bash` 仍可通过其他命令读写文件）。
- **不会主动安装**：需要用户自行复制并手动合并配置。

## 安装

在 Shiki 仓库根目录执行：

```bash
mkdir -p ~/.claude/hooks
cp -i hooks/claude/pretool_guard.py hooks/claude/stop_check.py ~/.claude/hooks/
```

然后打开 `~/.claude/settings.json`，手动合并 [`settings.snippet.json`](./settings.snippet.json) 中的 `hooks` 节点（**不要直接覆盖**已有 `settings.json`）。注意 `Stop` 事件按 Claude Code 规范不包含 `matcher` 字段。

## 快速验证

运行仓库测试覆盖正负用例与 `stop_hook_active` 防循环：

```bash
python3 -m unittest evals/tests/test_claude_hooks.py
```

也可以手动喂入 JSON 验证（预期第一条退出码 `2`，第二条退出码 `0`）：

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"git push --force origin main"}}' | python3 ~/.claude/hooks/pretool_guard.py; echo "exit=$?"
echo '{"tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | python3 ~/.claude/hooks/pretool_guard.py; echo "exit=$?"
echo '{"stop_hook_active":true,"cwd":"."}' | python3 ~/.claude/hooks/stop_check.py; echo "exit=$?"
```
