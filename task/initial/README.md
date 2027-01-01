# 安泰医疗 EMR（initial 故障快照）

Django 5.2 + PostgreSQL 16 的住院/门诊电子病历后端。本工作区是「2026-03 升级窗口」
之后的生产故障快照（含 6 类相互关联的故障），任务是通过诊断与修复让系统恢复并通过
独立 verifier 判分。详见 `task/TASK.md` 与 `task/docs/`。

## 快速开始（原生 PostgreSQL）

```bash
export EMR_DB_HOST=127.0.0.1 EMR_DB_PORT=5432 EMR_DB_USER=postgres EMR_DB_NAME=emr_dev
python manage.py migrate --noinput
python scripts/seed.py            # 全量 25,000 / ~120,000 / ~1,200,000
python manage.py test tests.legacy
python manage.py runserver 127.0.0.1:8000 --noreload
python scripts/bench.py --base http://127.0.0.1:8000
```
