"""安泰医疗 EMR 平台 settings（修复版）。

修复点（F4）：
  - DEBUG 改为环境变量 EMR_DEBUG 控制，默认关闭（不泄露 Django 调试堆栈页）；
  - 删除 DATABASES OPTIONS 中残留的 350ms 压测超时参数。
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("EMR_SECRET_KEY", "dev-only-insecure-emr-key-change-me")
DEBUG = os.environ.get("EMR_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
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
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = False
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576
