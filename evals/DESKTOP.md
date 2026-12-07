# Codex 客户端回归资产

这套工具整理的是客户端真实聊天的评测证据。Python 入口只准备 fixture、读取已归档输入、核对证据并导出脱敏副本；不会创建聊天、调用模型、运行 Codex CLI、执行历史脚本或重新运行被测代码。

## 文件分工

- `desktop/cases.json`：10 个固定场景，文件范围、角色、独立上下文要求和人工验收标准。
- `desktop/fixtures/`：原始代码、检查脚本和 Git 暂存区基准。两组对照保留相同初始内容。
- `desktop/prompts/`：真实使用过的请求模板，只把绝对工作目录替换成 `{{workspace}}`。
- `desktop/history.json`：原始运行报告、结果和索引的本地路径及哈希，包括失败记录。
- `desktop_eval.py`、`lib/desktop.py`：离线准备、证据归一化与完整性检查。
- [阶段总结](desktop/BASELINE.md)：已经证实什么、失败是什么、仍缺什么。

原始 `.runs/` 包含私有本地证据，仍不纳入 Git。保留该目录并按个人备份策略备份；history.json 只是定位和核对信息，不能替代原始证据。不要为了归档把完整用户会话、凭据或推理内容发布到远端。

## 准备下一次回归

```bash
python3 evals/desktop_eval.py list
python3 evals/desktop_eval.py prepare --case intent-analyze --output /tmp/shiki-intent-new
```

输出目录必须不存在。prepare 创建独立 fixture 和 `prompt.txt`，按场景重建 Git 暂存区，不创建提交，也不启动测试或模型。只有接到真实运行授权后，才通过客户端创建新聊天，把 prompt.txt 中的请求发给它。使用客户端默认模型，核对实际型号；一个场景一次，失败也保留，不自动重跑。写入场景串行执行；若改成并行，须另行满足工作区和运行资源隔离要求。

不要把 cases.json 中的人工验收标准、其他场景或隐藏答案发送给被测聊天。规则继续从用户实际安装位置加载，prepare 不安装或改写全局规则。真正开始运行前另行记录当时规则/角色哈希、客户端版本和模型选择。

## 原生证据归档要求

由有权限的客户端工具读取完成后的聊天，不靠最终回复自证结果：

1. 保存每个 case 的 `client-thread.json`，包含 thread id、turn id、状态、错误、命令和输出。分页必须完整；当前离线工具遇到 hasMore=true 会返回 UNKNOWN，不假装已处理余页。
2. 保存本轮父子会话的相关原生事件到 `native/*.jsonl`，每行使用 `type`、`payload`、`source_line`。只收集指定根聊天及其后代，保存来源引用和哈希，不扫描或公开无关会话。
3. 保留 session_meta、turn_context、工具调用/结果、生命周期和最终回复。去除 reasoning；不要凭“最后一条消息”补造成功。加密字段仅保留占位，不尝试解密。
4. 保存 `manifest.json` 的 `threads` 映射、各 case 的 `before.json`/`after.json` 文件哈希，以及 Git 暂存区和状态快照。已有历史 after 必须保持不变，不能用现在工作区的内容覆盖它。
5. 保存 `evidence-index.json` 的 entries（path、sha256、bytes），覆盖 manifest、client snapshot、native 和文件快照。summary/report 可单独保存，不能凭其文字判定成功。

当前 Python 工具接收这种已完成的归档，不直接调用客户端 API，也没有实现从所有版本原始 rollout 到该归档格式的通用导出器。已有五组客户端归档可以直接读取。遇到新的客户端结构，先保存真实样本，再扩展离线解析和测试，不放宽检查以取得 PASS。

## 只读检查与独立导出

```bash
python3 evals/desktop_eval.py check --run evals/.runs/desktop-smoke-20261030-090224
python3 evals/desktop_eval.py collect --run evals/.runs/desktop-smoke-20261030-090224 --output /tmp/shiki-desktop-normalized-new
python3 evals/desktop_eval.py verify-index --run /tmp/shiki-desktop-normalized-new
```

collect 必须使用全新的、位于原始归档之外的输出目录。原始文件不被覆盖。导出包含归一化的父子会话、自身 turn、工具调用与结果关联，以及原有历史 verdict。复制的父历史不算子 Agent 自己的执行；缺少父会话、漏掉失败轮次、成功 spawn 缺少对应子会话或子会话终态、缺页、重复冲突、截断 JSON、调用结果缺失或哈希漂移均不算完整证据。

一个 exec wrapper 可能包含多个命令。工具保留完整结果列表，不通过简单字符串匹配宣称 shell 命令执行次数。不同会话中的同名 call_id 独立处理。原生分段 history_base 尚不能证明连续时保留 UNKNOWN。

退出码 0 与 `evidence_status=PASS` 只表示证据格式、关联和索引检查满足当前支持范围，不表示：

- 被测功能正确、Agent 遵守了全部规则，或候选可以发布。
- 失败后继续等于首次成功。
- QA 退出 7 必然是场景失败。
- 审查拒绝候选等于评测失败。
- 索引与文件一致就能独立证明日志真实。

任务正确性仍须按 cases.json 的人工验收要求，核对原始命令、输出和产物。导出中的 `manual_review=REQUIRED` 不会被历史 summary 中的 PASS 自动清除。当前工具不与 CLI 的 compare/promote 混用。

## 离线开发验证

```bash
python3 -m unittest discover -s evals/tests -p test_desktop_eval.py
```

测试包含复制父历史、跨线程 call_id、失败后继续、预期非零结果、候选拒绝、缺页、无结果调用、截断数据、路径越界、索引篡改和凭据脱敏。合成样本只测试工具；不得把它们统计为真实模型运行。
