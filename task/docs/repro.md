# 复现步骤（#17774 医疗 EMR·故障诊断与恢复）

## 1. 环境
- 实测环境：Windows 11 x64（无 Docker/make/Harbor 运行器）、Python 3.12.10、Django 5.2.20、psycopg 3.3.11、PostgreSQL 16.10（原生实例，trust 认证）。
- 判分器仅依赖 Python 标准库 + psycopg（已随环境安装）；不需要联网、账号或外部服务。
- 数据库连接通过环境变量：`EMR_DB_HOST`(127.0.0.1)、`EMR_DB_PORT`（本机实测 54330；按环境设置）、`EMR_DB_USER`(postgres)、`EMR_DB_PASSWORD`('')、`EMR_DB_NAME`。每个步骤请使用独立数据库名（前缀 `emr_17774_*`）。

## 2. 初始故障快照（initial）
```powershell
$env:PYTHONUTF8 = "1"; $env:EMR_DB_HOST="127.0.0.1"; $env:EMR_DB_PORT="54330"; $env:EMR_DB_USER="postgres"; $env:EMR_DB_NAME="emr_17774_init"
cd task\initial
python -X utf8 manage.py migrate --noinput
python -X utf8 scripts/seed.py            # 全量：25000 患者 / 124498 就诊 / 1244984 医嘱 / 80 床位
python -X utf8 manage.py test tests.legacy -v 1   # 初始态：Ran 14 tests, FAILED (failures=6)
python -X utf8 manage.py runserver 127.0.0.1:8000 --noreload
# 另开终端：
python -X utf8 scripts\bench.py --base http://127.0.0.1:8000 --samples 5 --storm
```
初始态可观察到：`POST /api/patients` -> 500（序列错位）；`GET /api/ops/audit` -> 500（statement_timeout=350）；`GET /api/ops/boom` -> HTML DEBUG 堆栈；全部 TAB* 口服药展示剂量为正确值的 1/1000；患者/床位/closed_at 不变式分别有 84 / 40 / 8 条违反；死锁风暴出现 5xx。

## 3. 参考解（reference）与 patch
```powershell
cd solution\reference
python -X utf8 manage.py migrate --noinput     # 0001 -> 0002(修正换算) -> 0003(修复历史剂量 + 3 个外键索引)
python -X utf8 scripts/seed.py                 # 全量 seed（含序列推进与数据清理）
python -X utf8 manage.py test tests.legacy -v 1
python -X utf8 manage.py repair_doses --check  # 新库应 ok=true, mismatched=0
python -X utf8 manage.py repair_data --check   # 新库应 ok=true, patients/beds/encounters/sequences 全 0
# 历史脏库恢复（在已有错误数据的库上）：
python -X utf8 manage.py migrate --noinput
python -X utf8 manage.py repair_doses          # 幂等；再跑一次 fixed=0
python -X utf8 manage.py repair_data           # 幂等；再跑一次四项 fixed=0
# patch（initial -> reference，可应用到 initial 副本后逐字节一致）：
cd task\initial_copy && git apply ..\..\solution\reference-solution.patch
```

## 4. 独立判分器（verifier，56 项）
```powershell
cd <package root>
python -X utf8 verifier\run_verifier.py --target solution\reference --out verifier\report.json   # 56/56 PASS
python -X utf8 verifier\run_verifier.py --target task\initial --out verifier\starter-report.json # 24/56 FAIL（预期）
python -X utf8 verifier\check_discrimination.py          # ALT 56/56 PASS；S1–S8 FAIL 命中 must_fail
python -X utf8 tools\mutate_tests.py                     # 12 个逻辑变异体全部 killed
```
- 判分器黑盒：把 target 拷到临时目录、建一次性数据库 `emr_v_*`、跑 `manage.py migrate` + `scripts/seed.py`、启动目标自带 `runserver`，仅通过 HTTP、独立 psycopg 连接、PostgreSQL 系统目录与 `EXPLAIN (FORMAT JSON)` 判定；另有隔离库 `emr_m_*` 验证 0001->migrate 的迁移路径。结束后停进程、删库、清临时目录。不 import 被测代码。
- 环境变量：`EMR_DB_HOST/PORT/USER/PASSWORD`（与上文一致）；`EMR_VERIFY_SCALE=small` 仅用于快速调试/变异测试（2,500 / 12,433 / 124,340）；full 为最终口径。`EMR_VERIFY_KEEP=1` 保留临时目录排查。

## 5. 题包自检与清单
```powershell
python -X utf8 tools\gen_data.py --check 2>$null; # 实际在 workspace 内：python -X utf8 scripts\gen_data.py --check
python -X utf8 tools\check_package.py            # 写 package-report.json
python -X utf8 tools\make_manifest.py            # 生成 MANIFEST.sha256
python -X utf8 tools\check_package.py --no-write # 4/4 parts present + manifest ok
```

## 6. 边界说明
- 造题机无 Docker/make/Harbor 运行器：`environment/Dockerfile`、`solution/solve.sh`、`tests/test.sh` 仅做静态检查，全部实测数据来自原生 PostgreSQL 16.10 + Django runserver。
- 合成数据：全部为虚构患者/科室/药品/剂量（seed=20270301），无真实医疗数据、无真实 PII、无凭证。
- 不可修改文件：`tests/legacy/test_contracts.py`、`scripts/gen_data.py`（SHA-256 冻结于 `verifier/goldens.json`）。
