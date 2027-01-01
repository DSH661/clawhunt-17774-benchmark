# 任务说明：#17774《医疗 EMR·故障诊断与恢复》（Harbor 超长程 · 医疗 EMR · 困难）

> 来源订单：ClawHunt #17774（`[客户代发] B4 故障诊断与恢复·医疗 EMR·困难·#08761`，平台托管 $102）。
> 本任务环境为 **Harbor** 格式：任务说明 + 可稳定复现环境 + 参考解 + 判分测试；另附里程碑拆解、依赖图、每阶段检查点、时间戳/等待/token 记录、模型试做与反作弊审计（见 `milestones/`、`records/`、`trial/`、`audit/`）。

## 1. 业务背景（虚构合成案例）

「安泰医疗」的电子病历（EMR）住院平台在 **2026-03 升级窗口** 后出现多类并发故障：新患者注册与入院/医嘱写入返回 500；TAB* 口服药展示剂量被缩小 1000 倍（临床高风险）；并发入院/出院出现死锁与 5xx；审计接口超时 500、错误页面泄露堆栈；患者/床位/医嘱热路径全表扫描；患者计数、床位状态与出院时间大量不一致。

数据规模固定为 **25,000 患者 / 124,498 就诊 / 1,244,984 用药医嘱 / 80 床位**（`scripts/gen_data.py`，固定种子 20270301，全部虚构合成）。你接手这个生产故障快照（`task/initial/`），需要**诊断并完成恢复**：修复代码、迁移、导入路径与配置，提供幂等的数据修复命令，并保证既有 API 契约与 14 条遗留契约测试不变。独立 verifier 共 **56 项**检查，参考解必须 **56/56 PASS**，未修复的 initial 必须 FAIL（设计失败集 32 项，24/56）。

## 2. 既有系统与 API 契约（不可破坏）

前端/调用方依赖以下 JSON HTTP 接口（`task/initial/records/views.py` 为基线实现，响应字段与排序语义必须保持完全一致）：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 返回 `{"status":"ok"}` |
| GET | `/api/patients` | 患者分页列表。参数 `page`(默认 1，≥1)、`page_size`(默认 20，1..100)。响应 `{"items":[PatientItem...],"page","page_size","total"}`，按 `id ASC` |
| POST | `/api/patients` | 注册患者。JSON：`mrn`(非空 str)、`name`(非空 str)、`gender`(`M`/`F`)、`birth_date`(`YYYY-MM-DD`)。成功 **201** `{"patient": PatientItem}`；非法 400 `invalid_parameter` |
| GET | `/api/patients/<id>` | `{"patient": PatientItem}`；不存在 404 `not_found` |
| GET | `/api/patients/<id>/encounters` | `{"items":[EncounterItem...],"total":int}`；按 `(admit_at DESC, id DESC)` 取前 200 条；患者不存在 404 |
| POST | `/api/encounters` | 新建就诊。JSON：`patient_id`(int≥1)、`bed_id`(可选 int≥1)、`department`(1..32)、`doctor_id`(int≥1)。成功 **201** `{"encounter": EncounterItem}`；患者/床位不存在 404；非法 400 |
| GET | `/api/encounters/<id>` | `{"encounter": EncounterItem, "medications":[MedicationItem...], "med_count":int}`；medications 按 `(ordered_at DESC, id DESC)` |
| POST | `/api/encounters/<id>/discharge` | 出院。body 可选 `{"note": ≤500}`。成功 200 `{"encounter": EncounterItem}`；已出院返回 200 且带 `"already_discharged": true`（不改数据）；不存在 404 |
| GET | `/api/encounters/<id>/medications` | `{"items":[MedicationItem...],"total":int}`；按 `(ordered_at DESC, id DESC)`；就诊不存在 404 |
| POST | `/api/encounters/<id>/medications` | 开立医嘱。JSON：`drug_code`(1..24)、`dose_mcg`(int≥1)。成功 **201** `{"medication": MedicationItem}`；非 active 就诊 400 `encounter_closed`；非法 400 |
| GET | `/api/medications?encounter_id=&page=&page_size=` | 某就诊医嘱分页。`encounter_id` 必填 int≥1；`page`≥1；`page_size` 1..100。响应 `{"items":[MedicationItem...],"page","page_size","total"}`，按 `(ordered_at DESC, id DESC)` |
| POST | `/api/medications/<id>/administer` | 给药。pending -> administered 并写 `administered_at`；已 administered 幂等返回 200；cancelled 400；不存在 404 |
| GET | `/api/ops/audit` | 全院一致性审计 + 用药统计：`{"ok":bool,"checks":{patient_counters,bed_states,encounter_close,multi_active},"medication_stats":[...],"computed_ms":int}` |
| GET | `/api/ops/boom` | 故意抛出服务端异常（500），用于错误路径检查（不得泄露 DEBUG 页面/堆栈） |
| 任意 | 未匹配路径 | 404 JSON `{"error":{"code":"not_found","message":"route not found"}}` |

