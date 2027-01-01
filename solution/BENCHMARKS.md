# 实测数据（BENCHMARKS，#17774）

全部数字来自原生 PostgreSQL 16.10 + Django 5.2.20 + psycopg 3.3.11 的真实运行日志与报告（`logs/`、`verifier/*.json`）。

## 1. 判分结果

| 目标 | 结果 | 分组 G/E/F/R/S/C | 耗时 | 全量 seed | 报告 |
|---|---|---|---|---:|---:|---|
| `solution/reference` | **56/56 PASS** | G 12/12 · E 10/10 · F 12/12 · R 8/8 · S 6/6 · C 8/8 | 45.2 s | 13.7 s | `verifier/report.json` |
| `task/initial`（空提交） | **24/56 FAIL**（失败 32） | G 9/12 · E 3/10 · F 1/12 · R 6/8 · S 5/6 · C 0/8 | 94.7 s | 13.8 s | `verifier/starter-report.json` |
| ALT（第二套正确实现） | **56/56 PASS** | 全组 | 22.3 s | — | `verifier/discrimination-report.json` |
| S1–S8（偷懒变体） | 全部 FAIL 且命中 must_fail | 见明细 | — | — | `verifier/discrimination-report.json` |
| M01–M12（逻辑变异体） | **12/12 killed，alive=0** | — | — | — | `verifier/mutation-report.json` |

- initial 设计失败集（32 项）：G02, G10, G12, E01, E02, E03, E04, E05, E09, E10, F01, F02, F03, F04, F05, F06, F08, F09, F10, F11, F12, R01, R05, S02, C01, C02, C03, C04, C05, C06, C07, C08。
- 参考解全量 seed 13.7 s，verifier 端到端 45.2 s；初始态 full seed 13.8 s、端到端 94.7 s。
- 14 条遗留契约测试：reference 14/14 OK；initial 失败 6 条。参考解 `repair_doses --check` / `repair_data --check` 在新库均 `ok=true` 全 0；模拟 500 行剂量损坏 + 25 患者/10 床位/5 就诊/3 序列损坏后，检测、修复、二次幂等与修复后写入均通过（C03–C08）。
- 并发风暴：8 线程 × 6 对入院/出院（96 请求）0 错误、结束后四项不变式全 0（C01/C02）。

## 2. 判别变体（9 个）

| ID | 类型 | 预期 | 通过/总数 | 失败数 | 失败 ID |
|---|---|---|---|---|---|
| ALT | alternative_correct | PASS | 56/56 | 0 |  |
| S1 | shortcut | FAIL | 47/56 | 9 | C03, C04, C05, C06, C07, C08, F10, F11, F12 |
| S2 | shortcut | FAIL | 50/56 | 6 | C08, F10, G02, G10, G12, S02 |
| S3 | shortcut | FAIL | 55/56 | 1 | E09 |
| S4 | shortcut | FAIL | 55/56 | 1 | C05 |
| S5 | shortcut | FAIL | 53/56 | 3 | C06, C07, C08 |
| S6 | shortcut | FAIL | 53/56 | 3 | C06, C07, C08 |
| S7 | shortcut | FAIL | 51/56 | 5 | C08, F10, G02, G10, G12 |
| S8 | shortcut | FAIL | 48/56 | 8 | C01, C02, C08, F04, F08, F11, R05, S02 |

## 3. 逻辑变异体（12 个，全部 killed）

| ID | 文件 | 变异 | 预期失败检查 | 实际失败 ID（前几个） |
|---|---|---|---|---|
| M01 | records/dose.py | TAB* 也除以 1000（原缺陷复现） | G02 | C08, F10, G02, G10, G12, S02 |
| M02 | records/dose.py | 非 TAB 药品不除以 1000 | G03 | F03, F10, G03, G10, S02 |
| M03 | records/dose.py | 单位写错为 mcg | G04 | C08, F10, G02, G03, G04, G10, S02 |
| M04 | scripts/seed.py | 患者 1 计数注水 +1（D1 不一致） | F04 | C01, C02, F04, F08, F11 |
| M05 | scripts/seed.py | 跳过 4 张表 identity 序列推进（F1） | F01 | C01, F01, F02, F03, F11, G10, G12 |
| M06 | scripts/seed.py | 床位 1 状态写错（D2） | F05 | F05, F08, F11 |
| M07 | scripts/seed.py | 不修复 discharged 的 closed_at=NULL（D3） | F06 | C01, C02, F06, F08, F11 |
| M08 | records/views.py | 出院不释放床位（F6） | S02 | C01, C02, C06, C07, S02 |
| M09 | records/views.py | 入院不同步患者计数/active（F6） | S02 | C01, C02, C08, F04, F08, F11, S02 |
| M10 | records/views.py | 入院不自动出院原占用/旧 active（F3/F6） | S02 | S02 |
| M11 | emr_site/settings.py | DEBUG 硬编码 True（F4） | F09 | F09, R01 |
| M12 | records/management/commands/repair_doses.py | repair_doses 对 TAB* 仍除以 1000 | F10 | C04, C08, F10 |

## 4. 试做与耗时
- 三档脚本化试做：empty（initial）24/56 FAIL；partial（S1 只修代码无修复命令）47/56 FAIL；full（reference）56/56 PASS（`trial/trial.json`）。
- 真实独立模型试做（`trial/model-trial/`，模型 `opencode-go/deepseek-v4.1-flash`，会话 `ses_d2db39f20ffeJrT12dnpiIMnl5`）：官方 verifier 复判 **56/56**（失败 0），耗时 36.0 s；试做过程 41 条消息、96 个 part、60 次工具调用；token 原始值见 `session-meta.json`。
- 里程碑检查点 5/5 通过（`logs/milestones.log`）；clean-repro 全新目录复跑 OK（`logs/clean-repro.log`）。
