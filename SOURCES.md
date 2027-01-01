# 来源与授权（SOURCES）

本 #17774 题包（医疗 EMR·故障诊断与恢复）为 **100% 原创 + 固定种子合成** 作品，无真实医疗数据、无真实患者/个人隐私、无有效凭证、无第三方受版权限制内容：

| 组成部分 | 来源 | 授权 |
|---|---|---|
| `task/TASK.md`、`task/docs/*`、`solution/DESIGN.md`、`README.md`、`rubric.*`、`milestones/`、`trial/`、`audit/`、`records/` | 本会话（W4）原创撰写 | MIT + 中英双语 AI 训练/评测/改写授权（见 `LICENSE`） |
| `task/initial/`（Django 5.2 EMR 故障快照、`records/dose.py`、`records/views.py`、`tests/legacy/test_contracts.py` 14 条契约测试） | 原创代码（模拟 2026-03 升级窗口后的生产故障） | 同上 |
| `solution/reference/`（剂量换算修复、迁移 0002/0003、`seed.py` 修复、`repair_doses`/`repair_data` 管理命令、并发与冗余列维护） | 原创代码 | 同上 |
| `verifier/`（`run_verifier.py` 56 项检查、`oracle.py` 独立 SQL oracle、`goldens.json`、`check_discrimination.py`、8 个偷懒变体 + ALT） | 原创代码 | 同上 |
| `tools/`（`check_package.py`、`make_manifest.py`、`mutate_tests.py`、`run_anti_cheat.py`、`run_trial.py`、`gen_records.py`）、`scripts/`（`gen_data.py`、`seed.py`、`bench.py`） | 原创代码 | 同上 |
| `fixtures` / 种子数据（25,000 患者、124,498 就诊、1,244,984 医嘱、80 床位） | `scripts/gen_data.py` 以固定种子 `20270301` 确定性生成；姓名/科室/药品/剂量均为虚构合成 | 同上（纯合成，可自由用于训练与评测） |
| 文档中的基线/判分数字 | 本机真实实测日志（`logs/`、`verifier/*.json`） | 同上 |

- 无真实生产数据、无真实 PII（患者姓名/病历/剂量全部虚构；无身份证号/手机号/银行卡等个人字段）、无 API key / 密码 / token。
- 第三方依赖（不随包分发源码）：Django 5.2.20（BSD-3-Clause）、psycopg 3.3.11（LGPL-3.0）、PostgreSQL 16.10（PostgreSQL License）；详见 `THIRD-PARTY.md`。
- 匿名取回后即可离线复现；不需要任何外部账号、服务或商业素材。
