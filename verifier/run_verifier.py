#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent verifier for #17774 《EMR 故障诊断与恢复》 (56 checks in 6 groups).

Usage:
    python verifier/run_verifier.py --target solution/reference --out verifier/report.json
    python verifier/run_verifier.py --target task/initial       --out verifier/starter-report.json
Env:
    EMR_DB_HOST (127.0.0.1) EMR_DB_PORT (54329) EMR_DB_USER (postgres) EMR_DB_PASSWORD ('')
    EMR_VERIFY_SCALE = full (default: 25k/124,498/1,244,984) | small (debug/mutation: 2.5k/12,433/124,340)
The verifier never imports target code: it copies the target workspace to a temp dir, creates
throw-away PostgreSQL databases, runs `manage.py migrate`, `scripts/seed.py`, starts the target's
own `runserver`, and checks through HTTP, its own psycopg connection and PostgreSQL catalogs/EXPLAIN.
Groups (56): G 12 (data/API goldens), E 10 (indexes/plans/migrations), F 12 (faults/invariants/
repair commands), R 8 (HTTP contract), S 6 (legacy tests/generator/smoke), C 8 (concurrency/
corruption-and-repair at runtime).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

POLICY = "b4-emr-fault-recovery-17774-v1"
PY = sys.executable
JUNK = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")
GOLDENS = json.loads((HERE / "goldens.json").read_text(encoding="utf-8"))
EXPECTED_IDS = (
    [f"G{i:02d}" for i in range(1, 13)] + [f"E{i:02d}" for i in range(1, 11)] +
    [f"F{i:02d}" for i in range(1, 13)] + [f"R{i:02d}" for i in range(1, 9)] +
    [f"S{i:02d}" for i in range(1, 7)] + [f"C{i:02d}" for i in range(1, 9)]
)
SEQ_TABLES = ("records_patient", "records_bed", "records_encounter", "records_medicationorder")


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http(method, url, body=None, timeout=60):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        if isinstance(body, (bytes, str)):
            data = body.encode("utf-8") if isinstance(body, str) else body
        else:
            data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ms = (time.perf_counter() - t0) * 1000.0
            try:
                return r.status, json.loads(raw.decode("utf-8")), ms, r.headers.get("Content-Type", "")
            except Exception:
                return r.status, raw.decode("utf-8", "replace"), ms, r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raw = e.read()
        ms = (time.perf_counter() - t0) * 1000.0
        try:
            return e.code, json.loads(raw.decode("utf-8")), ms, e.headers.get("Content-Type", "")
        except Exception:
            return e.code, raw.decode("utf-8", "replace"), ms, e.headers.get("Content-Type", "")
    except Exception as e:
        return 0, {"transport_error": str(e)[:200]}, (time.perf_counter() - t0) * 1000.0, ""


def walk_plan(node, out):
    if isinstance(node, dict):
        if "Node Type" in node:
            out.append(node)
        for v in node.values():
            walk_plan(v, out)
    elif isinstance(node, list):
        for v in node:
            walk_plan(v, out)


def explain(cur, sql):
    cur.execute("EXPLAIN (FORMAT JSON) " + sql)
    plan = cur.fetchone()[0]
    if isinstance(plan, str):
        plan = json.loads(plan)
    nodes = []
    walk_plan(plan, nodes)
    return nodes


def has_seq_on(nodes, names):
    for n in nodes:
        if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in names:
            return n.get("Relation Name")
    return None


def uses_index(nodes):
    return any(("Index" in str(n.get("Node Type", "")) or n.get("Node Type") == "Bitmap Heap Scan") for n in nodes)


