# 基线实测（initial 生产故障快照，原生 PostgreSQL 16.10）

环境：Windows 11 x64、Python 3.12.10、Django 5.2.20、psycopg 3.3.11、PostgreSQL 16.10（原生实例，trust，127.0.0.1）。
数据：固定种子 20270301，25,000 患者 / 124,498 就诊 / 1,244,984 用药医嘱 / 80 床位（`scripts/seed.py`）。
迁移：`0001_initial` + `0002_dose_conversion`（initial 的 0002 对所有药品一律 ÷1000）。

## 1. 基线症状（真实运行 initial 得到）

| 症状 | 实测结果 | 根因 |
|---|---|---|
| TAB* 口服药展示剂量 | **498,002** 条 TAB* 医嘱全部被 ÷1000（占 1,244,984 条医嘱 40.0%）；例如 TAB 源值 500 展示为 0.5 | F2 `records/dose.py` + 迁移 0002 + seed 一律 ÷1000 |
| 新患者/就诊/医嘱写入 | `POST /api/patients` 500（duplicate key）；`POST /api/encounters` 500；`POST .../medications` 500 | F1 seed COPY 显式 id 后未 setval，4 张表序列 nextval=1 |
| 并发入院/出院 | 8 并发风暴出现 500/40P01（死锁）且状态错乱 | F3 入院 B→E、出院 E→B 的 AB-BA 锁序 |
| `/api/ops/audit` | 500（`canceling statement due to statement timeout`） | F4 `statement_timeout=350` 残留，1.24M 医嘱聚合 >350ms |
| `/api/ops/boom` | 500 返回 Django HTML DEBUG 堆栈页 | F4 `DEBUG=True` 硬编码 |
| 患者/床位/出院时间不变式 | 患者计数违反 **84**、床位状态违反 **40**、出院 closed_at 违反 **8**、多 active **0** | F6 seed 注入 D1/D2 + gen_data 夹具 D3 + 视图不维护冗余列 |
| 外键查询计划 | `records_encounter(patient_id/bed_id)`、`records_medicationorder(encounter_id)` 无索引 → Seq Scan | F5 建模 db_index=False 且无后续迁移 |
| 遗留契约测试 | `manage.py test tests.legacy` → Ran 14 tests, FAILED (failures=6) | F2/F4/F6 直接症状 |
| 独立 verifier | **24/56 PASS（FAIL）**，失败 **32** 项：G02, G10, G12, E01, E02, E03, E04, E05, E09, E10, F01, F02, F03, F04, F05, F06, F08, F09, F10, F11, F12, R01, R05, S02, C01, C02, C03, C04, C05, C06, C07, C08 | 设计失败集（见 `verifier/starter-report.json`） |

- 基线 verifier 分组：G 9/12 · E 3/10 · F 1/12 · R 6/8 · S 5/6 · C 0/8；耗时 94.7 s（其中全量 seed 13.8 s）。
- 基线失败集中在：剂量不变式与 API 剂量（G）、FK 索引/执行计划/迁移路径（E）、序列与一致性不变式/审计/DEBUG/修复命令（F）、遗留测试（S02）、并发风暴与损坏恢复（C01–C08）。

## 2. 数据损坏明细（initial seed，真实确定性夹具）

- **D1**：84 名患者 `encounter_count` 与真实就诊数不符（`id%881==0` +1、`id%883==0` -1（下限 0）、`id%887==0` +2）。
- **D2**：40 张床位状态不一致（`b%4==0` occupied 但 `current_encounter_id` 指向已出院就诊；`b%4==2` free 但存在 active 就诊引用该床）。
- **D3**：8 条已出院就诊 `closed_at IS NULL`（`nid%10909==0` 且非最后一条 active 就诊）。
- 初始 `records_medicationorder` 共 1,244,984 行，其中 TAB* 498,002 行（全部换算错误）、非 TAB 746,982 行（初始 ÷1000 正确）。

## 3. 参考解结果（同环境同口径）

- `verifier/run_verifier.py --target solution/reference`：**56/56 PASS**；分组 G 12/12 · E 10/10 · F 12/12 · R 8/8 · S 6/6 · C 8/8；耗时 45.2 s（全量 seed 13.7 s）。
- `verifier/run_verifier.py --target task/initial`：**24/56 FAIL**（设计 32 项失败）；耗时 94.7 s（全量 seed 13.8 s）。
- 14 条遗留契约测试：initial 失败 6 条；reference 14/14 OK。
