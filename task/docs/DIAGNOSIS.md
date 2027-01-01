# 故障诊断记录（DIAGNOSIS，#17774）

本文件记录 initial 故障快照（`task/initial/`）中的 6 类故障、证据与修复方向；判分口径见 `task/TASK.md` 第 4/6 节。初始态独立 verifier 实测 **24/56（FAIL，32 项失败）**，参考解 **56/56 PASS**。

## F1 序列错位（高）
- **证据**：`scripts/seed.py` 用 `COPY ... (id, ...)` 显式导入 25,000 患者/80 床位/124,498 就诊/1,244,984 医嘱后未推进 identity 序列；`POST /api/patients` 首次写入 `nextval=1` 命中 23505 duplicate key → 500；就诊/医嘱创建同样 500。
- **修复**：seed 导入后对 4 张表 `setval(pg_get_serial_sequence(...), GREATEST(MAX(id),1), true)`；已有库用 `repair_data` 对齐序列。

## F2 剂量换算错误 + 迁移事故（高，临床高风险）
- **证据**：`records/dose.py` 对所有药品 `Decimal(dose_mcg)/1000`；`0002_dose_conversion.py` 与 `scripts/seed.py` 同错。TAB* 口服药源值已是 mg（历史约定），被再除 1000 → 全量 **498,002** 条 TAB* 医嘱展示剂量缩小 1000 倍（如 500mg → 0.5）。
- **修复**：`TAB*` 直接取 `dose_mcg`（mg），其余 `÷1000`，统一 `unit='mg'`；修正 0002；新增 0003 条件重算历史行；`repair_doses --check/修复` 幂等修历史库。

## F3 入院/出院 AB-BA 死锁（高）
- **证据**：`views.py` 入院 `select_for_update` 先锁 `Bed` 再锁占用 `Encounter`（B→E）；出院先锁 `Encounter` 再锁 `Bed`（E→B）；并发风暴出现 40P01/5xx。
- **修复**：入院/出院写路径统一在 `transaction.atomic()` 内取 `pg_advisory_xact_lock(17774)` 串行化，行锁/更新顺序一致；`_sync_patients`/`_sync_beds` 原子同步冗余列。

## F4 配置故障（中高）
- **证据**：`emr_site/settings.py` 硬编码 `DEBUG=True`；`DATABASES['default']['OPTIONS']={'options':'-c statement_timeout=350'}`；`GET /api/ops/audit` 聚合 1,244,984 医嘱被 PG 取消（500）；`GET /api/ops/boom` 返回 HTML DEBUG 页泄露堆栈。
- **修复**：`DEBUG` 由 `EMR_DEBUG` 环境变量控制且默认关闭；删除 `statement_timeout` OPTIONS；`/api/ops/audit` 返回 200 `ok=true`。

## F5 三个外键列缺索引（中）
- **证据**：`Encounter.patient_id` / `Encounter.bed_id` / `MedicationOrder.encounter_id` 在 0001 建模为 `db_index=False`，患者就诊与医嘱列表 `EXPLAIN` 为 Seq Scan。
- **修复**：模型 Meta 声明 + 迁移 0003 建立 `ix_encounter_patient`、`ix_encounter_bed`、`ix_medorder_encounter`；模型/迁移一致（`makemigrations --check` 通过）。

## F6 反规范化冗余列与历史数据不一致（高）
- **证据**：initial seed 注入 D1（84 患者计数错）、D2（40 床位状态错）、D3（8 条 discharged 但 closed_at NULL）；`views.py` 入院/出院不维护 `Patient.encounter_count/active_encounter_id` 与 `Bed.current_encounter_id`，也不自动出院旧 active/占床者。
- **修复**：seed 物化 `gen_data.gen_encounters` 生成器后按真实计数/active 写患者与床位、导入时补 `closed_at=admit_at+1天`；视图实现自动出院与冗余列同步；`repair_data --check/修复` 幂等修复现有脏库（含多 active 与序列）。

## 恢复命令契约（摘要）
- `repair_doses [--check]`：`--check` 输出 `{ok,total,mismatched}`，有问题退出码 1；修复输出 `{ok,fixed,remaining,total}`，二次运行 `fixed=0`。
- `repair_data [--check]`：`--check` 输出 `{ok,patients,beds,encounters,sequences}`；修复输出 `{ok,patients_fixed,beds_fixed,encounters_fixed,sequences_fixed}`，二次运行四项均为 0。
