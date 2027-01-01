#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""安泰医疗 EMR 确定性数据导入（修复版）。

修复：
  F1 序列错位：COPY 显式 id 后为 4 张表推进 identity 序列（setval 到 max(id)）。
  F2 剂量换算：调用修正后的 records.dose.convert_dose（TAB* 源值即 mg，其余 /1000）。
  F6 数据一致性：不再注入患者计数/床位状态损坏；对 gen_data 固定夹具中
     discharged 但 closed_at 为 NULL 的就诊，按确定性规则补为 admit_at + 1 天。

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

from records.dose import convert_dose  # noqa: E402
from scripts import gen_data  # noqa: E402

SEQ_TABLES = ("records_patient", "records_bed", "records_encounter", "records_medicationorder")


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

        # --- patients（真实计数 + active_encounter_id，不再注入 D1 损坏） ---
        with cur.copy("COPY records_patient (id, mrn, name, gender, birth_date, encounter_count, active_encounter_id, created_at) FROM STDIN") as cp:
            for r in gen_data.gen_patients(npatients, seed_value):
                p = r[0]
                cp.write_row((p, r[1], r[2], r[3], r[4].isoformat(), counters[p], active_ids[p],
                              dt_str(r[7])))

        # --- beds（由 active 就诊回填，不再注入 D2 损坏） ---
        def bed_row(b):
            owner_p = (b * 7919) % npatients + 1
            enc_id = active_ids[owner_p]
            return (b, "BED%03d" % b, gen_data.ROOMS[(b - 1) % len(gen_data.ROOMS)],
                    "occupied" if enc_id else "free", enc_id)

        with cur.copy("COPY records_bed (id, code, room, status, current_encounter_id) FROM STDIN") as cp:
            for b in range(1, gen_data.NBEDS + 1):
                cp.write_row(bed_row(b))

        # --- encounters（修复 D3：discharged 且 closed_at 为空 -> admit_at + 1 天） ---
        with cur.copy("COPY records_encounter (id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note) FROM STDIN") as cp:
            for r in enc_rows:
                closed = r[5]
                if r[4] == "discharged" and closed is None:
                    closed = r[3] + datetime.timedelta(days=1)
                cp.write_row((r[0], r[1], r[2], dt_str(r[3]), r[4], dt_str(closed), r[6], r[7], r[8]))

        # --- medication orders（F2 已修复的 convert_dose） ---
        with cur.copy("COPY records_medicationorder (id, encounter_id, drug_code, dose_mcg, dose, unit, ordered_at, administered_at, status) FROM STDIN") as cp:
            for r in gen_data.gen_medications(nenc, seed_value):
                dose, unit = convert_dose(r[3], r[2])
                cp.write_row((r[0], r[1], r[2], r[3], str(dose), unit, dt_str(r[4]), dt_str(r[5]), r[6]))

        # --- F1：推进 identity 序列到 max(id)，新写入从 max+1 开始 ---
        for table in SEQ_TABLES:
            cur.execute(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), "
                "GREATEST((SELECT COALESCE(MAX(id), 0) FROM " + table + "), 1), true)",
                [table])

        cur.execute("ANALYZE records_patient")
        cur.execute("ANALYZE records_bed")
        cur.execute("ANALYZE records_encounter")
        cur.execute("ANALYZE records_medicationorder")
    conn.commit()
    conn.close()
    secs = round(time.time() - t0, 1)
    print("seed: OK patients=%d encounters=%d medication_orders=%d beds=%d secs=%.1f repaired_closed=%d" % (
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
