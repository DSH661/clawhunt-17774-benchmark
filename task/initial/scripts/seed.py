#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安泰医疗 EMR 确定性数据导入（initial：生产故障快照版，含 F1/F2 故障）。

导入路径（全部确定性）：
  patients -> beds -> encounters -> medication_orders（PostgreSQL COPY，显式 id）

本文件包含两处生产故障（诊断与恢复靶子，禁止通过改动 gen_data 数据分布来绕过）：
  F1 序列错位：显式 id 导入后未推进 identity 序列，新患者注册（POST /api/patients）
     命中主键冲突（23505 duplicate key）。
  F2 剂量换算错误：导入时调用 records.dose.convert_dose —— 该函数对 TAB* 口服药
     （源值已是 mg）错误地再除以 1000，展示剂量被缩小 1000 倍。

用法：
  python scripts/seed.py                # full 规模
  python scripts/seed.py --scale small  # 2,500 / 约 12,000 / 约 120,000
"""
import argparse
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "emr_site.settings")
import django  # noqa: E402
django.setup()
import psycopg  # noqa: E402
from django.conf import settings  # noqa: E402

from records.dose import convert_dose  # noqa: E402  (F2：换算逻辑所在)
from scripts import gen_data  # noqa: E402


def dsn():
    db = settings.DATABASES["default"]
    return "postgresql://%s:%s@%s:%s/%s" % (db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"])


def dt_str(v):
    return v.strftime("%Y-%m-%d %H:%M:%S") if v else None


def seed(npatients, seed_value=gen_data.SEED, truncate=True):
    t0 = time.time()
    nenc = sum(gen_data.enc_counts(npatients))
    nmeds = sum(6 + ((e * 17) % 9) for e in range(1, nenc + 1))

    conn = psycopg.connect(dsn())
    conn.autocommit = False
    with conn.cursor() as _c:
        _c.execute("SET LOCAL synchronous_commit = off")

    enc_iter, counters, active_ids, bed_owner, bed_stale, damaged_close = gen_data.gen_encounters(npatients, seed_value)
    enc_rows = list(enc_iter())

    with conn.cursor() as cur:
        if truncate:
            cur.execute("TRUNCATE records_medicationorder, records_encounter, records_bed, records_patient RESTART IDENTITY")

        # --- patients（counter / active_encounter_id 由就诊数据回填 + D1 损坏） ---
        def counter_of(p):
            c = counters[p]
            if p % 881 == 0:
                return c + 1
            if p % 883 == 0:
                return max(0, c - 1)
            if p % 887 == 0:
                return c + 2
            return c

        with cur.copy("COPY records_patient (id, mrn, name, gender, birth_date, encounter_count, active_encounter_id, created_at) FROM STDIN") as cp:
            for r in gen_data.gen_patients(npatients, seed_value):
                p = r[0]
                cp.write_row((p, r[1], r[2], r[3], r[4].isoformat(), counter_of(p), active_ids[p],
                              dt_str(r[7])))

        # --- beds（status / current_encounter_id 回填 + D2 损坏） ---
        def bed_row(b):
            owner_p = (b * 7919) % npatients + 1
            owner_enc = active_ids[owner_p]
            if b % 4 == 0:
                return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],
                        "occupied", bed_stale[b])  # D2：指向已出院就诊
            if b % 4 == 2:
                return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],
                        "free", None)  # D2：实际有 active 就诊占床
            return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],
                    "occupied", owner_enc)

        with cur.copy("COPY records_bed (id, code, room, status, current_encounter_id) FROM STDIN") as cp:
            for b in range(1, gen_data.NBEDS + 1):
                cp.write_row(bed_row(b))

        # --- encounters ---
        with cur.copy("COPY records_encounter (id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note) FROM STDIN") as cp:
            for r in enc_rows:
                cp.write_row((r[0], r[1], r[2], dt_str(r[3]), r[4], dt_str(r[5]), r[6], r[7], r[8]))

        # --- medication orders（F2：convert_dose 对 TAB* 药品错误换算） ---
        with cur.copy("COPY records_medicationorder (id, encounter_id, drug_code, dose_mcg, dose, unit, ordered_at, administered_at, status) FROM STDIN") as cp:
            for r in gen_data.gen_medications(nenc, seed_value):
                dose, unit = convert_dose(r[3], r[2])
                cp.write_row((r[0], r[1], r[2], r[3], str(dose), unit, dt_str(r[4]), dt_str(r[5]), r[6]))

        cur.execute("ANALYZE records_patient")
        cur.execute("ANALYZE records_bed")
        cur.execute("ANALYZE records_encounter")
        cur.execute("ANALYZE records_medicationorder")
        # 注：F1 故障 —— 这里缺少推进 identity 序列的 setval（参考解在此处修复）。
    conn.commit()
    conn.close()
    secs = round(time.time() - t0, 1)
    print("seed: OK patients=%d encounters=%d medication_orders=%d beds=%d secs=%.1f damaged_close=%d" % (
        npatients, nenc, nmeds, gen_data.NBEDS, secs, len(damaged_close)))
    return secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=["small", "full"], default="full")
    ap.add_argument("--seed", type=int, default=gen_data.SEED)
    ap.add_argument("--no-truncate", action="store_true")
    args = ap.parse_args()
    np_ = gen_data.SCALE_PATIENTS[args.scale]
    seed(np_, args.seed, truncate=not args.no_truncate)


if __name__ == "__main__":
    main()