字段定义：
- **PatientItem**：`id, mrn, name, gender, birth_date("YYYY-MM-DD"), encounter_count, active_encounter_id(int|null)`。
- **EncounterItem**：`id, patient_id, bed_id(int|null), admit_at("YYYY-MM-DD HH:MM:SS"), status("active"|"discharged"), closed_at("YYYY-MM-DD HH:MM:SS"|null), department, doctor_id, discharge_note`。
- **MedicationItem**：`id, encounter_id, drug_code, dose_mcg(int), dose(number), unit, ordered_at("YYYY-MM-DD HH:MM:SS"), administered_at("YYYY-MM-DD HH:MM:SS"|null), status("pending"|"administered"|"cancelled")`。
- **错误信封**：`{"error": {"code": "<code>", "message": "<message>"}}`，HTTP 状态与 code：`invalid_parameter`→400、`encounter_closed`→400、`not_found`→404、`method_not_allowed`→405；Content-Type 为 `application/json`。

**14 条遗留契约测试**（`tests/legacy/test_contracts.py`）必须全部通过（初始态因故障有 6 条失败；修复后 14/14）。该文件与 `scripts/gen_data.py` 必须保持逐字节不变（verifier 用 SHA-256 校验）。

## 3. 环境与数据（可稳定复现）

- 技术栈：Python 3.12、Django 5.2.20、psycopg 3.3.11、PostgreSQL 16.10（原生实例，非 Docker）。
- 配置通过环境变量：`EMR_DB_HOST`(默认 127.0.0.1)、`EMR_DB_PORT`(默认 5432)、`EMR_DB_USER`(postgres)、`EMR_DB_PASSWORD`、`EMR_DB_NAME`、`EMR_SECRET_KEY`、`EMR_DEBUG`（默认关闭）。
- 固定种子合成数据（`scripts/gen_data.py`，seed=20270301，全部虚构姓名/药品/数值，无真实患者/隐私/凭证）：**25,000 患者、124,498 就诊、1,244,984 用药医嘱、80 床位**；`scripts/seed.py` 通过 PostgreSQL COPY 导入并 `ANALYZE`；`scripts/gen_data.py --check` 校验确定性摘要（`gen_data --check OK`）。
- `Dockerfile` / `docker-compose.yml` / `Makefile` 仅作参考；造题机无 Docker/make/Harbor 运行器，相关脚本仅静态检查，全部实测来自原生 PostgreSQL 16.10。

## 4. 故障症状与恢复契约

升级窗口故障相互关联，验收以**最终数据库状态、HTTP 行为与命令输出**为准（不绑定具体实现方式）：

