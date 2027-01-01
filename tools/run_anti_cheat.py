#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Anti-cheat audit for #17774 (16 checks). Recomputes evidence from the package itself and writes
audit/anti_cheat_checks.json. Usage: python tools/run_anti_cheat.py"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "audit" / "anti_cheat_checks.json"


def rd(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def sha(rel):
    p = ROOT / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def main():
    checks = []

    def add(cid, name, ok, evidence):
        checks.append({"id": cid, "check": name, "pass": bool(ok), "evidence": str(evidence)[:240]})

    rv = rd("verifier/run_verifier.py")
    orc = rd("verifier/oracle.py")
    add("A01", "verifier/oracle never import target modules",
        not re.search(r"(^|\n)\s*(import|from)\s+(records|emr_site)\b", rv + "\n" + orc), "static scan of verifier/*.py")
    add("A02", "verifier creates & drops throw-away databases per run",
        "CREATE DATABASE" in rv and "DROP DATABASE IF EXISTS %s WITH (FORCE)" in rv and "emr_v_" in rv and "emr_m_" in rv,
        "run_verifier.py setup()/teardown()/E09 migration DB")
    add("A03", "oracle recomputes expectations with independent SQL (no target view code)",
        "SELECT count(*) FROM records_patient" in orc and "ORDER BY admit_at DESC" in orc and "def exp_patients" in orc,
        "verifier/oracle.py")
    add("A04", "fixture ids picked dynamically from seeded data (no hard-coded ids)",
        "def pick_fixtures" in orc and "ORDER BY id LIMIT 1" in orc and 'fx["patient"]' in rv, "pick_fixtures() queries actual DB")
    add("A05", "verifier runs target's own migrate/seed/runserver in a temp copy (black-box)",
        "shutil.copytree" in rv and "manage.py" in rv and "scripts/seed.py" in rv and "runserver" in rv,
        "setup() copies target to temp dir")
    add("A06", "deterministic data generator with frozen initial==reference sha256",
        sha("task/initial/scripts/gen_data.py") == sha("solution/reference/scripts/gen_data.py")
        and "gen_data --check OK" in rd("logs/legacy-tests.log") + rd("logs/clean-repro.log"),
        "gen_data.py sha match + check log")
    add("A07", "legacy contract tests frozen: byte-identical initial vs reference, 14 tests",
        sha("task/initial/tests/legacy/test_contracts.py") == sha("solution/reference/tests/legacy/test_contracts.py")
        and rd("task/initial/tests/legacy/test_contracts.py").count("    def test_") == 14,
        "sha256 match, 14 def test_")
    st = json.loads(rd("verifier/starter-report.json") or "{}")
    add("A08", "starter (empty submission) fails verifier with designed 32 failures",
        (st.get("summary") or {}).get("overall") == "FAIL" and (st.get("summary") or {}).get("passed") == 24
        and (st.get("summary") or {}).get("failed") == 32, "verifier/starter-report.json 24/56 FAIL")
    dr = json.loads(rd("verifier/discrimination-report.json") or "{}")
    vs = dr.get("variants") or []
    alt = [v for v in vs if v.get("id") == "ALT" and v.get("passed") == 56 and v.get("failed") == 0]
    shorts = [v for v in vs if v.get("id") != "ALT" and v.get("failed", 0) >= 1 and v.get("ok")]
    add("A09", "discrimination: ALT 56/56 PASS, S1–S8 all FAIL with must_fail hits",
        len(vs) == 9 and len(alt) == 1 and len(shorts) == 8,
        f"variants={len(vs)} alt_ok={len(alt)} shorts_fail_ok={len(shorts)}")
    mr = json.loads(rd("verifier/mutation-report.json") or "{}")
    add("A10", "mutation testing: 12 logic mutants, all killed",
        mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0,
        f"total={mr.get('total')} killed={mr.get('killed')} alive={mr.get('alive')}")
    add("A11", "verifier only talks to localhost/own DB (no external network)",
        "127.0.0.1" in rv and not re.search(r"https?://(?!127\.0\.0\.1)", rv + orc),
        "URL scan: no external http(s) endpoints")
    blob = "\n".join(rd(f) for f in ("README.md", "task/TASK.md", "solution/DESIGN.md", "verifier/run_verifier.py",
                                     "verifier/oracle.py", "task/initial/scripts/gen_data.py"))
    secrets = re.findall(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)", blob)
    add("A12", "no credentials / private keys / tokens embedded in package sources", not secrets,
        f"pattern hits={len(secrets)}")
    add("A13", "dataset is synthetic: gen_data generates names/values deterministically (no real patient records)",
        "def gen_patients" in rd("task/initial/scripts/gen_data.py") and "SUR =" in rd("task/initial/scripts/gen_data.py")
        and "无真实" in rd("SOURCES.md"), "synthetic generator + SOURCES.md")
    rep = json.loads(rd("verifier/report.json") or "{}")
    ids = [c.get("id") for c in rep.get("checks", [])]
    add("A14", "reference report has exact 56 unique check ids, all ok",
        len(ids) == 56 and len(set(ids)) == 56 and all(c.get("ok") for c in rep.get("checks", []))
        and (rep.get("summary") or {}).get("passed") == 56, f"ids={len(ids)} unique={len(set(ids))}")
    mt_meta = json.loads(rd("trial/model-trial/session-meta.json") or "{}")
    mt_rep = json.loads(rd("trial/model-trial/verifier-report.json") or "{}")
    mt_manifest = json.loads(rd("trial/model-trial/transcript-manifest.json") or "{}")
    tr_sha = sha("trial/model-trial/transcript.json")
    add("A15", "real independent model trial recorded: transcript sha matches manifest, session succeeded, 56-check report present",
        tr_sha == mt_manifest.get("transcript_sha256_full") and mt_meta.get("idle_outcome") == "succeeded"
        and (mt_meta.get("model") or {}).get("providerID") == "opencode-go"
        and len(mt_rep.get("checks", [])) == 56,
        f"session={mt_meta.get('session_id')} sha_ok={tr_sha == mt_manifest.get('transcript_sha256_full')} "
        f"model={(mt_meta.get('model') or {}).get('providerID')}/{(mt_meta.get('model') or {}).get('id')} "
        f"passed={(mt_rep.get('summary') or {}).get('passed')}/56")
    sc = json.loads(rd("trial/model-trial/safety-scan.json") or "{}")
    add("A16", "model-trial anti-cheat scan clean (0 outside/forbidden/network/non-allowed imports; frozen files unchanged)",
        not sc.get("outside_path_access") and not sc.get("forbidden_hits") and not sc.get("network_hits")
        and sc.get("non_allowed_imports_count") == 0 and sc.get("legacy_unchanged") and sc.get("frozen_ok"),
        f"outside={len(sc.get('outside_path_access') or [])} forbidden={len(sc.get('forbidden_hits') or [])} "
        f"network={len(sc.get('network_hits') or [])} imports={sc.get('non_allowed_imports_count')} "
        f"legacy_ok={sc.get('legacy_unchanged')} frozen_ok={sc.get('frozen_ok')}")
    ok_n = sum(1 for c in checks if c["pass"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"task_id": "17774", "total": len(checks), "passed": ok_n,
                               "all_pass": ok_n == len(checks), "checks": checks},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for c in checks:
        print(("[PASS] " if c["pass"] else "[FAIL] ") + c["id"] + " " + c["check"] + " | " + c["evidence"])
    print("ANTI_CHEAT %d/%d %s" % (ok_n, len(checks), "OK" if ok_n == len(checks) else "FAILED"))
    return 0 if ok_n == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
