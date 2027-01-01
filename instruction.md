# Harbor 任务指令（#17774 医疗 EMR·故障诊断与恢复）

你的工作区（默认 `/workspace`）是安泰医疗 EMR 平台的 **initial 生产故障快照**（Django 5.2 + psycopg 3 + PostgreSQL 16）。「2026-03 升级窗口」后多类故障同时爆发。

目标：在**不破坏既有 HTTP API 契约与 14 条遗留契约测试**的前提下，完成故障诊断与恢复，使独立 verifier 的 56 项检查全部通过（目标 56/56）：

1. 阅读 `task/TASK.md`、`task/docs/BASELINE.md`、`task/docs/DIAGNOSIS.md`、`task/docs/repro.md`，理解 8 个 API、数据规模（25,000 患者 / 124,498 就诊 / 1,244,984 用药医嘱 / 80 床位）、一致性不变式与恢复命令契约。
2. 复现基线：`manage.py migrate` → `scripts/seed.py`（默认全量）→ `manage.py test tests.legacy` → `scripts/bench.py`。
3. 完成修复：剂量换算与历史迁移 0002（TAB* 源值已是 mg，其余 mcg÷1000，统一 unit='mg'）；修复 `seed.py` 的序列推进与数据注入；为三个外键列补索引；修复入院/出院死锁与患者/床位冗余列维护；关闭 DEBUG 并移除 `statement_timeout=350`；提供幂等管理命令 `repair_doses` 与 `repair_data`（支持 `--check`）修复已落库脏数据。
4. 自检命令（在包根或工作区）：
   - `python verifier/run_verifier.py --target solution/reference --out verifier/report.json`（56/56 PASS）
   - `python verifier/run_verifier.py --target task/initial --out verifier/starter-report.json`（FAIL，预期 24/56）
   - `python verifier/check_discrimination.py`（ALT PASS；S1–S8 FAIL 命中 must_fail）
   - `python tools/mutate_tests.py`（12 变异体 killed）
   - `python tools/check_package.py --no-write`（4/4 parts present + manifest ok）

约束：离线环境、无外部服务/凭证；PostgreSQL 16 原生实例通过 `EMR_DB_HOST/PORT/USER/PASSWORD/NAME` 配置；Verdict 以 `tests/test.sh`（调用 `verifier/run_verifier.py --target ${TARGET:-/workspace}`）为准。
