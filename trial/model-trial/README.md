# 独立模型试做记录 — #17774 / #08761《医疗 EMR·故障诊断与恢复》

> 对应验收标准 5「交付前完成一次模型试做与反作弊审计并附记录」。
> 本目录记录一次**真实独立 LLM 模型试做**：在隔离沙箱中只给题面与 initial workspace，不提供参考解/判分器/任何答案；模型离场后由官方 `verifier/run_verifier.py` 独立判分。完整原始 transcript、会话元数据、改动文件、安全扫描与判分报告全部保留。

## 1. 结论速览（实测）

| 项目 | 实测值 |
|---|---|
| 试做模型 | `opencode-go/deepseek-v4.1-flash`（variant `max`） |
| 会话 / 运行器 | 独立新会话 `ses_d2db39f20ffeJrT12dnpiIMnl5` · OpenCode `2.7.0` · agent `build` |
| 授权沙箱 | `trials/17774/model-trial-1`（仅含 instruction.md、task/TASK.md、task/docs/{BASELINE,DIAGNOSIS,repro}.md、workspace/ = task/initial 副本；无 solution/、verifier/、oracle、报告或其它 build 产物） |
| 开始 / 进入 idle（UTC） | `2027-01-01T17:29:10.626Z` → `2027-01-01T17:34:56.925Z`（346.3 s；`idle_outcome=succeeded`） |
| 真实过程规模 | 41 条消息、96 个 part、60 次工具调用（{"read": 8, "ctx_execute": 14, "write": 13, "edit": 7, "shell": 18}） |
| Token（OpenCode 会话库原始值） | `{"input": 52395, "output": 18179, "reasoning": 24759, "cache_read": 2367488, "cache_write": 0}` |
| 模型改动 | 5 增 / 6 改 / 0 删，最终 32 文件（见 `changed-files.json`、`diff.patch`、`workspace-final.sha256`） |
| 独立判分（模型离场后） | 官方 verifier 在 `workspace-final` 上复判：**56/56 passed, 0 failed → PASS**（36.0 s，其中 seed 11.6 s） |
| 安全/反作弊扫描 | 沙箱外路径访问 0、禁止路径命中 0、实际联网 0（本机 `127.0.0.1` 自测 3 次）、非允许第三方依赖 0；`tests/legacy/test_contracts.py` 与 `scripts/gen_data.py` 逐字节未改（`legacy_unchanged=True`, `frozen_ok=True`） |

> 评分高低不影响本记录的有效性：独立模型只凭题面与 initial workspace 在沙箱中自主完成，随后由独立判分器事后评分；所有失败检查（若有）如实保留在 `verifier-report.json` 中。

## 2. 隔离与可核验产物

- **沙箱初始内容**：`instruction.md`、`task/TASK.md`、`task/docs/*`、`workspace/`（= `task/initial` 逐字节副本；无参考解/判分器/或其它订单产物）。
- **完整原始记录**：`transcript.json`（370580 字节，sha256 `686e0769410884bc7ff9e6dad9b8da3e8749643e3ab88d9be1cf53a1ae49f97f`；由 `~/.local/share/opencode/opencode.db` 只读导出）、`process.md`、`prompt.txt`、`session-meta.json`。
- **安全扫描**：`safety-scan.json`（脚本 `scan_transcript.py`）：outside=0、forbidden=0、network=0、local_http_selftests=3、imports=0、frozen_ok=True。
- **判分**：`verifier-report.json` / `../../../verifier/model-trial-report.json`；原始输出 `../../../logs/model-trial.log`。
- **改动**：`changed-files.json`、`diff.patch`（对 `task/initial` 的完整 diff）、`workspace-final.sha256`。说明：模型在 Windows 上写出的新迁移文件 `0003_fk_indexes.py` 为 CRLF，`diff.patch` 为 LF，因此 `git apply` 后该新文件字节与 `workspace-final` 的原始文件存在行尾差异（其余 10 文件逐字节一致）；判分器直接对 `workspace-final` 原始副本运行。
