#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mutation testing for #17774 (12 logic/contract mutants): each mutant is a single-point defect
applied to the reference workspace; the independent verifier is then run on a temp copy and the
mutant is KILLED iff at least one check fails (and the expected failure id is among them).

Usage:
    python tools/mutate_tests.py                # all 12 mutants (EMR_VERIFY_SCALE=small by default)
    python tools/mutate_tests.py --only M01 M05
    python tools/mutate_tests.py --scale full   # slower, optional
Writes verifier/mutation-report.json and prints one line per mutant.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "solution" / "reference"
OUT = ROOT / "verifier" / "mutation-report.json"
SKIP = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")

MUTANTS = [
    ("M01", "records/dose.py", "TAB* 也除以 1000（原缺陷复现）", [
        ('    if str(drug_code).startswith("TAB"):\n        return value, "mg"\n    return value / Decimal(1000), "mg"\n',
         '    return value / Decimal(1000), "mg"\n'),
    ], "G02"),
    ("M02", "records/dose.py", "非 TAB 药品不除以 1000", [
        ('    return value / Decimal(1000), "mg"\n', '    return value, "mg"\n'),
    ], "G03"),
    ("M03", "records/dose.py", "单位写错为 mcg", [
        ('    if str(drug_code).startswith("TAB"):\n        return value, "mg"\n    return value / Decimal(1000), "mg"\n',
         '    if str(drug_code).startswith("TAB"):\n        return value, "mcg"\n    return value / Decimal(1000), "mcg"\n'),
    ], "G04"),
    ("M04", "scripts/seed.py", "患者 1 计数注水 +1（D1 不一致）", [
        ('cp.write_row((p, r[1], r[2], r[3], r[4].isoformat(), counters[p], active_ids[p],',
         'cp.write_row((p, r[1], r[2], r[3], r[4].isoformat(), counters[p] + (1 if p == 1 else 0), active_ids[p],'),
    ], "F04"),
    ("M05", "scripts/seed.py", "跳过 4 张表 identity 序列推进（F1）", [
        ('        for table in SEQ_TABLES:\n            cur.execute(\n                "SELECT setval(pg_get_serial_sequence(%s, \'id\'), "\n                "GREATEST((SELECT COALESCE(MAX(id), 0) FROM " + table + "), 1), true)",\n                [table])\n',
         '        pass  # M05: skip sequence advancement\n'),
    ], "F01"),
    ("M06", "scripts/seed.py", "床位 1 状态写错（D2）", [
        ('            return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],\n                    "occupied" if enc_id else "free", enc_id)',
         '            return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],\n                    ("free" if b == 1 else ("occupied" if enc_id else "free")), (None if b == 1 else enc_id))'),
    ], "F05"),
    ("M07", "scripts/seed.py", "不修复 discharged 的 closed_at=NULL（D3）", [
        ('                if r[4] == "discharged" and closed is None:\n                    closed = r[3] + datetime.timedelta(days=1)\n',
         '                # M07: keep discharged closed_at NULL\n'),
    ], "F06"),
    ("M08", "records/views.py", "出院不释放床位（F6）", [
        ('        if bed_id is not None:\n            _sync_beds([bed_id])\n',
         '        if False and bed_id is not None:\n            _sync_beds([bed_id])\n'),
    ], "S02"),
    ("M09", "records/views.py", "入院不同步患者计数/active（F6）", [
        ('        if affected_beds:\n            _sync_beds(affected_beds)\n        _sync_patients(affected_patients)\n',
         '        if affected_beds:\n            _sync_beds(affected_beds)\n'),
    ], "S02"),
    ("M10", "records/views.py", "入院不自动出院原占用/旧 active（F3/F6）", [
        ('        for old in old_active:\n            affected_patients.add(old.patient_id)\n',
         '        for old in []:\n            affected_patients.add(old.patient_id)\n'),
    ], "S02"),
    ("M11", "emr_site/settings.py", "DEBUG 硬编码 True（F4）", [
        ('DEBUG = os.environ.get("EMR_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")',
         'DEBUG = True'),
    ], "F09"),
    ("M12", "records/management/commands/repair_doses.py", "repair_doses 对 TAB* 仍除以 1000", [
        ('EXPECTED = "CASE WHEN LEFT(drug_code, 3) = \'TAB\' THEN dose_mcg::numeric ELSE dose_mcg::numeric / 1000 END"',
         'EXPECTED = "dose_mcg::numeric / 1000"'),
    ], "F10"),
]


def apply_mutant(ws: Path, rel: str, reps):
    p = ws / rel
    s = p.read_text(encoding="utf-8")
    orig = s
    for old, new in reps:
        if old not in s:
            raise RuntimeError("mutant pattern not found in " + rel + ": " + old[:70])
        s = s.replace(old, new)
    if s == orig:
        raise RuntimeError("mutant produced no change: " + rel)
    p.write_text(s, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--scale", default="small")
    args = ap.parse_args()
    only = set(args.only or [])
    scale = args.scale
    prev = {}
    if OUT.is_file():
        try:
            prev = {m["id"]: m for m in json.loads(OUT.read_text(encoding="utf-8")).get("mutants", [])}
        except Exception:
            prev = {}
    entries = dict(prev)
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "EMR_VERIFY_SCALE": scale})
    for mid, rel, desc, reps, expect in MUTANTS:
        if only and mid not in only:
            continue
        t0 = time.time()
        tmp = tempfile.mkdtemp(prefix="emr17774_mut_")
        ws = os.path.join(tmp, "ws")
        shutil.copytree(str(REF), ws, ignore=shutil.ignore_patterns(*SKIP))
        try:
            apply_mutant(Path(ws), rel, reps)
            out = os.path.join(tmp, "report.json")
            subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "verifier" / "run_verifier.py"),
                            "--target", ws, "--out", out],
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            rep = json.loads(Path(out).read_text(encoding="utf-8")) if os.path.isfile(out) else None
            failed_ids = sorted(c["id"] for c in rep["checks"] if not c["ok"]) if rep else ["NO_REPORT"]
            killed = len(failed_ids) > 0 and (expect in failed_ids or "NO_REPORT" in failed_ids)
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect,
                            "killed": killed, "failed_ids": failed_ids, "failed_count": len(failed_ids),
                            "secs": round(time.time() - t0, 1)}
            print(("[KILLED] " if killed else "[ALIVE ] ") + f"{mid} {desc} -> failed={failed_ids[:8]} ({entries[mid]['secs']}s)", flush=True)
        except Exception as e:
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect, "killed": False,
                            "failed_ids": [], "failed_count": 0, "error": str(e)[:200], "secs": round(time.time() - t0, 1)}
            print(f"[ERROR ] {mid} {desc}: {str(e)[:160]}", flush=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        ordered = [entries[k] for k in sorted(entries)]
        killed_n = sum(1 for m in ordered if m.get("killed"))
        report = {"scale": scale, "total": len(ordered), "killed": killed_n, "alive": len(ordered) - killed_n,
                  "ok": len(ordered) == 12 and killed_n == 12,
                  "note": "12 logic/contract mutants on reference; verifier run at EMR_VERIFY_SCALE=" + scale,
                  "mutants": ordered}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    rep = json.loads(OUT.read_text(encoding="utf-8"))
    print(f"mutation: total={rep['total']} killed={rep['killed']} alive={rep['alive']} killed={rep['killed']} alive={rep['alive']}")
    print(f"MUTATION killed={rep['killed']} alive={rep['alive']} (scale={scale})")
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
