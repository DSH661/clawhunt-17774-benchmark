# 时间戳记录（timestamps）

| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 |
|---|---|---:|---|
| M0_plan | 2027-01-01T17:22:54Z | 0.0 | W4 接手 #17774：读 handoff/STATE，确认故障集 F1–F6 |
| M1_initial | 2027-01-01T16:29:24Z | -3210.1 | initial 故障快照（Django 工程/scripts/tests）可运行并复现基线 |
| M1_docs | 2027-01-01T17:22:54Z | 3210.1 | TASK.md / BASELINE.md / DIAGNOSIS.md / repro.md |
| M2_dose_migration | 2027-01-01T16:02:39Z | -4815.4 | dose.py + 迁移 0002/0003 + seed.py 修复 |
| M3_views_commands | 2027-01-01T16:02:40Z | 0.6 | views/配置/repair_doses/repair_data 修复 |
| V_reference | 2027-01-01T17:23:36Z | 4856.6 | verifier full 参考解 56/56 PASS |
| V_starter | 2027-01-01T17:23:36Z | 0.0 | verifier full 初始态 24/56 FAIL |
| V_discrimination | 2027-01-01T17:26:53Z | 197.0 | 9 变体判别 ALL OK（ALT PASS, S1–S8 FAIL） |
| V_mutation | 2027-01-01T17:23:36Z | -197.0 | 12 逻辑变异体 12/12 killed |
| V_trial | 2027-01-01T17:27:45Z | 248.4 | 三档试做记录（empty/partial/full） |
| V_model_trial | 2027-01-01T17:40:13Z | 748.5 | 真实独立模型试做（session + 官方 verifier 复判） |
| V_milestones | 2027-01-01T17:27:16Z | -776.9 | 5 个里程碑检查点 |
| V_clean_repro | 2027-01-01T17:27:44Z | 28.2 | clean-repro 全新目录复跑 OK |

## 观察到的等待/耗时（秒，来自真实报告）
- runserver cold start wait (HTTP 200 poll)：**0.4 s**（verifier setup）
- seed full reference (COPY 1.37M rows + 3 FK indexes)：**13.7 s**（verifier report seed_seconds）
- seed full initial (COPY 1.37M rows, no extra indexes)：**13.8 s**（starter-report seed_seconds）
- concurrent admit/discharge storm 8 workers x 6 pairs：**1.5 s**（C01 group elapsed (reference full)）
- corruption + repair_doses + repair_data checks (C03–C08)：**13.5 s**（verifier report elapsed minus seed/setup estimate）
- discrimination suite sequential 9 variants：**193.2 s**（sum of variant secs in discrimination-report.json）
- mutation suite 12 mutants (small-scale verifier)：**255.7 s**（sum of mutant secs in mutation-report.json）
- independent model trial session (opencode-go/deepseek-v4.1-flash#max, isolated sandbox)：**346.7 s**（trial/model-trial/session-meta.json (17:29:10Z -> 17:34:56Z)）

总墙钟（首个阶段到打包完成）：290.1 秒（0.08 小时）。
