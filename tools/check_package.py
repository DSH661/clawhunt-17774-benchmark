#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark package self-check for #17774 (EMR fault diagnosis & recovery, Harbor).

Usage:
    python tools/check_package.py            # check + write package-report.json
    python tools/check_package.py --no-write # check only (also verifies MANIFEST.sha256 if present)

Four parts:
  1. task          task/TASK.md + docs (BASELINE/DIAGNOSIS/repro) + task/initial baseline workspace + 14 legacy tests
  2. solution      solution/reference (dose/migration/seed/views/settings + repair_doses/repair_data) + patch + DESIGN + BENCHMARKS
  3. verification  rubric (>=25 items) + independent verifier (56 checks) + 9 variants + reports (56/56, 24/56, ALL OK, 12 mutants) + logs
  4. provenance    README/LICENSE/SOURCES/THIRD-PARTY/UNIQUENESS + tools + milestones/trial/audit/records + manifest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_NAME = "package-report.json"
MANIFEST_NAME = "MANIFEST.sha256"
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv", ".work", ".tmp", "smoke-out", "media"}
EXCLUDED_FILES = {MANIFEST_NAME, ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}

CHECK_IDS = (
    [f"G{i:02d}" for i in range(1, 13)] + [f"E{i:02d}" for i in range(1, 11)] +
    [f"F{i:02d}" for i in range(1, 13)] + [f"R{i:02d}" for i in range(1, 9)] +
    [f"S{i:02d}" for i in range(1, 7)] + [f"C{i:02d}" for i in range(1, 9)]
)
STARTER_PASSED = 24
STARTER_FAILED = 32
STARTER_FAILS = set([
    "G02", "G10", "G12",
    "E01", "E02", "E03", "E04", "E05", "E09", "E10",
    "F01", "F02", "F03", "F04", "F05", "F06", "F08", "F09", "F10", "F11", "F12",
    "R01", "R05",
    "S02",
    "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08",
])
VARIANT_IDS = ["ALT", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]
LOGS_REQUIRED = ["verifier-reference.log", "verifier-starter.log", "discrimination.log", "mutation.log",
                 "trial.log", "milestones.log", "legacy-tests.log", "bench.log", "clean-repro.log", "check_package.log"]
INITIAL_FILES = ["manage.py", "requirements.txt", "emr_site/settings.py", "emr_site/urls.py", "emr_site/wsgi.py",
                 "records/dose.py", "records/models.py", "records/views.py",
                 "records/migrations/0001_initial.py", "records/migrations/0002_dose_conversion.py",
                 "scripts/gen_data.py", "scripts/seed.py", "scripts/bench.py",
                 "tests/legacy/test_contracts.py", "README.md", "Dockerfile", "docker-compose.yml", "Makefile"]
REFERENCE_EXTRA = [
    "records/migrations/0003_core_indexes.py",
    "records/management/__init__.py",
    "records/management/commands/__init__.py",
    "records/management/commands/repair_doses.py",
    "records/management/commands/repair_data.py",
]


class Check:
    def __init__(self, item, ok, detail=""):
        self.item, self.ok, self.detail = item, bool(ok), str(detail)[:240]

    def as_dict(self):
        return {"item": self.item, "ok": self.ok, "detail": self.detail}


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if rel.name in EXCLUDED_FILES or rel.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        out.append(rel)
    out.sort(key=lambda r: r.as_posix())
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def exists(rel):
    return (ROOT / rel).exists()