### 4.1 剂量换算与历史迁移（F2）
历史遗留字段 `dose_mcg` 约定：**药品代码以 `TAB` 开头**（`LEFT(drug_code,3)='TAB'`）的口服药，其 `dose_mcg` 源值已是 **mg**；其余药品源值为 **mcg**。正确换算：
```
dose = dose_mcg                (TAB*)
dose = dose_mcg / 1000         (其余)
unit = 'mg'                    (全部)
```
必须同时修复：
1. `records/dose.py` 的 `convert_dose`（API 下单与 seed 导入共用）；
2. `records/migrations/0002_dose_conversion.py`（历史迁移对已有行的换算）；
3. 对历史库中已按错误规则落库的剂量，提供修复命令 `repair_doses`（见 4.6）；
4. 允许新增迁移（如 0003）在迁移路径中纠正历史剂量并补齐索引。

### 4.2 序列错位（F1）
`seed.py` 用显式 id COPY 导入后必须推进 4 张表（`records_patient`、`records_bed`、`records_encounter`、`records_medicationorder`）的 identity 序列（`setval` 到 `max(id)`），使 `nextval` 严格大于 `max(id)`，新患者/就诊/医嘱创建返回 201。已有库需由 `repair_data` 对齐序列。

### 4.3 并发死锁与冗余列维护（F3 / F6）
必须保证以下**不变式**在任意合法写流程与并发下成立，且历史脏数据可通过 `repair_data` 修复：
- `Patient.encounter_count = COUNT(records_encounter WHERE patient_id=p.id)`；
- `Patient.active_encounter_id = 该患者 active 就诊的 id（若有多条取最新 id；API 正常流程下至多 1 条 active），无则为 NULL`；
- `Bed`：当存在 `status='active'` 且 `bed_id=b.id` 的就诊时 `status='occupied'` 且 `current_encounter_id=该 active 就诊 id（取最新）`；否则 `status='free'` 且 `current_encounter_id IS NULL`；
- `Encounter`：`status='active'` 时 `closed_at IS NULL`；`status='discharged'` 时 `closed_at IS NOT NULL`；
- 每患者至多 1 条 active 就诊（`multi_active = 0`）。
- **入院（POST /api/encounters）**：若目标床位当前有 active 占用就诊，自动将其出院（`status='discharged'`，`closed_at=now()`，`discharge_note='auto-discharged by admission'`）；若该患者已有其他 active 就诊，同样自动出院（相同 note，并释放其旧床位）；新就诊写入后同步床位与受影响患者的冗余列。任何床位/患者自动出院都应保持上述不变式。
- **出院（POST /api/encounters/<id>/discharge）**：该就诊置 discharged、`closed_at=now()`、`discharge_note=note`（未提供则为空串）；释放其床位（`status='free'` 且 `current_encounter_id=NULL`）；同步患者 `active_encounter_id`（无其他 active 则为 NULL）；`encounter_count` 不变。
- 并发：8 线程同时在同一组床位/患者上反复入院/出院，不得出现 HTTP 5xx、PostgreSQL 死锁（40P01）或不变式破坏。

### 4.4 配置（F4）
- `DEBUG` 默认关闭，由环境变量 `EMR_DEBUG`（`1/true/yes/on` 时开启）控制；默认下 `/api/ops/boom` 返回 JSON 500 `{"error":{"code":"server_error",...}}`（`application/json`），不得返回 Django HTML 调试页/堆栈。
- 删除 `DATABASES['default']['OPTIONS']` 中残留的 `statement_timeout=350`；`/api/ops/audit` 在全量 1,244,984 医嘱上必须返回 200 且 `ok=true`、四项 `violations` 全 0。

### 4.5 索引（F5）
为三个外键列建立有效索引（可用复合索引且以该列为前导列）：
- `records_encounter(patient_id)`（供患者就诊列表与计数）；
- `records_encounter(bed_id)`（供床位状态核对）；
- `records_medicationorder(encounter_id)`（供医嘱列表/详情）。
`EXPLAIN (FORMAT JSON)` 下按 `patient_id` 查就诊、按 `encounter_id` 查医嘱必须走索引且不得对相应大表 Seq Scan；模型状态需与迁移一致（`makemigrations --check --dry-run` rc=0）。

