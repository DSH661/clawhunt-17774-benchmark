# 参考 Makefile（本机无 make，未执行；全部实测来自原生 PostgreSQL 16.10）
.PHONY: migrate seed test run bench
migrate:
	python manage.py migrate --noinput
seed:
	python scripts/seed.py
test:
	python manage.py test tests.legacy
run:
	python manage.py runserver 0.0.0.0:8000 --noreload
bench:
	python scripts/bench.py --base http://127.0.0.1:8000
