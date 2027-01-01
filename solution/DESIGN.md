# 参考解设计（#17774 医疗 EMR·故障诊断与恢复）

## 1. 故障根因总览

「2026-03 升级窗口」在安泰医疗 EMR 生产库上同时引入了 6 类相互关联的故障，参考解逐项定位并修复：

| 故障 | 根因 | 可观测症状 | 修复 |
|---|---|---|---|
| **F1 序列错位** | `scripts/seed.py` 用显式 `id` COPY 导入 4 张表后未推进 identity 序列 | `POST /api/patients` / `/api/encounters` / 医嘱写入全部命中主键冲突 500 | `seed.py` 导入后对 4 张表 `setval(..., max(id), true)`；`repair_data` 对已有库补齐序列 |
| **F2 剂量换算错误 + 迁移事故** | 遗留 `dose_mcg` 对 `TAB*` 口服药存的值已是 mg，其余为 mcg；`records/dose.py`、迁移 `0002_dose_conversion.py`、`scripts/seed.py` 一律除以 1000 | 498,002 条 TAB* 医嘱展示剂量被缩小 1000 倍（临床高风险） | `convert_dose` 改为 `TAB* -> dose_mcg`、其余 `÷1000`，统一 `unit='mg'`；修正 0002；新增 0003 对历史行做条件重算；`repair_doses` 幂等修复历史库 |
| **F3 并发死锁** | 入院先锁床位 B 再锁旧占床就诊 E，出院先锁 E 再锁 B（AB-BA） | 并发入院/出院出现 40P01 死锁与 5xx | 入院/出院写路径统一 `transaction.atomic()` + `pg_advisory_xact_lock(17774)` 串行化，行更新顺序一致 |
| **F4 配置故障** | `settings.py` 硬编码 `DEBUG=True`；`DATABASES OPTIONS` 残留 `statement_timeout=350` | `/api/ops/audit` 大聚合被 PG 取消 500；`/api/ops/boom` 返回 Django HTML 堆栈页 | `DEBUG` 改为 `EMR_DEBUG` 环境变量控制（默认关闭）；删除 `statement_timeout` OPTIONS |
| **F5 外键缺索引** | `Encounter.patient_id` / `Encounter.bed_id` / `MedicationOrder.encounter_id` 建模时 `db_index=False` | 患者就诊/医嘱列表与床位核对全表 Seq Scan | 模型 Meta 声明索引 + 迁移 `0003_core_indexes.py` 建 3 个索引 |
| **F6 数据不一致** | `seed.py` 注入 D1 患者计数偏移、D2 床位状态损坏；`gen_data` 夹具 D3 `discharged` 但 `closed_at=NULL`；视图入院/出院不维护冗余列 | 患者计数/active、床位状态/current_encounter_id、closed_at 大量违反不变式；新流程继续制造不一致 | `seed.py` 物化就诊生成器、按真实数据写计数/床位、导入时按 `admit_at+1天` 修 D3；视图在入院/出院时自动出院旧 active、同步患者与床位冗余列；`repair_data` 幂等修复已有脏数据与多 active |

## 2. 参考解文件改动

- `records/dose.py`：`TAB*` 返回 `Decimal(dose_mcg)`（mg），其余 `/ Decimal(1000)`，`unit='mg'`。
- `records/migrations/0002_dose_conversion.py`：改为 SQL 条件换算（`LEFT(drug_code,3)='TAB'`），修复历史迁移路径。
- `records/migrations/0003_core_indexes.py`：`RunPython` 条件重算已有错误剂量（幂等，空库零变更）+ `AddIndex` 三个外键索引。
- `records/models.py`：`Encounter` Meta 声明 `ix_encounter_patient`、`ix_encounter_bed`；`MedicationOrder` 声明 `ix_medorder_encounter`。
- `scripts/seed.py`：`enc_rows = list(enc_iter())` 先物化生成器，使计数/active 映射完整；不再注入 D1/D2；D3 导入时补 `closed_at = admit_at + 1 day`；4 张表 `setval` 推进序列；继续调用修正后的 `convert_dose`。
- `records/views.py`：新增 `_write_lock()`、`_sync_patients()`、`_sync_beds()`；入院在事务内串行化、自动出院目标床位占用者及该患者旧 active、同步冗余列；出院释放床位（`status='free'` 且 `current_encounter_id=NULL`）并同步患者 active；其余 HTTP 字段/排序/错误信封保持原契约。
- `emr_site/settings.py`：`DEBUG = os.environ.get("EMR_DEBUG", "").strip().lower() in (...)`；删除 `OPTIONS statement_timeout`。
- `records/management/commands/repair_doses.py`：SQL 条件重算；`--check` 输出 `{ok,total,mismatched}` 并在有问题时退出码 1；修复输出 `{ok,fixed,remaining,total}`；二次运行 `fixed=0`。
- `records/management/commands/repair_data.py`：事务内按顺序修复多 active、closed_at、患者计数/active、床位状态/current_encounter_id、4 表序列；`--check` 输出 `{ok,patients,beds,encounters,sequences}`；修复输出 `{ok,patients_fixed,beds_fixed,encounters_fixed,sequences_fixed}`；幂等。

## 3. 迁移与历史库恢复

新库：`manage.py migrate`（0001 -> 0002 修正换算 -> 0003 修复+索引）→ `scripts/seed.py` 直接得到干净数据（dose 不变式 0 违反、序列已推进、D1/D2/D3 为 0）。历史库：先 `migrate` 应用 0003（含已落库剂量纠正与索引），再运行 `repair_doses` 与 `repair_data`（均支持 `--check` 预检），重复运行零变更。

## 4. 判分器与变体

`verifier/run_verifier.py` 为独立黑盒（不 import 目标实现），复制工作区到临时目录、创建一次性 PostgreSQL 库并运行目标自己的 migrate/seed/runserver，通过 HTTP、独立 psycopg 连接、系统目录与 EXPLAIN 判定 56 项（G 12 / E 10 / F 12 / R 8 / S 6 / C 8）。`oracle.py` 用独立 SQL 复算 API 期望值并动态选择夹具；`goldens.json` 冻结数据计数与不可改文件 SHA-256。变体判别 ALT 为第二套正确实现（表锁 + ORM 同步 + 乘法换算），S1–S8 覆盖典型偷懒：只修代码无修复命令、只修数据不修换算、迁移 0002 仍错、修复非幂等、漏序列、repair_data 空实现、只特判 TAB-ASPIRIN、视图不维护冗余列。12 个逻辑变异体覆盖 dose/migration/seed/views/settings/repair 核心逻辑，全部 killed。