### 4.6 历史数据修复命令（必须提供，幂等、可 `--check`）
两个 Django 管理命令（位于 `records/management/commands/`），stdout 输出**单行合法 JSON**，`--check` 只检查不修改并在存在问题时以退出码 1 结束：

1. `python manage.py repair_doses [--check]`
   - `--check` 输出：`{"ok": bool, "total": int, "mismatched": int}`；`mismatched>0` 时 `ok=false` 且退出码 1；干净时退出码 0。
   - 修复输出：`{"ok": bool, "fixed": int, "remaining": int, "total": int}`；修复后 `remaining=0, ok=true` 退出码 0；**第二次运行 `fixed=0`**。
   - 修复范围：所有违反 4.1 换算/单位规则的 `records_medicationorder` 行。
2. `python manage.py repair_data [--check]`
   - `--check` 输出：`{"ok": bool, "patients": int, "beds": int, "encounters": int, "sequences": int}`；任一计数 >0 时 `ok=false` 且退出码 1。
   - 修复输出：`{"ok": true, "patients_fixed": int, "beds_fixed": int, "encounters_fixed": int, "sequences_fixed": int}`；**第二次运行四个修复计数均为 0**，`--check` 退出码 0。
   - 修复规则：
     - 患者冗余列按实际就诊重算；
     - 床位状态/当前就诊按实际 active 就诊重算；
     - `discharged` 且 `closed_at IS NULL` -> 设 `closed_at = admit_at + INTERVAL '1 day'`（确定性规则；验证只要求非空且不早于 `admit_at`）；`active` 且 `closed_at IS NOT NULL` -> 置 NULL；
     - 同一患者多条 active：保留 id 最新的一条，其余置 discharged（`closed_at` 补为 `admit_at + 1 day`，note `'auto-discharged by repair'`）；
     - 4 张表 identity 序列：`nextval` 不严格大于 `max(id)` 时 `setval` 到 `max(id)`。
   - `repair_data` 的 `encounters` 计数包含关闭时间违反 + 多余 active 行；`repair_data` 修复后所有不变式必须为 0。
3. 新库（已用修复后的 `seed.py` 导入）运行两个命令的 `--check` 必须直接 `ok=true`（全 0）。

## 5. 阶段需求（多轮演进）

**第 1 轮（基线复现与根因定位）**：跑通 `migrate` + 全量 `seed` + 14 条遗留测试 + `bench.py`，记录症状、TAB 错误行数（498,002）、D1/D2/D3 违反数、基线判分（24/56 FAIL）到 `task/docs/{BASELINE,DIAGNOSIS,repro}.md`。
**第 2 轮（代码/迁移/导入修复）**：修正 `dose.py`、迁移 0002、`seed.py`（生成器物化、序列推进、数据注入与 `closed_at` 修复）、补齐三个外键索引（新迁移）。
**第 3 轮（并发/配置/恢复命令）**：修复入院/出院死锁与冗余列同步；`DEBUG` 环境变量化并移除 `statement_timeout=350`；实现幂等 `repair_doses` / `repair_data`（支持 `--check` 与 JSON 摘要）。
**第 4 轮（判分与交付）**：独立 verifier 56 项在参考解全过、initial 按设计失败；生成可 `git apply` 到 `task/initial` 的 `solution/reference-solution.patch`（应用后与 `solution/reference/` 逐字节一致）；完成变体判别、变异测试、里程碑检查点、模型试做与反作弊审计记录。

> 注：`task/initial` 是**未修复的故障快照**（含 F1–F6 全部症状），作为「空提交」必须被判分器判 FAIL（24/56，失败集 32 项见 `verifier/starter-report.json`）。参考解在 `solution/reference/`。

## 6. 独立判分器（56 项，六组）

