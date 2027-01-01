# 安泰医疗 EMR（reference 参考解）

Django 5.2 + PostgreSQL 16 的住院电子病历后端参考解：已修复升级窗口引入的 6 类故障
（F1 序列错位、F2 剂量换算与迁移、F3 入院/出院死锁、F4 DEBUG/statement_timeout 配置、
F5 三个外键缺索引、F6 反规范化冗余与历史数据不一致）。

## 快速开始（原生 PostgreSQL）

```bash
export EMR_DB_HOST=127.0.0.1 EMR_DB_PORT=5432 EMR_DB_USER=postgres EMR_DB_NAME=emr_dev
python manage.py migrate --noinput      # 0001 -> 0002(修正换算) -> 0003(修复数据 + 索引)
python scripts/seed.py                  # 全量 25,000 / ~120,000 / ~1,200,000
python manage.py test tests.legacy      # 14/14 OK
python manage.py repair_doses --check   # 新库应 ok=true, mismatched=0
python manage.py repair_data --check    # 新库应 ok=true, 全部 0
python manage.py runserver 127.0.0.1:8000 --noreload
python scripts/bench.py --base http://127.0.0.1:8000
```

## 历史故障快照修复流程（已有脏数据时）

```bash
python manage.py migrate --noinput      # 应用 0003（索引 + 已落库剂量的纠正）
python manage.py repair_doses           # 幂等重算全部错误剂量/单位，--check 可预检
python manage.py repair_data            # 幂等修复患者计数/床位/closed_at/序列，--check 可预检
```
