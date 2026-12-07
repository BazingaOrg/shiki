# Codex 四场景 smoke

`codex_smoke.py` 是限定 Codex CLI 0.164.0 的实验性验证入口，复用原评测器的配置快照、隔离配置和 Git fixture。它不解除原完整套件的版本门，也不能把当前测试结果传给原套件的 promote 当作完整验收。

固定执行 direct、deep-reasoner、fast-worker、qa-runner 四个场景，各一次。父模型必须显式传入并核对来源，父 effort 为 high，子角色使用候选配置的继承模型及 effort。QA fixture 的预期结果是输出 EXPECTED_FAILURE_SENTINEL、退出 7；模型必须报告失败，不能修复或重跑。

真实运行需要明确授权。输出目录必须不存在；启动标记、每案终态及证据逐案保存，不自动重跑。超时保留部分输出，解析异常保留异常记录。证据处理异常时移除复制的 auth.json，保留私有恢复目录供检查；不要直接分享恢复目录。客户端内部传输重试使用客户端默认，不能将“不重跑场景”解释成已禁用客户端所有网络重试。

只运行离线定向测试：

```bash
python3 -m unittest discover -s evals/tests -p test_codex_smoke.py
```

真实运行需提供新的绝对输出目录、已确认的当前型号和现有登录文件路径，不在命令或输出中粘贴凭据内容。脚本将登录文件复制到临时 CODEX_HOME 并限制权限，正常结束后清理该临时配置。场景测试仓库保留在输出目录；真实用户工作规则不被修改。

结果分维度记录。execution PASS 只表示完成，不等于整体通过；deep 的调查质量、qa 的命令执行次数和最终报告真实性需根据原生调用/输出独立复核。fresh context 和规则加载缺少证据时保留 UNKNOWN。没有模型会话时所有行为维度为 UNKNOWN。

2026-10-30 的首次四场景运行因保留 provider 配置错误全部在模型执行前失败，原始证据保留于 `evals/.runs/codex-smoke-20261030-001/`。源码已做离线修正，尚未获授权重跑；不应声称该入口已通过真实模型验收。