def parse_last_json(text):
    for line in reversed((text or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except Exception:
                pass
    return None


class Verifier:
    def __init__(self, target, scale="full"):
        self.target = Path(target).resolve()
        self.scale = scale
        self.host = os.environ.get("EMR_DB_HOST", "127.0.0.1")
        self.port = os.environ.get("EMR_DB_PORT", "54329")
        self.user = os.environ.get("EMR_DB_USER", "postgres")
        self.password = os.environ.get("EMR_DB_PASSWORD", "")
        tag = "%d_%d" % (os.getpid(), random.randint(1000, 9999))
        self.db = "emr_v_" + tag
        self.db2 = "emr_m_" + tag
        self.tmp = None
        self.ws = None
        self.proc = None
        self.base = None
        self.checks = []
        self.conn = None
        self.srv_log = None
        self.fx = {}
        self.seed_secs = None
        self.npatients = oracle.SCALE_COUNTS[scale][0]

    # ---------------- infrastructure ----------------
    def add(self, cid, group, title, ok, evidence=""):
        self.checks.append({"id": cid, "group": group, "title": title, "ok": bool(ok),
                            "evidence": str(evidence)[:340]})

    def env(self, dbname=None):
        e = dict(os.environ)
        e.pop("EMR_DEBUG", None)
        e.update({
            "PYTHONUTF8": "1", "EMR_DB_HOST": self.host, "EMR_DB_PORT": str(self.port),
            "EMR_DB_USER": self.user, "EMR_DB_PASSWORD": self.password,
            "EMR_DB_NAME": dbname or self.db,
            "EMR_SECRET_KEY": "verifier-only-secret-key-not-for-production-0123456789",
        })
        return e

    def run(self, args, cwd=None, timeout=300, env=None):
        return subprocess.run(args, cwd=str(cwd or self.ws), env=env or self.env(), capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)

    def mgmt(self, args, timeout=300, env=None):
        return self.run([PY, "-X", "utf8", "manage.py"] + args, timeout=timeout, env=env)

    def admin_conn(self):
        dsn = "host=%s port=%s user=%s dbname=postgres" % (self.host, self.port, self.user)
        if self.password:
            dsn += " password=" + self.password
        return psycopg.connect(dsn, autocommit=True, connect_timeout=8)

    def dsn(self, dbname=None):
        s = "host=%s port=%s user=%s dbname=%s options='-c timezone=UTC -c statement_timeout=15000'" % (
            self.host, self.port, self.user, dbname or self.db)
        if self.password:
            s += " password=" + self.password
        return s

    def drop_db(self, dbname):
        try:
            with self.admin_conn() as ac, ac.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % dbname)
        except Exception:
            pass

    def setup(self):
        with self.admin_conn() as ac, ac.cursor() as cur:
            cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db)
            cur.execute("CREATE DATABASE %s" % self.db)
        self.tmp = tempfile.mkdtemp(prefix="emr17774_v_")
        self.ws = os.path.join(self.tmp, "ws")
        shutil.copytree(str(self.target), self.ws, ignore=shutil.ignore_patterns(*JUNK))
        r = self.mgmt(["migrate", "--noinput"], timeout=420)
        if r.returncode != 0:
            raise RuntimeError("migrate failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-500:]))
        seed_cmd = [PY, "-X", "utf8", "scripts/seed.py"] + (["--scale", "small"] if self.scale == "small" else [])
        t0 = time.time()
        r = self.run(seed_cmd, timeout=1200)
        if r.returncode != 0:
            raise RuntimeError("seed failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-500:]))
        self.seed_secs = round(time.time() - t0, 1)
        port = free_port()
        self.base = "http://127.0.0.1:%d" % port
        self.srv_log = open(os.path.join(self.tmp, "server.log"), "wb")
        self.proc = subprocess.Popen(
            [PY, "-X", "utf8", "manage.py", "runserver", "127.0.0.1:%d" % port, "--noreload"],
            cwd=self.ws, env=self.env(), stdout=self.srv_log, stderr=subprocess.STDOUT)
        ok = False
        for _ in range(100):
            st, _, _, _ = http("GET", self.base + "/healthz", timeout=2)
            if st == 200:
                ok = True
                break
            time.sleep(0.4)
        if not ok:
            raise RuntimeError("runserver did not become ready")
        self.conn = psycopg.connect(self.dsn(), autocommit=True, connect_timeout=8)
        with self.conn.cursor() as cur:
            self.fx = oracle.pick_fixtures(cur)

    def teardown(self):
        try:
            if self.conn:
                self.conn.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        try:
            if self.srv_log:
                self.srv_log.close()
        except Exception:
            pass
        self.drop_db(self.db2)
        self.drop_db(self.db)
        if os.environ.get("EMR_VERIFY_KEEP"):
            return
        try:
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    # ---------------- helpers ----------------
    def getj(self, path):
        return http("GET", self.base + path)

    def postj(self, path, body):
        return http("POST", self.base + path, body)

    def cur(self):
        return self.conn.cursor()

    def is_err(self, resp, status, code):
        st, body = resp[0], resp[1]
        return st == status and isinstance(body, dict) and (body.get("error") or {}).get("code") == code

    def invariants(self, cur):
        queries = {
            "patients": """
                SELECT COUNT(*) FROM records_patient p
                WHERE p.encounter_count IS DISTINCT FROM (
                          SELECT COUNT(*) FROM records_encounter e WHERE e.patient_id = p.id)
                   OR p.active_encounter_id IS DISTINCT FROM (
                          SELECT e.id FROM records_encounter e
                          WHERE e.patient_id = p.id AND e.status = 'active'
                          ORDER BY e.id DESC LIMIT 1)
            """,
            "beds": """
                SELECT COUNT(*) FROM (
                    SELECT b.id FROM records_bed b
                    WHERE (b.status = 'occupied' AND (b.current_encounter_id IS NULL OR NOT EXISTS (
                              SELECT 1 FROM records_encounter e
                              WHERE e.id = b.current_encounter_id AND e.status = 'active' AND e.bed_id = b.id)))
                       OR (b.status = 'free' AND (b.current_encounter_id IS NOT NULL OR EXISTS (
                              SELECT 1 FROM records_encounter e
                              WHERE e.bed_id = b.id AND e.status = 'active')))
                ) x
            """,
            "encounters": """
                SELECT COUNT(*) FROM records_encounter
                WHERE (status = 'active' AND closed_at IS NOT NULL)
                   OR (status = 'discharged' AND closed_at IS NULL)
            """,
            "multi_active": """
                SELECT COUNT(*) FROM (
                    SELECT patient_id FROM records_encounter WHERE status = 'active'
                    GROUP BY patient_id HAVING COUNT(*) > 1
                ) x
            """,
        }
        out = {}
        for key, sql in queries.items():
            try:
                cur.execute(sql)
                out[key] = int(cur.fetchone()[0])
            except Exception:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
                out[key] = -1  # timeout/error => treat as violation, keep other checks running
        return out

    def dose_mismatches(self, cur):
        cur.execute("""
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE LEFT(drug_code, 3) = 'TAB'
                       AND (unit <> 'mg' OR dose IS DISTINCT FROM dose_mcg::numeric)),
                   COUNT(*) FILTER (WHERE LEFT(drug_code, 3) <> 'TAB'
                       AND (unit <> 'mg' OR dose IS DISTINCT FROM dose_mcg::numeric / 1000)),
                   COUNT(*) FILTER (WHERE unit <> 'mg' OR dose <= 0 OR dose_mcg <= 0)
            FROM records_medicationorder
        """)
        total, tab_bad, nontab_bad, domain_bad = cur.fetchone()
        return {"total": int(total), "tab_bad": int(tab_bad), "nontab_bad": int(nontab_bad),
                "domain_bad": int(domain_bad)}

    def sequence_status(self, cur):
        out = {}
        for table in SEQ_TABLES:
            cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", [table])
            row = cur.fetchone()
            seq = row[0] if row else None
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM " + table)
            mx = int(cur.fetchone()[0])
            if not seq:
                out[table] = {"seq": None, "max": mx, "next": None, "ok": False}
                continue
            cur.execute("SELECT last_value, is_called FROM " + seq)
            lv, called = cur.fetchone()
            nxt = int(lv) + 1 if called else int(lv)
            out[table] = {"seq": seq, "max": mx, "next": nxt, "ok": nxt > mx if mx > 0 else True}
        return out

    # ---------------- groups ----------------
    def group_G(self):
        fx = self.fx
        with self.cur() as cur:
            c = oracle.exp_counts(cur)
            exp = tuple(oracle.SCALE_COUNTS[self.scale])
            self.add("G01", "G", "Seeded counts exact (patients/encounters/medications/beds)",
                     c == exp, "counts=%s expected=%s" % (c, exp))
            dm = self.dose_mismatches(cur)
            self.add("G02", "G", "TAB* medication rows: dose == dose_mcg (mg) and unit == 'mg' (0 mismatches)",
                     dm["tab_bad"] == 0 and dm["total"] > 0, "tab_bad=%d total=%d" % (dm["tab_bad"], dm["total"]))
            self.add("G03", "G", "Non-TAB rows: dose == dose_mcg/1000 and unit == 'mg' (0 mismatches)",
                     dm["nontab_bad"] == 0 and dm["total"] > 0, "nontab_bad=%d" % dm["nontab_bad"])
            self.add("G04", "G", "Dose domain/unit invariant: all unit='mg', dose>0, dose_mcg>0",
                     dm["domain_bad"] == 0 and dm["total"] > 0, "domain_bad=%d" % dm["domain_bad"])

            st, body, _, _ = self.getj("/api/patients")
            exp_p = oracle.exp_patients(cur, page=1, page_size=20)
            self.add("G05", "G", "GET /api/patients page1 size20 matches independent SQL oracle",
                     st == 200 and body == exp_p,
                     "status=%s total=%s" % (st, exp_p["total"]))
            pid = fx["patient"]
            st, body, _, _ = self.getj("/api/patients/%d" % pid)
            exp_pd = {"patient": oracle.exp_patient(cur, pid)}
            self.add("G06", "G", "GET /api/patients/<id> patient detail matches oracle",
                     st == 200 and body == exp_pd, "pid=%d status=%s" % (pid, st))

            teid = fx["tab_encounter"]
            st, body, _, _ = self.getj("/api/encounters/%d" % teid)
            exp_det = oracle.exp_encounter_detail(cur, teid)
            self.add("G07", "G", "GET /api/encounters/<id> (TAB meds encounter) matches oracle incl. doses",
                     st == 200 and body == exp_det,
                     "eid=%d status=%s med_count=%s" % (teid, st, exp_det["med_count"]))
            st, body, _, _ = self.getj("/api/medications?encounter_id=%d&page=1&page_size=50" % teid)
            exp_meds = oracle.exp_medications(cur, teid, page=1, page_size=50)
            self.add("G08", "G", "GET /api/medications?encounter_id (TAB meds) matches oracle incl. doses",
                     st == 200 and body == exp_meds, "eid=%d total=%s" % (teid, exp_meds["total"]))
            st, body, _, _ = self.getj("/api/patients/%d/encounters" % pid)
            exp_enc = oracle.exp_patient_encounters(cur, pid)
            self.add("G09", "G", "GET /api/patients/<id>/encounters matches oracle (order + total)",
                     st == 200 and body == exp_enc, "pid=%d total=%s" % (pid, exp_enc["total"]))

            aeid = fx["active_encounter"]
            st1, b1, _, _ = self.postj("/api/encounters/%d/medications" % aeid,
                                       {"drug_code": "TAB-VERIFY", "dose_mcg": 500})
            st2, b2, _, _ = self.postj("/api/encounters/%d/medications" % aeid,
                                       {"drug_code": "INJ-VERIFY", "dose_mcg": 250000})
            ok10 = (st1 == 201 and st2 == 201)
            mid1 = mid2 = None
            if ok10:
                m1 = (b1 or {}).get("medication") or {}
                m2 = (b2 or {}).get("medication") or {}
                mid1, mid2 = m1.get("id"), m2.get("id")
                with self.cur() as c2:
                    exp1 = oracle.exp_medication(c2, mid1)
                    exp2 = oracle.exp_medication(c2, mid2)
                ok10 = (m1 == exp1 and m2 == exp2 and m1.get("dose") == 500.0 and m1.get("unit") == "mg"
                        and m2.get("dose") == 250.0 and m2.get("unit") == "mg")
            self.add("G10", "G", "POST medication: TAB* 500 -> 500mg; INJ 250000 -> 250mg; persisted",
                     ok10, "statuses=%s/%s mid=%s/%s" % (st1, st2, mid1, mid2))

            pmid = fx["pending_medication"]
            st, body, _, _ = self.postj("/api/medications/%d/administer" % pmid, {})
            with self.cur() as c2:
                exp_m = oracle.exp_medication(c2, pmid)
            ok11 = (st == 200 and isinstance(body, dict) and body.get("medication") == exp_m
                    and exp_m["status"] == "administered" and exp_m["administered_at"] is not None)
            self.add("G11", "G", "POST /api/medications/<id>/administer pending -> administered matches oracle",
                     ok11, "mid=%s status=%s" % (pmid, st))

            st, body, _, _ = self.getj("/api/encounters/%d" % aeid)
            with self.cur() as c2:
                exp_ae = oracle.exp_encounter_detail(c2, aeid)
            ok12 = (st == 200 and body == exp_ae and isinstance(body, dict) and
                    any(m.get("drug_code") == "TAB-VERIFY" and m.get("dose") == 500.0 for m in body.get("medications", [])))
            self.add("G12", "G", "GET encounter detail after new TAB/INJ orders matches oracle",
                     ok12, "eid=%s status=%s" % (aeid, st))

    def _has_index(self, cur, table, column):
        cur.execute("""
            SELECT EXISTS (
                SELECT 1 FROM pg_index i
                JOIN pg_class t ON t.oid = i.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0]
                WHERE t.relname = %s AND n.nspname = 'public' AND a.attname = %s AND i.indisvalid
            )
        """, [table, column])
        return bool(cur.fetchone()[0])

    def group_E(self):
        fx = self.fx
        pid = fx["patient"]
        teid = fx["tab_encounter"]
        with self.cur() as cur:
            idx1 = self._has_index(cur, "records_encounter", "patient_id")
            idx2 = self._has_index(cur, "records_encounter", "bed_id")
            idx3 = self._has_index(cur, "records_medicationorder", "encounter_id")
            self.add("E01", "E", "Catalog: valid index with leading column records_encounter(patient_id)",
                     idx1, "found=%s" % idx1)
            self.add("E02", "E", "Catalog: valid index with leading column records_encounter(bed_id)",
                     idx2, "found=%s" % idx2)
            self.add("E03", "E", "Catalog: valid index with leading column records_medicationorder(encounter_id)",
                     idx3, "found=%s" % idx3)

            n = explain(cur, "SELECT id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note "
                             "FROM records_encounter WHERE patient_id = %d ORDER BY admit_at DESC, id DESC LIMIT 200" % pid)
            seq = has_seq_on(n, {"records_encounter"})
            self.add("E04", "E", "EXPLAIN encounters by patient_id: index used, no Seq Scan on records_encounter",
                     seq is None and uses_index(n), "seq_on=%s index=%s" % (seq, uses_index(n)))

            n = explain(cur, "SELECT id, encounter_id, drug_code, dose_mcg, dose, unit, ordered_at, administered_at, status "
                             "FROM records_medicationorder WHERE encounter_id = %d ORDER BY ordered_at DESC, id DESC LIMIT 20" % teid)
            seq = has_seq_on(n, {"records_medicationorder"})
            self.add("E05", "E", "EXPLAIN medications by encounter_id: index used, no Seq Scan",
                     seq is None and uses_index(n), "seq_on=%s index=%s" % (seq, uses_index(n)))

            n = explain(cur, "SELECT id, mrn, name FROM records_patient WHERE id = %d" % pid)
            self.add("E06", "E", "EXPLAIN patient by primary key uses index (sanity)",
                     has_seq_on(n, {"records_patient"}) is None and uses_index(n), "index=%s" % uses_index(n))
            pmid = fx["pending_medication"]
            n = explain(cur, "SELECT id, encounter_id, dose FROM records_medicationorder WHERE id = %d" % pmid)
            self.add("E07", "E", "EXPLAIN medication by primary key uses index (sanity)",
                     has_seq_on(n, {"records_medicationorder"}) is None and uses_index(n), "index=%s" % uses_index(n))

            r = self.mgmt(["makemigrations", "--check", "--dry-run"], timeout=180)
            self.add("E08", "E", "Django model state matches migrations (`makemigrations --check --dry-run` rc=0)",
                     r.returncode == 0, "rc=%s out=%s" % (r.returncode, (r.stdout or r.stderr or "").strip().splitlines()[-1][:120] if (r.stdout or r.stderr or "").strip() else ""))

        # E09: migration path on an isolated DB: 0001 -> raw legacy rows -> full migrate
        ok9 = False
        ev9 = ""
        try:
            with self.admin_conn() as ac, ac.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db2)
                cur.execute("CREATE DATABASE %s" % self.db2)
            env2 = self.env(self.db2)
            r = self.mgmt(["migrate", "records", "0001", "--noinput"], timeout=180, env=env2)
            if r.returncode != 0:
                raise RuntimeError("migrate 0001 rc=%s %s" % (r.returncode, (r.stderr or r.stdout)[-200:]))
            with psycopg.connect(self.dsn(self.db2), autocommit=True) as c2, c2.cursor() as cur:
                cur.execute("INSERT INTO records_patient (id, mrn, name, gender, birth_date, encounter_count, active_encounter_id, created_at) "
                            "VALUES (1, 'MRN-MIG', '迁移测试', 'M', '1980-01-01', 1, 1, '2026-01-01 00:00:00')")
                cur.execute("INSERT INTO records_bed (id, code, room, status, current_encounter_id) "
                            "VALUES (1, 'BEDMIG', 'T1', 'occupied', 1)")
                cur.execute("INSERT INTO records_encounter (id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note) "
                            "VALUES (1, 1, 1, '2026-01-01 00:00:00', 'active', NULL, '内科', 1, '')")
                cur.execute("INSERT INTO records_medicationorder (id, encounter_id, drug_code, dose_mcg, dose, unit, ordered_at, administered_at, status) VALUES "
                            "(1, 1, 'TAB-TEST', 500, 0, 'mcg', '2026-01-01 01:00:00', NULL, 'pending'),"
                            "(2, 1, 'INJ-TEST', 250000, 0, 'mcg', '2026-01-01 01:00:00', NULL, 'pending')")
            r = self.mgmt(["migrate", "--noinput"], timeout=300, env=env2)
            if r.returncode != 0:
                raise RuntimeError("full migrate rc=%s %s" % (r.returncode, (r.stderr or r.stdout)[-200:]))
            with psycopg.connect(self.dsn(self.db2), autocommit=True) as c2, c2.cursor() as cur:
                cur.execute("SELECT id, dose::text, unit FROM records_medicationorder ORDER BY id")
                rows = cur.fetchall()
            ok9 = (len(rows) == 2 and abs(float(rows[0][1]) - 500.0) < 1e-9 and rows[0][2] == "mg"
                   and abs(float(rows[1][1]) - 250.0) < 1e-9 and rows[1][2] == "mg")
            ev9 = "rows=%s" % (rows,)
        except Exception as e:
            ev9 = "exception: %s" % str(e)[:200]
        finally:
            self.drop_db(self.db2)
        self.add("E09", "E", "Migration path repairs legacy rows: 0001 + raw TAB/INJ rows + migrate -> 500mg/250mg", ok9, ev9)

        self.add("E10", "E", "All three FK indexes present & valid (summary)",
                 idx1 and idx2 and idx3, "patient=%s bed=%s encounter=%s" % (idx1, idx2, idx3))

    def group_F(self):
        fx = self.fx
        # F01 register patient (sequence F1)
        with self.cur() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_patient")
            max_p_before = int(cur.fetchone()[0])
        mrn = "MRN-VERIFY-F01-%d" % os.getpid()
        st, body, _, _ = self.postj("/api/patients", {"mrn": mrn, "name": "验证患者", "gender": "M", "birth_date": "1990-01-02"})
        new_pid = (body.get("patient") or {}).get("id") if isinstance(body, dict) else None
        ok1 = st == 201 and isinstance(new_pid, int) and new_pid > max_p_before
        if ok1:
            with self.cur() as cur:
                exp_p = oracle.exp_patient(cur, new_pid)
            ok1 = (body.get("patient") == exp_p and exp_p["mrn"] == mrn)
        self.add("F01", "F", "POST /api/patients works after seed (sequence advanced; 201, id > max seeded, persisted)",
                 ok1, "status=%s id=%s max_before=%s" % (st, new_pid, max_p_before))

        # F02 create encounter (sequence F1 + lock flow)
        with self.cur() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_encounter")
            max_e_before = int(cur.fetchone()[0])
        target_pid = new_pid if isinstance(new_pid, int) else fx["patient"]
        st, body, _, _ = self.postj("/api/encounters", {"patient_id": target_pid, "bed_id": None,
                                                        "department": "验证科", "doctor_id": 1})
        new_eid = (body.get("encounter") or {}).get("id") if isinstance(body, dict) else None
        ok2 = st == 201 and isinstance(new_eid, int) and new_eid > max_e_before
        if ok2:
            with self.cur() as cur:
                cur.execute("SELECT " + oracle.ENCOUNTER_COLS + " FROM records_encounter WHERE id = %s", [new_eid])
                row = cur.fetchone()
            ok2 = row is not None and int(row[1]) == int(target_pid) and row[4] == "active"
        self.add("F02", "F", "POST /api/encounters works after seed (201, id > max seeded, active row persisted)",
                 ok2, "status=%s id=%s max_before=%s patient=%s" % (st, new_eid, max_e_before, target_pid))

        # F03 create medication order (medication sequence F1; non-TAB dose)
        aeid = fx["active_encounter"]
        with self.cur() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_medicationorder")
            max_m_before = int(cur.fetchone()[0])
        st, body, _, _ = self.postj("/api/encounters/%d/medications" % aeid,
                                    {"drug_code": "INJ-SEQTEST", "dose_mcg": 1000})
        new_mid = (body.get("medication") or {}).get("id") if isinstance(body, dict) else None
        ok3 = st == 201 and isinstance(new_mid, int) and new_mid > max_m_before
        if ok3:
            with self.cur() as cur:
                exp_m = oracle.exp_medication(cur, new_mid)
            ok3 = exp_m is not None and exp_m["drug_code"] == "INJ-SEQTEST" and exp_m["dose"] == 1.0
        self.add("F03", "F", "POST medication order works after seed (201, id > max seeded, correct dose persisted)",
                 ok3, "status=%s id=%s max_before=%s" % (st, new_mid, max_m_before))

        with self.cur() as cur:
            inv = self.invariants(cur)
        self.add("F04", "F", "Patient consistency invariant: encounter_count & active_encounter_id exact (0 violations)",
                 inv["patients"] == 0, "violations=%d" % inv["patients"])
        self.add("F05", "F", "Bed state invariant: status/current_encounter_id consistent with active encounters (0 violations)",
                 inv["beds"] == 0, "violations=%d" % inv["beds"])
        self.add("F06", "F", "Encounter close invariant: active=>closed_at NULL, discharged=>closed_at NOT NULL (0 violations)",
                 inv["encounters"] == 0, "violations=%d" % inv["encounters"])
        self.add("F07", "F", "At most one active encounter per patient (0 violations)",
                 inv["multi_active"] == 0, "violations=%d" % inv["multi_active"])

        st, body, ms, _ = self.getj("/api/ops/audit")
        ok8 = False
        det8 = "status=%s ms=%.0f" % (st, ms)
        if st == 200 and isinstance(body, dict):
            checks = body.get("checks") or {}
            want = ("patient_counters", "bed_states", "encounter_close", "multi_active")
            ok8 = (body.get("ok") is True and all(k in checks and checks[k].get("violations") == 0 for k in want)
                   and isinstance(body.get("medication_stats"), list) and len(body.get("medication_stats")) > 0
                   and isinstance(body.get("computed_ms"), int))
            det8 += " ok=%s checks=%s" % (body.get("ok"), {k: checks.get(k, {}).get("violations") for k in want})
        self.add("F08", "F", "GET /api/ops/audit returns 200 ok=true with all 4 invariants 0 (no statement_timeout 500)",
                 ok8, det8)

        st, body, _, ct = self.getj("/api/ops/boom")
        raw = json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else str(body)
        leak = ("Traceback" in raw or "Exception Value" in raw or "DEBUG = True" in raw)
        ok9 = (st == 500 and isinstance(body, dict) and (body.get("error") or {}).get("code") == "server_error"
               and "application/json" in (ct or "") and not leak)
        self.add("F09", "F", "ops/boom returns JSON 500 error envelope without DEBUG/HTML traceback (DEBUG off)",
                 ok9, "status=%s ct=%s leak=%s" % (st, (ct or "")[:40], leak))

        r = self.mgmt(["repair_doses", "--check"], timeout=180)
        j = parse_last_json(r.stdout)
        ok10 = r.returncode == 0 and isinstance(j, dict) and j.get("ok") is True and j.get("mismatched") == 0
        self.add("F10", "F", "`manage.py repair_doses --check` on clean rebuilt DB: rc=0, ok=true, mismatched=0",
                 ok10, "rc=%s json=%s" % (r.returncode, j))
        r = self.mgmt(["repair_data", "--check"], timeout=240)
        j = parse_last_json(r.stdout)
        ok11 = (r.returncode == 0 and isinstance(j, dict) and j.get("ok") is True
                and all(j.get(k) == 0 for k in ("patients", "beds", "encounters", "sequences")))
        self.add("F11", "F", "`manage.py repair_data --check` on clean rebuilt DB: rc=0, ok=true, all counts 0",
                 ok11, "rc=%s json=%s" % (r.returncode, j))
        r = self.mgmt(["help"], timeout=120)
        help_out = (r.stdout or "") + (r.stderr or "")
        ok12 = r.returncode == 0 and "repair_doses" in help_out and "repair_data" in help_out
        self.add("F12", "F", "Management commands repair_doses & repair_data registered (`manage.py help`)",
                 ok12, "rc=%s found_doses=%s found_data=%s" % (r.returncode, "repair_doses" in help_out, "repair_data" in help_out))

    def group_R(self):
        fx = self.fx
        pid = fx["patient"]
        aeid = fx["active_encounter"]
        deid = fx["discharged_encounter"]
        # R01
        st, b, _, _ = self.getj("/healthz")
        st2, b2, _, _ = self.getj("/api/nope")
        ok = st == 200 and b == {"status": "ok"} and st2 == 404 and isinstance(b2, dict) and (b2.get("error") or {}).get("code") == "not_found"
        self.add("R01", "R", "healthz == {status:ok}; unknown route -> 404 JSON error.code=not_found", ok,
                 "healthz=%s nope=%s/%s" % (st, st2, (b2.get("error") or {}).get("code") if isinstance(b2, dict) else "?"))
        # R02
        bad = []
        for q in ("/api/patients?page=0", "/api/patients?page=abc", "/api/patients?page_size=0",
                  "/api/patients?page_size=101", "/api/patients?page_size=x"):
            resp = self.getj(q)
            if not self.is_err(resp, 400, "invalid_parameter"):
                bad.append("%s->%s" % (q, resp[0]))
        r_big = self.getj("/api/patients?page=99999&page_size=20")
        r_100 = self.getj("/api/patients?page=1&page_size=100")
        ok = (not bad and r_big[0] == 200 and isinstance(r_big[1], dict) and r_big[1].get("items") == []
              and isinstance(r_big[1].get("total"), int) and r_big[1]["total"] > 0
              and r_100[0] == 200 and len(r_100[1].get("items", [])) <= 100
              and self.getj("/api/patients")[1].get("page_size") == 20)
        self.add("R02", "R", "Patients pagination: invalid 400s, beyond-last -> [], page_size=100 ok, default 20",
                 ok, "bad=%s big=%s" % (bad[:3], r_big[0]))
        # R03
        cases = [self.getj("/api/patients/99999999"), self.getj("/api/encounters/99999999"),
                 self.getj("/api/patients/99999999/encounters"),
                 self.postj("/api/medications/99999999/administer", {}),
                 self.getj("/api/encounters/99999999/medications")]
        ok = all(self.is_err(r, 404, "not_found") for r in cases)
        self.add("R03", "R", "Missing resources -> 404 not_found (patient/encounter/medication endpoints)",
                 ok, "statuses=%s" % [r[0] for r in cases])
        # R04
        bad = []
        for body, path in [(b"{not json", "/api/patients"), ({}, "/api/patients"),
                           ({"mrn": "X1", "name": "x", "gender": "X", "birth_date": "1990-01-01"}, "/api/patients"),
                           ({"mrn": "X1", "name": "x", "gender": "M", "birth_date": "1990-13-40"}, "/api/patients")]:
            resp = http("POST", self.base + path, body)
            if not self.is_err(resp, 400, "invalid_parameter"):
                bad.append(str(resp[0]))
        d1 = http("DELETE", self.base + "/api/patients")
        d2 = http("POST", self.base + "/healthz", {})
        ok = (not bad and self.is_err(d1, 405, "method_not_allowed") and self.is_err(d2, 405, "method_not_allowed"))
        self.add("R04", "R", "POST /api/patients validation 400 + method 405 (DELETE /api/patients, POST /healthz)",
                 ok, "bad=%s del=%s health=%s" % (bad, d1[0], d2[0]))
        # R05
        bad = []
        for body in ({}, {"patient_id": pid, "department": "内科"},
                     {"patient_id": pid, "bed_id": 0, "department": "内科", "doctor_id": 1},
                     {"patient_id": 99999999, "department": "内科", "doctor_id": 1},
                     {"patient_id": pid, "bed_id": 99999999, "department": "内科", "doctor_id": 1}):
            resp = self.postj("/api/encounters", body)
            if not (self.is_err(resp, 400, "invalid_parameter") or self.is_err(resp, 404, "not_found")):
                bad.append(str(resp[0]))
        g = http("GET", self.base + "/api/encounters")
        ok = (not bad and self.is_err(g, 405, "method_not_allowed"))
        self.add("R05", "R", "POST /api/encounters validation (400/404: missing/bad bed/unknown patient) + GET 405",
                 ok, "bad=%s get=%s" % (bad, g[0]))
        # R06
        bad = []
        r = self.getj("/api/medications")
        if not self.is_err(r, 400, "invalid_parameter"):
            bad.append("no-enc=%s" % r[0])
        r = self.getj("/api/medications?encounter_id=abc")
        if not self.is_err(r, 400, "invalid_parameter"):
            bad.append("enc-abc=%s" % r[0])
        r = self.postj("/api/encounters/%d/medications" % deid, {"drug_code": "TAB-X", "dose_mcg": 10})
        if not self.is_err(r, 400, "encounter_closed"):
            bad.append("closed=%s" % r[0])
        for body in ({"drug_code": "TAB-X", "dose_mcg": 0}, {"drug_code": "TAB-X", "dose_mcg": -5},
                     {"drug_code": "TAB-X", "dose_mcg": "x"}, {"drug_code": "X" * 25, "dose_mcg": 10}):
            r = self.postj("/api/encounters/%d/medications" % aeid, body)
            if not self.is_err(r, 400, "invalid_parameter"):
                bad.append("dose=%s" % r[0])
        r = self.getj("/api/encounters/%d/medications" % deid)
        ok = not bad and r[0] == 200 and isinstance(r[1], dict) and isinstance(r[1].get("items"), list)
        self.add("R06", "R", "Medication validation: missing encounter 400, closed encounter 400, bad dose/code 400",
                 ok, "bad=%s" % bad[:4])
        # R07
        e400 = self.getj("/api/patients?page=0")
        e404 = self.getj("/api/patients/99999999")
        e405 = http("DELETE", self.base + "/api/patients")

        def env_ok(r, status, code):
            st, b, _, ct = r
            return (st == status and isinstance(b, dict) and set((b.get("error") or {}).keys()) == {"code", "message"}
                    and (b.get("error") or {}).get("code") == code and "application/json" in (ct or ""))
        ok = env_ok(e400, 400, "invalid_parameter") and env_ok(e404, 404, "not_found") and env_ok(e405, 405, "method_not_allowed")
        self.add("R07", "R", "Error envelope {error:{code,message}} + application/json for 400/404/405",
                 ok, "e400=%s e404=%s e405=%s" % (e400[0], e404[0], e405[0]))
        # R08
        with self.cur() as cur:
            exp_p2 = oracle.exp_patients(cur, page=2, page_size=5)
            exp_m_ids = [x["id"] for x in oracle.exp_medications(cur, fx["tab_encounter"], page=2, page_size=2)["items"]]
        a = self.getj("/api/patients?page=2&page_size=5")
        b = self.getj("/api/medications?encounter_id=%d&page=2&page_size=2" % fx["tab_encounter"])
        ok = (a[0] == 200 and a[1] == exp_p2 and b[0] == 200 and isinstance(b[1], dict)
              and [x.get("id") for x in b[1].get("items", [])] == exp_m_ids)
        self.add("R08", "R", "Pagination/order: patients page2 size5 exact; medications page2 size2 ids order",
                 ok, "patients=%s meds_ids=%s" % (a[0], exp_m_ids))

    def group_S(self):
        r = self.mgmt(["check"], timeout=120)
        self.add("S01", "S", "`manage.py check` passes (rc=0)", r.returncode == 0,
                 "rc=%s" % r.returncode)
        r = self.mgmt(["test", "tests.legacy", "-v", "1"], timeout=300)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0 and "Ran 14 tests" in out and "\nOK" in out
        self.add("S02", "S", "14 legacy contract tests pass (`manage.py test tests.legacy`)",
                 ok, "rc=%s %s" % (r.returncode, [l for l in out.splitlines() if "Ran " in l or l.strip() in ("OK",) or "FAILED" in l][-2:]))
        r = self.run([PY, "-X", "utf8", "scripts/gen_data.py", "--check"], timeout=240)
        ok = r.returncode == 0 and "gen_data --check OK" in (r.stdout or "")
        self.add("S03", "S", "Deterministic generator self-check `scripts/gen_data.py --check` passes",
                 ok, "rc=%s" % r.returncode)
        r = self.run([PY, "-X", "utf8", "scripts/bench.py", "--base", self.base, "--samples", "1"], timeout=180)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0 and "healthz status=200" in out and "patients list" in out
        self.add("S04", "S", "Bundled stdlib bench probe `scripts/bench.py` runs against live server",
                 ok, "rc=%s" % r.returncode)
        frozen = GOLDENS["frozen_sha256"]
        shas = {}
        ok = True
        for rel, exp in frozen.items():
            p = Path(self.ws) / rel
            shas[rel] = sha256_file(p) if p.is_file() else "missing"
            if shas[rel] != exp:
                ok = False
        tc = Path(self.ws) / "tests/legacy/test_contracts.py"
        cnt = tc.read_text(encoding="utf-8", errors="replace").count("    def test_") if tc.is_file() else 0
        ok = ok and cnt == GOLDENS["legacy_test_count"]
        self.add("S05", "S", "Frozen files byte-identical to initial: 14 legacy tests + scripts/gen_data.py (sha256)",
                 ok, "tests_count=%d shas_match=%s" % (cnt, all(shas.get(k) == v for k, v in frozen.items())))
        r = self.mgmt(["migrate", "--check"], timeout=180)
        self.add("S06", "S", "No unapplied migrations (`manage.py migrate --check` rc=0)",
                 r.returncode == 0, "rc=%s" % r.returncode)

    def _drop_user_check_constraints(self):
        with self.cur() as cur:
            cur.execute("""
                SELECT conrelid::regclass::text, conname FROM pg_constraint
                WHERE contype = 'c' AND connamespace = 'public'::regnamespace
                  AND conrelid::regclass::text IN
                      ('records_patient','records_bed','records_encounter','records_medicationorder')
            """)
            rows = cur.fetchall()
        with self.cur() as cur:
            for table, name in rows:
                t = table.replace('"', '""')
                n = name.replace('"', '""')
                try:
                    cur.execute('ALTER TABLE "%s" DROP CONSTRAINT "%s"' % (t, n))
                except Exception:
                    pass

    def group_C(self):
        fx = self.fx
        npat = self.npatients
        # C01 deadlock/concurrency storm: 8 workers x 6 admit+discharge pairs
        errors = []

        def worker(wid):
            errs = 0
            for k in range(6):
                b = (wid + k) % 8 + 1
                pid = ((b * 7919) % npat) + 1
                st, body, _, _ = self.postj("/api/encounters", {
                    "patient_id": pid, "bed_id": b, "department": "急诊科", "doctor_id": 1})
                if st != 201 or not isinstance(body, dict):
                    errs += 1
                    errors.append("admit:%s" % st)
                    continue
                eid = (body.get("encounter") or {}).get("id")
                if not isinstance(eid, int):
                    errs += 1
                    errors.append("admit-noid")
                    continue
                st2, body2, _, _ = self.postj("/api/encounters/%d/discharge" % eid, {})
                if st2 != 200:
                    errs += 1
                    errors.append("discharge:%s" % st2)
            return errs

        with ThreadPoolExecutor(max_workers=8) as ex:
            err_counts = list(ex.map(worker, range(8)))
        with self.cur() as cur:
            inv = self.invariants(cur)
        total_err = sum(err_counts)
        ok = total_err == 0 and all(v == 0 for v in inv.values())
        self.add("C01", "C", "Concurrent admit/discharge storm (8 workers x 6 pairs): all 201/200, invariants clean",
                 ok, "errors=%d sample=%s invariants=%s" % (total_err, errors[:4], inv))

        st, body, ms, _ = self.getj("/api/ops/audit")
        ok = (st == 200 and isinstance(body, dict) and body.get("ok") is True
              and all((body.get("checks") or {}).get(k, {}).get("violations") == 0
                      for k in ("patient_counters", "bed_states", "encounter_close", "multi_active")))
        self.add("C02", "C", "Post-storm GET /api/ops/audit: 200 ok=true all invariants 0",
                 ok, "status=%s ms=%.0f ok=%s" % (st, ms, body.get("ok") if isinstance(body, dict) else "?"))

        # Drop candidate CHECK constraints in this throw-away DB so we can simulate legacy dirty rows.
        self._drop_user_check_constraints()

        # C03 corrupt doses to simulate legacy wrong conversion, then --check must detect
        with self.cur() as cur:
            cur.execute("""
                UPDATE records_medicationorder SET dose = dose_mcg::numeric / 1000, unit = 'mg'
                WHERE id IN (SELECT id FROM records_medicationorder WHERE LEFT(drug_code, 3) = 'TAB'
                             ORDER BY id LIMIT 300)
            """)
            c_tab = cur.rowcount
            cur.execute("""
                UPDATE records_medicationorder SET dose = dose_mcg::numeric, unit = 'mcg'
                WHERE id IN (SELECT id FROM records_medicationorder WHERE LEFT(drug_code, 3) <> 'TAB'
                             ORDER BY id LIMIT 200)
            """)
            c_non = cur.rowcount
            corrupted = int(c_tab) + int(c_non)
        r = self.mgmt(["repair_doses", "--check"], timeout=240)
        j = parse_last_json(r.stdout)
        ok = (r.returncode != 0 and isinstance(j, dict) and j.get("ok") is False
              and isinstance(j.get("mismatched"), int) and j["mismatched"] >= corrupted and corrupted >= 500)
        self.add("C03", "C", "Simulated legacy dose corruption: repair_doses --check detects (rc!=0, mismatched>=500)",
                 ok, "corrupted=%d rc=%s json=%s" % (corrupted, r.returncode, j))

        # C04 repair fixes all
        r = self.mgmt(["repair_doses"], timeout=300)
        j = parse_last_json(r.stdout)
        with self.cur() as cur:
            dm = self.dose_mismatches(cur)
        ok = (r.returncode == 0 and isinstance(j, dict) and j.get("ok") is True
              and isinstance(j.get("fixed"), int) and j["fixed"] >= corrupted and j.get("remaining") == 0
              and dm["tab_bad"] == 0 and dm["nontab_bad"] == 0 and dm["domain_bad"] == 0)
        self.add("C04", "C", "repair_doses fixes all corrupted rows (fixed>=500, remaining=0, SQL mismatches=0)",
                 ok, "rc=%s json=%s mismatches=%s" % (r.returncode, j, dm))

        # C05 idempotent + API reflects repair
        r2 = self.mgmt(["repair_doses"], timeout=240)
        j2 = parse_last_json(r2.stdout)
        r3 = self.mgmt(["repair_doses", "--check"], timeout=240)
        j3 = parse_last_json(r3.stdout)
        teid = fx["tab_encounter"]
        with self.cur() as cur:
            exp_det = oracle.exp_encounter_detail(cur, teid)
        st, body, _, _ = self.getj("/api/encounters/%d" % teid)
        ok = (r2.returncode == 0 and isinstance(j2, dict) and j2.get("fixed") == 0 and j2.get("remaining") == 0
              and r3.returncode == 0 and isinstance(j3, dict) and j3.get("ok") is True and j3.get("mismatched") == 0
              and st == 200 and body == exp_det)
        self.add("C05", "C", "repair_doses second run fixed=0, --check clean; API encounter detail matches oracle",
                 ok, "second=%s check=%s api=%s" % (j2, j3, body == exp_det))

        # C06 corrupt consistency + sequences, --check detects, repair fixes
        with self.cur() as cur:
            cur.execute("UPDATE records_patient SET encounter_count = encounter_count + 1 "
                        "WHERE id IN (SELECT id FROM records_patient ORDER BY id LIMIT 25)")
            p_corrupt = cur.rowcount
            cur.execute("""
                UPDATE records_bed
                SET status = CASE WHEN status = 'occupied' THEN 'free' ELSE 'occupied' END,
                    current_encounter_id = CASE WHEN current_encounter_id IS NULL THEN 999999 ELSE NULL END
                WHERE id IN (SELECT id FROM records_bed ORDER BY id LIMIT 10)
            """)
            b_corrupt = cur.rowcount
            cur.execute("UPDATE records_encounter SET closed_at = NULL "
                        "WHERE id IN (SELECT id FROM records_encounter WHERE status = 'discharged' "
                        "AND closed_at IS NOT NULL ORDER BY id LIMIT 5)")
            e_corrupt = cur.rowcount
            seqs_corrupted = 0
            for table in ("records_patient", "records_encounter", "records_medicationorder"):
                cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", [table])
                seq = cur.fetchone()[0]
                cur.execute("SELECT setval(%s, 1, false)", [seq])
                seqs_corrupted += 1
        r = self.mgmt(["repair_data", "--check"], timeout=300)
        j = parse_last_json(r.stdout)
        ok = (r.returncode != 0 and isinstance(j, dict) and j.get("ok") is False
              and (j.get("patients") or 0) >= p_corrupt and (j.get("beds") or 0) >= b_corrupt
              and (j.get("encounters") or 0) >= e_corrupt and (j.get("sequences") or 0) >= seqs_corrupted)
        self.add("C06", "C", "Simulated legacy consistency+sequence corruption: repair_data --check detects all",
                 ok, "corrupted p/b/e/s=%d/%d/%d/%d rc=%s json=%s" % (p_corrupt, b_corrupt, e_corrupt, seqs_corrupted, r.returncode, j))

        r = self.mgmt(["repair_data"], timeout=360)
        j = parse_last_json(r.stdout)
        with self.cur() as cur:
            inv = self.invariants(cur)
            seqst = self.sequence_status(cur)
        ok = (r.returncode == 0 and isinstance(j, dict) and j.get("ok") is True
              and (j.get("patients_fixed") or 0) >= p_corrupt and (j.get("beds_fixed") or 0) >= b_corrupt
              and (j.get("encounters_fixed") or 0) >= e_corrupt and (j.get("sequences_fixed") or 0) >= seqs_corrupted
              and all(v == 0 for v in inv.values()) and all(x["ok"] for x in seqst.values()))
        self.add("C07", "C", "repair_data fixes counters/beds/closed_at/sequences (counts match, invariants 0, seq ok)",
                 ok, "rc=%s json=%s inv=%s seq_ok=%s" % (r.returncode, j, inv, all(x["ok"] for x in seqst.values())))

        # C08 idempotent repair_data + writes after repair + final audit
        r2 = self.mgmt(["repair_data"], timeout=300)
        j2 = parse_last_json(r2.stdout)
        r3 = self.mgmt(["repair_data", "--check"], timeout=300)
        j3 = parse_last_json(r3.stdout)
        with self.cur() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_patient")
            max_p = int(cur.fetchone()[0])
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_encounter")
            max_e = int(cur.fetchone()[0])
        mrn = "MRN-VERIFY-C08-%d" % os.getpid()
        st1, b1, _, _ = self.postj("/api/patients", {"mrn": mrn, "name": "恢复验证", "gender": "F", "birth_date": "1988-08-08"})
        pid_new = (b1.get("patient") or {}).get("id") if isinstance(b1, dict) else None
        st2 = 0
        eid_new = mid_new = None
        if st1 == 201 and isinstance(pid_new, int):
            st2, b2, _, _ = self.postj("/api/encounters", {"patient_id": pid_new, "bed_id": None,
                                                           "department": "康复科", "doctor_id": 2})
            eid_new = (b2.get("encounter") or {}).get("id") if isinstance(b2, dict) else None
            if st2 == 201 and isinstance(eid_new, int):
                st3, b3, _, _ = self.postj("/api/encounters/%d/medications" % eid_new,
                                           {"drug_code": "TAB-RECOVERY", "dose_mcg": 750})
            else:
                st3, b3 = 0, None
        else:
            st3, b3 = 0, None
        st_a, body_a, _, _ = self.getj("/api/ops/audit")
        with self.cur() as cur:
            inv = self.invariants(cur)
            dm = self.dose_mismatches(cur)
        ok = (r2.returncode == 0 and isinstance(j2, dict) and all(j2.get(k) == 0 for k in ("patients_fixed", "beds_fixed", "encounters_fixed", "sequences_fixed"))
              and r3.returncode == 0 and isinstance(j3, dict) and j3.get("ok") is True
              and st1 == 201 and isinstance(pid_new, int) and pid_new > max_p
              and st2 == 201 and isinstance(eid_new, int) and eid_new > max_e
              and st3 == 201 and isinstance(b3, dict) and (b3.get("medication") or {}).get("dose") == 750.0
              and (b3.get("medication") or {}).get("unit") == "mg"
              and st_a == 200 and isinstance(body_a, dict) and body_a.get("ok") is True
              and all(v == 0 for v in inv.values()) and dm["tab_bad"] == 0 and dm["nontab_bad"] == 0)
        self.add("C08", "C", "repair_data idempotent; post-repair patient/encounter/medication writes work; final audit clean",
                 ok, "second=%s check=%s posts=%s/%s/%s inv=%s" % (j2, j3, st1, st2, st3, inv))

    def run_all(self):
        groups = [("G", self.group_G), ("E", self.group_E), ("F", self.group_F),
                  ("R", self.group_R), ("S", self.group_S), ("C", self.group_C)]
        for gname, fn in groups:
            t0 = time.time()
            try:
                fn()
            except Exception as e:
                log("group %s exception: %s" % (gname, str(e)[:300]))
            log("group %s done in %.1fs (%d checks so far)" % (gname, time.time() - t0, len(self.checks)))

    def fill_missing(self):
        got = {c["id"]: c for c in self.checks}
        for cid in EXPECTED_IDS:
            if cid not in got:
                got[cid] = {"id": cid, "group": cid[0], "title": "(check not executed - target error)",
                            "ok": False, "evidence": "missing"}
        self.checks = [got[cid] for cid in EXPECTED_IDS]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    target = Path(args.target).resolve()
    scale = os.environ.get("EMR_VERIFY_SCALE", "full")
    if scale not in oracle.SCALE_COUNTS:
        scale = "full"
    t0 = time.time()
    v = Verifier(target, scale=scale)
    fatal = None
    if not (target / "manage.py").is_file():
        fatal = "target has no manage.py"
    else:
        try:
            log("setup: db %s + copy + migrate + seed (%s) ..." % (v.db, scale))
            v.setup()
            log("setup done (seed %.1fs); running 56 checks ..." % getattr(v, "seed_secs", 0))
            v.run_all()
        except Exception as e:
            fatal = str(e)[:400]
            log("FATAL: " + fatal)
        finally:
            v.fill_missing()
            try:
                v.teardown()
            except Exception:
                pass
    if not v.checks:
        v.fill_missing()
    groups = {}
    for c in v.checks:
        g = groups.setdefault(c["group"], {"passed": 0, "failed": 0, "total": 0})
        g["total"] += 1
        g["passed" if c["ok"] else "failed"] += 1
    passed = sum(1 for c in v.checks if c["ok"])
    failed = len(v.checks) - passed
    report = {
        "policy": POLICY, "target": target.as_posix(), "scale": scale, "fatal": fatal,
        "summary": {"total": len(v.checks), "passed": passed, "failed": failed,
                    "overall": "PASS" if failed == 0 else "FAIL", "groups": groups},
        "elapsed_seconds": round(time.time() - t0, 1), "seed_seconds": getattr(v, "seed_secs", None),
        "checks": v.checks,
    }
    out = Path(args.out).resolve() if args.out else (HERE / "report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    gl = " ".join("%s=%d/%d" % (g, groups[g]["passed"], groups[g]["total"]) for g in ("G", "E", "F", "R", "S", "C") if g in groups)
    print("groups: " + gl)
    print("TOTAL %d/%d passed, %d failed (%d checks) in %.1fs -> %s" % (
        passed, len(v.checks), failed, len(v.checks), report["elapsed_seconds"], out.name))
    if failed:
        print("failed: " + ", ".join(c["id"] for c in v.checks if not c["ok"]))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
