#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""症状采集 bench（纯标准库）：对运行中的 EMR 实例测量关键路径延迟与故障症状。

用法（需先 migrate + seed + 启动 runserver）：
  python scripts/bench.py --base http://127.0.0.1:8000
输出：各接口 P50/P95、审计接口状态/耗时、并发死锁风暴摘要。
"""
import argparse
import concurrent.futures
import datetime
import json
import statistics
import urllib.error
import urllib.request


def http(base, method, path, body=None, timeout=60):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    t0 = datetime.datetime.now()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8")), (datetime.datetime.now() - t0).total_seconds() * 1000
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:120], (datetime.datetime.now() - t0).total_seconds() * 1000
    except Exception as e:
        return 0, str(e)[:120], (datetime.datetime.now() - t0).total_seconds() * 1000


def p95(vals):
    s = sorted(vals)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--samples", type=int, default=20)
    ap.add_argument("--storm", action="store_true", help="运行死锁风暴")
    args = ap.parse_args()
    base = args.base.rstrip("/")

    def bench(name, method, path, body=None, expect=200):
        lat, errs = [], 0
        for _ in range(5):
            st, _, _ = http(base, method, path, body)
        for _ in range(args.samples):
            st, _, ms = http(base, method, path, body)
            lat.append(ms)
            if st != expect:
                errs += 1
        print("%-34s p50=%7.1f p95=%7.1f max=%7.1f errors=%d" % (
            name, statistics.median(lat), p95(lat), max(lat), errs))

    st, body, ms = http(base, "GET", "/healthz")
    print("healthz status=%s ms=%.1f" % (st, ms))
    st, body, ms = http(base, "POST", "/api/patients",
                        {"mrn": "MRN-BENCH-01", "name": "基准测试", "gender": "M", "birth_date": "1980-01-01"})
    print("POST /api/patients status=%s (F1 症状：故障快照应为 500 duplicate key)" % st)
    st, body, ms = http(base, "GET", "/api/ops/audit")
    print("GET /api/ops/audit status=%s ms=%.1f (F4 症状：statement_timeout=350 下应为 500)" % (st, ms))
    st, body, ms = http(base, "GET", "/api/ops/boom")
    print("GET /api/ops/boom status=%s body_prefix=%s (F4 症状：DEBUG 堆栈页)" % (st, str(body)[:60]))

    bench("patients list p1 s20", "GET", "/api/patients?page=1&page_size=20")
    bench("patient detail 12345", "GET", "/api/patients/12345")
    bench("patient encounters 12345", "GET", "/api/patients/12345/encounters")

    if args.storm:
        # 死锁风暴：8 线程在热门床位间反复入院/出院（F3 症状：故障快照出现 5xx/40P01）
        beds = []
        for b in range(1, 9):
            st, body, _ = http(base, "GET", "/api/patients/%d/encounters" % ((b * 7919) % 25000 + 1))
        def worker(wid):
            errs = 0
            for k in range(25):
                b = (wid + k) % 8 + 1
                owner_p = (b * 7919) % 25000 + 1
                st, body, _ = http(base, "POST", "/api/encounters",
                                   {"patient_id": (b * 1237 + k) % 25000 + 1, "bed_id": b,
                                    "department": "急诊科", "doctor_id": 1})
                if st != 201:
                    errs += 1
                enc_id = (body or {}).get("encounter", {}).get("id") if isinstance(body, dict) else None
                if enc_id:
                    st2, _, _ = http(base, "POST", "/api/encounters/%d/discharge" % enc_id, {})
                    if st2 != 200:
                        errs += 1
            return errs
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            errs = list(ex.map(worker, range(8)))
        print("deadlock storm: workers=8 ops=200 errors=%d (F3 症状：故障快照应 >0)" % sum(errs))


if __name__ == "__main__":
    main()
