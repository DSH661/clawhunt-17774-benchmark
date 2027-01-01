# -*- coding: utf-8 -*-
"""Shared helper for #17774 milestone checkpoints."""
import json, os, subprocess, sys, time
from pathlib import Path

PKG = Path(__file__).resolve().parents[2]
PY = sys.executable


def read(rel):
    p = PKG / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def load(rel):
    try:
        return json.loads(read(rel))
    except Exception:
        return None


def env_with_db():
    e = dict(os.environ)
    e.setdefault("PYTHONUTF8", "1")
    e.setdefault("EMR_DB_HOST", "127.0.0.1")
    e.setdefault("EMR_DB_PORT", "54330")
    e.setdefault("EMR_DB_USER", "postgres")
    e.setdefault("EMR_DB_PASSWORD", "")
    e.pop("EMR_DEBUG", None)
    return e


def run(args, env=None, timeout=300, cwd=None):
    return subprocess.run(args, cwd=str(cwd or PKG), env=env or env_with_db(), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def finish(mid, title, ok, detail):
    print("[%s] %s :: %s | %s" % (mid, "PASS" if ok else "FAIL", title, json.dumps(detail, ensure_ascii=False)[:400]), flush=True)
    sys.exit(0 if ok else 1)