def load_json(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def check_task():
    c = []
    t = read_text("task/TASK.md")
    c.append(Check("task/TASK.md: stages + allowed/forbidden + invariants + repair commands + 56 checks",
                   len(t) > 3000 and all(k in t for k in ("阶段", "允许", "禁止", "不变式", "repair_doses", "repair_data", "56 项"))))
    base = read_text("task/docs/BASELINE.md")
    c.append(Check("task/docs BASELINE/DIAGNOSIS/repro present with real measured numbers",
                   all(exists("task/docs/" + f) for f in ("BASELINE.md", "DIAGNOSIS.md", "repro.md"))
                   and "498,002" in base and ("24/56" in base or "24/56" in read_text("task/docs/DIAGNOSIS.md"))))
    init = "task/initial/"
    missing = [f for f in INITIAL_FILES if not exists(init + f)]
    c.append(Check("initial workspace files present (Django project + dose/migrations/scripts/legacy tests)",
                   not missing, "missing: " + ", ".join(missing)))
    c.append(Check("initial really lacks 0003/repair commands & still has 14 legacy tests",
                   not exists(init + "records/migrations/0003_core_indexes.py")
                   and not exists(init + "records/management/commands/repair_doses.py")
                   and not exists(init + "records/management/commands/repair_data.py")
                   and read_text(init + "tests/legacy/test_contracts.py").count("    def test_") == 14))
    dose_i = read_text(init + "records/dose.py")
    seed_i = read_text(init + "scripts/seed.py")
    set_i = read_text(init + "emr_site/settings.py")
    c.append(Check("initial baseline is broken: all drugs /1000, no setval, DEBUG=True + statement_timeout=350",
                   "return Decimal(dose_mcg) / Decimal(1000), \"mg\"" in dose_i
                   and "startswith(\"TAB\")" not in dose_i
                   and "SELECT setval" not in seed_i and "DEBUG = True" in set_i and "statement_timeout=350" in set_i))
    v_i = read_text(init + "records/views.py")
    c.append(Check("initial views expose F3/F6 faults (bed->encounter lock order, no sync helpers/advisory lock)",
                   "F3 死锁" in v_i and "F6：未维护 Patient" in v_i
                   and "pg_advisory_xact_lock" not in v_i and "_sync_patients" not in v_i))
    return c


def check_solution():
    c = []
    ref = "solution/reference/"
    missing = [f for f in INITIAL_FILES + REFERENCE_EXTRA if not exists(ref + f)]
    c.append(Check("reference workspace files present (baseline + 0003 + repair_doses/repair_data)", not missing,
                   "missing: " + ", ".join(missing)))
    dose = read_text(ref + "records/dose.py")
    c.append(Check("reference dose.py: TAB* keeps source mg, others /1000, unit='mg'",
                   "startswith(\"TAB\")" in dose and "return value, \"mg\"" in dose and "/ Decimal(1000)" in dose))
    m2 = read_text(ref + "records/migrations/0002_dose_conversion.py")
    m3 = read_text(ref + "records/migrations/0003_core_indexes.py")
    c.append(Check("migrations: 0002 conditional TAB conversion; 0003 repairs data + adds 3 FK indexes",
                   "LEFT(drug_code, 3) = 'TAB'" in m2 and "repair_existing_doses" in m3
                   and "ix_encounter_patient" in m3 and "ix_encounter_bed" in m3 and "ix_medorder_encounter" in m3
                   and "AddIndex" in m3))
    rd = read_text(ref + "records/management/commands/repair_doses.py")
    rdat = read_text(ref + "records/management/commands/repair_data.py")
    c.append(Check("repair_doses/repair_data: --check dry-run, JSON summary, idempotent SQL, sequences+invariants",
                   "--check" in rd and "json.dumps" in rd and "SystemExit(1)" in rd and "MISMATCH" in rd
                   and "--check" in rdat and "json.dumps" in rdat and "setval" in rdat and "transaction.atomic" in rdat
                   and "closed_at" in rdat and "active_encounter_id" in rdat))
    st = read_text(ref + "emr_site/settings.py")
    v = read_text(ref + "records/views.py")
    c.append(Check("reference settings/views: DEBUG env default off, no statement_timeout; advisory lock + sync helpers",
                   "EMR_DEBUG" in st and "DEBUG = True" not in st and "statement_timeout" not in st
                   and "pg_advisory_xact_lock" in v and "_sync_patients" in v and "_sync_beds" in v
                   and "auto-discharged by admission" in v))
    same = True
    for rel in ("tests/legacy/test_contracts.py", "scripts/gen_data.py", "scripts/bench.py"):
        if sha256_file(ROOT / "task/initial" / rel) != sha256_file(ROOT / "solution/reference" / rel):
            same = False
    c.append(Check("legacy tests & gen_data/bench scripts byte-identical between initial and reference", same))
    seed = read_text(ref + "scripts/seed.py")
    c.append(Check("reference seed.py: advances 4 sequences, materializes generators, no D1/D2 corruption, fixes closed_at; differs from initial",
                   "setval" in seed and "list(enc_iter())" in seed and "counter_of" not in seed
                   and "closed = r[3] + datetime.timedelta(days=1)" in seed
                   and sha256_file(ROOT / "task/initial/scripts/seed.py") != sha256_file(ROOT / "solution/reference/scripts/seed.py")))
    pt = read_text("solution/reference-solution.patch")
    c.append(Check("solution/reference-solution.patch present and covers all core files",
                   len(pt) > 5000 and all(k in pt for k in (
                       "0002_dose_conversion.py", "0003_core_indexes.py", "repair_doses.py", "repair_data.py",
                       "records/views.py", "records/dose.py", "scripts/seed.py", "emr_site/settings.py",
                       "records/models.py", "--- ")), f"bytes={len(pt)}"))
    d = read_text("solution/DESIGN.md")
    c.append(Check("solution/DESIGN.md with root-cause/fix/migration/repair/verifier notes",
                   len(d) > 1200 and all(k in d for k in ("根因", "迁移", "修复", "verifier", "repair_doses", "repair_data"))))
    b = read_text("solution/BENCHMARKS.md")
    c.append(Check("solution/BENCHMARKS.md with measured 56/56 & 24/56 & seed/e2e timings",
                   len(b) > 800 and "56/56" in b and "24/56" in b and ("seed" in b) and ("耗时" in b or "秒" in b)))
    return c


def check_verification():
    c = []
    rj = load_json("rubric.json")
    rm = read_text("rubric.md")
    okr = False
    det = ""
    if isinstance(rj, dict) and isinstance(rj.get("items"), list):
        items = rj["items"]
        cats = set(str(i.get("category", "")) for i in items)
        ids = [i.get("id") for i in items]
        okr = len(items) >= 25 and len(set(ids)) == len(ids) and all(i.get("criterion") and i.get("method") and i.get("evidence") for i in items) and {"视觉", "功能", "定量"} <= cats
        det = f"items={len(items)} cats={sorted(cats)}"
    c.append(Check("rubric.json: >=25 yes/no items covering 视觉/功能/定量 with method+evidence", okr, det))
    c.append(Check("rubric.md present and mirrors rubric.json (>1500 chars, mentions 视觉/功能/定量/是/否)",
                   len(rm) > 1500 and all(k in rm for k in ("视觉", "功能", "定量", "是/否"))))
    need = ["verifier/run_verifier.py", "verifier/oracle.py", "verifier/goldens.json", "verifier/check_discrimination.py",
            "verifier/report.json", "verifier/starter-report.json", "verifier/discrimination-report.json",
            "verifier/mutation-report.json"]
    miss = [f for f in need if not exists(f)]
    c.append(Check("verifier core files + goldens + 4 reports present", not miss, "missing: " + ", ".join(miss)))
    gold = load_json("verifier/goldens.json") or {}
    gfull = (gold.get("counts") or {}).get("full") or {}
    fsha = gold.get("frozen_sha256") or {}
    gold_ok = (gfull.get("patients") == 25000 and gfull.get("encounters") == 124498
               and gfull.get("medication_orders") == 1244984 and gfull.get("beds") == 80
               and all(fsha.get(rel) == sha256_file(ROOT / "task/initial" / rel) for rel in fsha) and len(fsha) >= 2)
    c.append(Check("verifier/goldens.json: exact data counts + frozen initial sha256 match on disk", gold_ok,
                   f"counts={gfull} frozen={len(fsha)}"))
    vroot = ROOT / "verifier/variants"
    vids, bad = [], []
    if vroot.is_dir():
        for d in sorted(vroot.iterdir()):
            vj = d / "variant.json"
            if vj.is_file():
                try:
                    spec = json.loads(vj.read_text(encoding="utf-8"))
                except Exception:
                    bad.append(d.name + ": bad json"); continue
                vids.append(spec.get("id"))
                for rel in (spec.get("files") or {}).values():
                    if not (d / rel).is_file():
                        bad.append(f"{spec.get('id')}: missing {rel}")
    c.append(Check("9 discrimination variants present (ALT + S1–S8) with variant.json + overlay files",
                   sorted(v for v in vids if v) == sorted(VARIANT_IDS) and not bad,
                   f"ids={sorted(vids)} bad={bad[:2]}"))
    rep = load_json("verifier/report.json")
    ok_ref = False
    det = ""
    if isinstance(rep, dict) and isinstance(rep.get("checks"), list):
        ids = sorted(x.get("id") for x in rep["checks"])
        s = rep.get("summary", {})
        ok_ref = ids == sorted(CHECK_IDS) and s.get("total") == 56 and s.get("passed") == 56 and s.get("failed") == 0
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')}"
    c.append(Check("verifier/report.json: reference 56/56 PASS with exact id set", ok_ref, det))
    ir = load_json("verifier/starter-report.json")
    ok_i = False
    det = ""
    if isinstance(ir, dict) and isinstance(ir.get("checks"), list):
        ids = sorted(x.get("id") for x in ir["checks"])
        s = ir.get("summary", {})
        failed = set(x["id"] for x in ir["checks"] if not x.get("ok"))
        ok_i = (ids == sorted(CHECK_IDS) and s.get("total") == 56 and s.get("passed") == STARTER_PASSED
                and s.get("failed") == STARTER_FAILED and failed == STARTER_FAILS)
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')} match={failed == STARTER_FAILS}"
    c.append(Check("verifier/starter-report.json: initial 24/56 FAIL with exact 32 designed failures", ok_i, det))
    dr = load_json("verifier/discrimination-report.json")
    okd = False
    det = ""
    if isinstance(dr, dict) and isinstance(dr.get("variants"), list):
        vs = dr["variants"]
        ids = sorted(v.get("id") for v in vs)
        alt = [v for v in vs if v.get("id") == "ALT"]
        shorts = [v for v in vs if v.get("id") != "ALT"]
        alt_ok = len(alt) == 1 and alt[0].get("passed") == 56 and alt[0].get("failed") == 0 and alt[0].get("ok")
        shorts_ok = len(shorts) == 8 and all(v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok") for v in shorts)
        okd = ids == sorted(VARIANT_IDS) and all(v.get("ok") for v in vs) and alt_ok and shorts_ok and bool(dr.get("ok"))
        det = f"ids={ids} alt_ok={alt_ok} shorts_ok={shorts_ok} all_ok={all(v.get('ok') for v in vs)}"
    c.append(Check("verifier/discrimination-report.json: ALT 56/56 PASS, S1–S8 each FAIL & hit must_fail", okd, det))
    mr = load_json("verifier/mutation-report.json")
    okm = False
    det = ""
    if isinstance(mr, dict):
        ms = mr.get("mutants") or []
        okm = mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0 and len(ms) == 12 and all(x.get("killed") for x in ms)
        det = f"total={mr.get('total')} killed={mr.get('killed')} alive={mr.get('alive')}"
    c.append(Check("verifier/mutation-report.json: 12 logic mutants, all killed (alive=0)", okm, det))
    logs = ROOT / "logs"
    missing = [f for f in LOGS_REQUIRED if not (logs / f).is_file() or (logs / f).stat().st_size == 0]
    c.append(Check("logs/: required raw logs present & non-empty", not missing, "missing: " + ", ".join(missing)))
    c.append(Check("logs/verifier-reference.log shows 56/56 and logs/verifier-starter.log shows 24/56",
                   "56/56" in read_text("logs/verifier-reference.log") and "24/56" in read_text("logs/verifier-starter.log")))
    c.append(Check("logs/discrimination.log contains ALL OK", "ALL OK" in read_text("logs/discrimination.log")))
    c.append(Check("logs/mutation.log shows killed=12 alive=0",
                   "killed=12" in read_text("logs/mutation.log") and "alive=0" in read_text("logs/mutation.log")))
    c.append(Check("logs/clean-repro.log contains clean-repro: OK", "clean-repro: OK" in read_text("logs/clean-repro.log")))
    tl = read_text("logs/trial.log")
    ml = read_text("logs/milestones.log")
    c.append(Check("logs/trial.log shows empty/partial/full tiers & logs/milestones.log shows 5/5",
                   all(k in tl for k in ("empty", "partial", "full", "FAIL", "PASS")) and "5/5" in ml))
    c.append(Check("logs/legacy-tests.log shows 14 tests OK and logs/bench.log shows healthz status=200",
                   "14 tests" in read_text("logs/legacy-tests.log") and "OK" in read_text("logs/legacy-tests.log")
                   and "healthz status=200" in read_text("logs/bench.log")))
    rv = read_text("verifier/run_verifier.py")
    orc = read_text("verifier/oracle.py")
    c.append(Check("verifier harness is black-box: run_verifier.py/oracle.py never import target modules (records./emr_site)",
                   "import records" not in rv and "from records" not in rv and "import emr_site" not in rv
                   and "import records" not in orc and "from records" not in orc and "import emr_site" not in orc
                   and "oracle" in rv))
    c.append(Check("verifier runtime exercises repair_doses/repair_data + dynamic fixtures + throw-away DBs",
                   all(k in rv for k in ("repair_doses", "repair_data", "DROP DATABASE IF EXISTS %s WITH (FORCE)", "emr_v_"))
                   and "def pick_fixtures" in orc and "fx[\"patient\"]" in rv))
    mt_manifest = load_json("trial/model-trial/transcript-manifest.json") or {}
    mt_meta = load_json("trial/model-trial/session-meta.json") or {}
    mt_ver = load_json("trial/model-trial/verifier-report.json") or {}
    tr_ok = (exists("trial/model-trial/transcript.json") and exists("trial/model-trial/safety-scan.json")
             and exists("trial/model-trial/README.md") and exists("trial/model-trial/scan_transcript.py")
             and trans_sha_ok(ROOT, mt_manifest) and mt_meta.get("idle_outcome") == "succeeded"
             and len(mt_ver.get("checks", [])) == 56)
    c.append(Check("trial/model-trial: real independent model trial artifacts (transcript sha, metadata, 56-check verifier report, safety scan)",
                   tr_ok, f"session={mt_meta.get('session_id')} model={(mt_meta.get('model') or {}).get('providerID')} passed={(mt_ver.get('summary') or {}).get('passed')}"))
    return c


def trans_sha_ok(root, manifest):
    p = root / "trial/model-trial/transcript.json"
    if not p.is_file():
        return False
    exp = manifest.get("transcript_sha256_full")
    return bool(exp) and sha256_file(p) == exp


def check_provenance():
    c = []
    for f in ["README.md", "SOURCES.md", "THIRD-PARTY.md", "UNIQUENESS.md"]:
        c.append(Check(f"{f} present (>=400 chars)", exists(f) and len(read_text(f)) >= 400))
    lic = read_text("LICENSE")
    c.append(Check("LICENSE: MIT + explicit bilingual AI training / evaluation / rewrite permission",
                   "MIT" in lic and ("AI" in lic or "人工智能" in lic) and "训练" in lic and "评测" in lic and "改写" in lic and "training" in lic.lower() and "evaluation" in lic.lower()))
    src = read_text("SOURCES.md")
    c.append(Check("SOURCES.md: original + synthetic data + no real data / credentials / PII",
                   "合成" in src and "原创" in src and ("无真实" in src or "不含真实" in src) and "MIT" in src))
    for f in ["tools/check_package.py", "tools/make_manifest.py", "tools/mutate_tests.py", "tools/run_anti_cheat.py",
              "tools/run_trial.py", "tools/gen_records.py"]:
        c.append(Check(f"{f} present", exists(f)))
    for f in ["task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/test.sh"]:
        c.append(Check(f"{f} present", exists(f)))
    for f in ["milestones/milestones.md", "milestones/milestones.json", "trial/TRIAL.md", "trial/trial.json",
              "audit/ANTI_CHEAT.md", "audit/anti_cheat_checks.json", "records/timeline.json", "records/tokens.json",
              "records/timestamps.md", "records/tokens.md"]:
        c.append(Check(f"{f} present", exists(f)))
    cps = [f"milestones/checkpoints/checkpoint_m{i}.py" for i in range(1, 6)]
    c.append(Check("5 milestone checkpoint scripts present", all(exists(f) for f in cps)))
    c.append(Check("logs/check_package.log shows 4/4 parts present", "4/4 parts present" in read_text("logs/check_package.log")))
    ac = load_json("audit/anti_cheat_checks.json") or {}
    c.append(Check("audit/anti_cheat_checks.json all_pass=true with >=16 checks",
                   ac.get("all_pass") is True and ac.get("total", 0) >= 16 and ac.get("passed") == ac.get("total"),
                   f"passed={ac.get('passed')}/{ac.get('total')}"))
    c.append(Check("root .gitattributes enforces LF and exists", exists(".gitattributes") and "eol=lf" in read_text(".gitattributes")))
    return c


def manifest_check():
    mp = ROOT / MANIFEST_NAME
    if not mp.is_file():
        return False, "manifest: not present (run tools/make_manifest.py)", None
    files = package_files()
    exp = {rel.as_posix(): sha256_file(ROOT / rel) for rel in files}
    act = {}
    for ln in mp.read_text(encoding="utf-8").splitlines():
        if "  " in ln:
            h, rel = ln.split("  ", 1)
            act[rel] = h
    missing = sorted(set(exp) - set(act))
    extra = sorted(set(act) - set(exp))
    mism = sorted(k for k in set(exp) & set(act) if exp[k] != act[k])
    ok = not missing and not extra and not mism
    line = f"manifest: {'ok' if ok else 'MISMATCH'} ({len(files)} files, {len(missing)} missing, {len(extra)} extra, {len(mism)} mismatched)"
    if not ok:
        line += " :: " + "; ".join((missing + extra + mism)[:5])
    return ok, line, {"files": len(files), "missing": len(missing), "extra": len(extra), "mismatched": len(mism)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    parts = {}
    all_checks = []
    for key, fn, title in (("task", check_task, "1/4 task"), ("solution", check_solution, "2/4 solution"),
                           ("verification", check_verification, "3/4 verification"), ("provenance", check_provenance, "4/4 provenance")):
        checks = fn()
        ok = all(c.ok for c in checks)
        parts[key] = {"ok": ok, "checks": [c.as_dict() for c in checks]}
        passed = sum(1 for c in checks if c.ok)
        print(f"[{title}] {passed}/{len(checks)} checks {'OK' if ok else 'FAIL'}")
        for c in checks:
            if not c.ok:
                print(f"    - FAIL: {c.item}" + (f" :: {c.detail}" if c.detail else ""))
        all_checks.extend(checks)
    n_ok = sum(1 for p in parts.values() if p["ok"])
    print(f"{n_ok}/4 parts present")
    mok, mline, mstat = manifest_check()
    print(mline)
    report = {
        "package": "clawhunt-17774-b4-fault-recovery-emr",
        "policy": "b4-emr-fault-recovery-17774-v1",
        "parts": parts,
        "summary": {"parts_present": n_ok, "parts_total": 4, "checks_total": len(all_checks),
                    "checks_passed": sum(1 for c in all_checks if c.ok), "manifest": mstat},
    }
    if not args.no_write:
        (ROOT / REPORT_NAME).write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {REPORT_NAME}")
    ok_all = n_ok == 4 and (mok if (ROOT / MANIFEST_NAME).is_file() else True)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
