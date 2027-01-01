# 参考镜像（本机无 Docker，未执行；全部实测来自原生 PostgreSQL 16.10，见 task/docs/repro.md）
FROM python:3.12-slim
WORKDIR /workspace
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]
