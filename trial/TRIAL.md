# TRIAL — 三档试做记录（#17774 EMR 故障诊断与恢复）

试做方式：脚本化三档 solve 尝试（empty = 原始 initial；partial = S1 只修代码/seed、不提供修复命令；full = 参考解），每档均由独立 verifier 在真实 PostgreSQL 16.10 上判分。真实独立 LLM 模型试做另见 `trial/model-trial/`。

| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID | 耗时 |
|---|---|---|---:|---|---:|
| empty | empty submission = untouched task/initial baseline (F1-F6 faults prese | FAIL | 24/56 | C01, C02, C03, C04, C05, C06, C07, C08, E01, E02, E03, E04, E05, E09, E10, F01, F02, F03, F04, F05, F06, F08, F09, F10, F11, F12, G02, G10, G12, R01, R05, S02 | 94.7 s |
| partial | partial solution = S1 code/seed fixed only, no repair_doses/repair_dat | FAIL | 47/56 | C03, C04, C05, C06, C07, C08, F10, F11, F12 | 18.7 s |
| full | reference solution (conversion + migration + sequence/seed + indexes + | PASS | 56/56 |  | 45.2 s |

- empty 失败集覆盖 F1/F2/F4/F5/F6 全部故障症状；partial（只修代码/seed）仍失败在修复命令与历史脏数据恢复（F10–F12、C03–C08）；full 全过 56/56。
- 时间戳/等待/token：见 `records/timeline.json`、`records/tokens.json`；试做耗时即 verifier 实测耗时（empty 94.7 s / partial 18.7 s / full 45.2 s）。
