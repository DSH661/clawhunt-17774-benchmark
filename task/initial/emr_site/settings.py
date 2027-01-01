"""安泰医疗 EMR 平台 settings（initial：生产故障快照版本）。

本文件是「2026-03 升级窗口」后的生产配置快照，包含两处配置故障（F4）：
  - DEBUG 被硬编码为 True（升级调试遗留），错误路径会泄露堆栈页；
  - DATABASES['default']['OPTIONS']['options'] 残留压测参数 statement_timeout=350（毫秒），
    使合法的重查询（如审计聚合）在线上被 PG 直接取消（"canceling statement due to statement timeout"）。

修复方向：DEBUG 改为环境变量控制（默认关闭）；删除 statement_timeout 覆盖。
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("EMR_SECRET_KEY", "dev-only-insecure-emr-key-change-me")
DEBUG = True  # F4 配置故障：升级窗口调试遗留，生产环境泄露堆栈
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = ["records"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
ROOT_URLCONF = "emr_site.urls"
WSGI_APPLICATION = "emr_site.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("EMR_DB_NAME", "emr_dev"),
        "USER": os.environ.get("EMR_DB_USER", "postgres"),
        "PASSWORD": os.environ.get("EMR_DB_PASSWORD", ""),
        "HOST": os.environ.get("EMR_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("EMR_DB_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"options": "-c statement_timeout=350"},  # F4 配置故障：压测遗留
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = False
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576