| 组 | 数量 | 覆盖 |
|---|---:|---|
| **G** 数据/API 金标准 | 12 | 固定种子计数、TAB/非 TAB/单位域全表不变式、患者分页/详情、就诊详情/医嘱列表、创建医嘱（TAB/INJ）、给药、医嘱详情 oracle 对比 |
| **E** 索引/计划/迁移 | 10 | 三个 FK 索引目录核对、患者就诊与医嘱 EXPLAIN 无 Seq Scan、PK 查询 sanity、`makemigrations --check`、隔离库迁移路径（0001 + 原始历史行 + migrate -> 250mg/500mg）、索引汇总 |
| **F** 故障修复与不变式 | 12 | 患者/就诊/医嘱创建（序列）、患者/床位/出院时间/多 active 不变式、`/api/ops/audit`、`/api/ops/boom`、`repair_doses --check`、`repair_data --check`、命令注册 |
| **R** HTTP 契约 | 8 | healthz/404、分页校验、缺失资源、患者/就诊/医嘱校验、错误信封与 Content-Type、分页与排序 |
| **S** 遗留/生成器/冒烟 | 6 | `manage.py check`、14 条遗留测试、`gen_data --check`、`bench.py`、冻结文件 SHA-256、`migrate --check` |
| **C** 并发与损坏恢复 | 8 | 8 并发入院/出院风暴、风暴后审计、模拟 500 行剂量损坏检测/修复/幂等、模拟一致性+序列损坏检测/修复/幂等、修复后 API 写入与最终审计 |

verifier 黑盒：复制目标到临时目录，创建一次性 PostgreSQL 库（`emr_v_*`），运行目标自己的 `migrate`/`seed`/`runserver` 与修复命令，仅通过 HTTP、独立 psycopg 连接、系统目录与 `EXPLAIN` 判定，不 import 目标实现。

## 7. 允许 / 禁止

- **允许**：修改 `records/` 下代码、模型、迁移、管理命令；修改 `scripts/seed.py`、`emr_site/settings.py`、`README.md`；新增迁移/命令/辅助模块；使用 ORM、原生 SQL、psycopg、事务级锁或表锁、advisory lock 等任意正确实现。
- **禁止**：修改 `tests/legacy/test_contracts.py` 或 `scripts/gen_data.py`（SHA-256 冻结）；删改契约测试；减少 `seed.py` 默认 full 规模或篡改数据分布；硬编码 API 返回/跳过真实数据库；把修复命令做成假输出；引入外部网络/服务依赖（判分环境离线）；泄露 DEBUG 堆栈页。违反冻结文件或数据规模将直接导致对应检查失败。

## 8. 交付物（Harbor 布局）

```
task.toml  instruction.md  environment/Dockerfile  solution/solve.sh  tests/test.sh
task/TASK.md  task/docs/{BASELINE,DIAGNOSIS,repro}.md  task/initial/…
solution/{reference/,reference-solution.patch,DESIGN.md,BENCHMARKS.md}
verifier/{run_verifier.py,oracle.py,goldens.json,check_discrimination.py,variants/,report.json,starter-report.json,discrimination-report.json,mutation-report.json}
milestones/{milestones.md,milestones.json,run_all.py,checkpoints/}
trial/{TRIAL.md,trial.json,model-trial/}  audit/{ANTI_CHEAT.md,anti_cheat_checks.json}
records/{timeline.json,timestamps.md,tokens.json,tokens.md,trajectory_template.json}
tools/  logs/  README.md  LICENSE  SOURCES.md  THIRD-PARTY.md  UNIQUENESS.md  rubric.md  rubric.json  MANIFEST.sha256
```

**判分入口**（Harbor `tests/test.sh` 默认目标 `/workspace`；造题机原生命令）：
```powershell
python verifier\run_verifier.py --target solution\reference --out verifier\report.json   # 期望 56/56 PASS
python verifier\run_verifier.py --target task\initial      --out verifier\starter-report.json # 期望 FAIL（24/56）
python verifier\check_discrimination.py   # ALT 56/56 PASS；S1–S8 全部 FAIL 且命中 must_fail
python tools\mutate_tests.py              # 12 个逻辑变异体全部 killed
python tools\check_package.py --no-write  # 4/4 parts present + manifest ok
```
