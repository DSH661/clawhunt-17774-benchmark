# -*- coding: utf-8 -*-
"""修复历史一致性问题（幂等，可 --check）：
  - 患者反规范化列 encounter_count / active_encounter_id；
  - 床位 status / current_encounter_id；
  - 已出院就诊 closed_at 为空 / active 就诊 closed_at 非空 / 每患者多条 active（保留最新）；
  - identity 序列落后于 max(id)（F1 序列错位）。

用法：
  python manage.py repair_data          # 修复并输出 JSON 摘要
  python manage.py repair_data --check  # 只检查不修改；存在问题时退出码 1
"""
import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction

SEQ_TABLES = ("records_patient", "records_bed", "records_encounter", "records_medicationorder")

PATIENT_BAD = """
    p.encounter_count IS DISTINCT FROM (
        SELECT COUNT(*) FROM records_encounter e WHERE e.patient_id = p.id)
    OR p.active_encounter_id IS DISTINCT FROM (
        SELECT e.id FROM records_encounter e
        WHERE e.patient_id = p.id AND e.status = 'active'
        ORDER BY e.id DESC LIMIT 1)
"""

BED_BAD = """
    b.status IS DISTINCT FROM (CASE WHEN a.eid IS NULL THEN 'free' ELSE 'occupied' END)
    OR b.current_encounter_id IS DISTINCT FROM a.eid
"""

BED_SOURCE = """
    SELECT b2.id AS bid,
           (SELECT e.id FROM records_encounter e
            WHERE e.bed_id = b2.id AND e.status = 'active'
            ORDER BY e.id DESC LIMIT 1) AS eid
    FROM records_bed b2
"""

MULTI_ACTIVE = """
    SELECT COUNT(*) FROM records_encounter e
    WHERE e.status = 'active' AND EXISTS (
        SELECT 1 FROM records_encounter newer
        WHERE newer.patient_id = e.patient_id AND newer.status = 'active' AND newer.id > e.id)
"""

CLOSE_BAD = """
    SELECT COUNT(*) FROM records_encounter
    WHERE (status = 'active' AND closed_at IS NOT NULL)
       OR (status = 'discharged' AND closed_at IS NULL)
"""


def _sequence_issues(cur):
    issues = []
    for table in SEQ_TABLES:
        cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", [table])
        seq = cur.fetchone()[0]
        if not seq:
            continue
        cur.execute("SELECT COALESCE(MAX(id), 0) FROM " + table)
        max_id = int(cur.fetchone()[0])
        cur.execute("SELECT last_value, is_called FROM " + seq)
        last_value, is_called = cur.fetchone()
        next_value = int(last_value) + 1 if is_called else int(last_value)
        if max_id > 0 and next_value <= max_id:
            issues.append((table, seq, max_id))
    return issues


def _counts(cur):
    cur.execute("SELECT COUNT(*) FROM records_patient p WHERE " + PATIENT_BAD)
    patients = int(cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM records_bed b JOIN (" + BED_SOURCE + ") a ON a.bid = b.id WHERE " + BED_BAD)
    beds = int(cur.fetchone()[0])
    cur.execute(CLOSE_BAD)
    close = int(cur.fetchone()[0])
    cur.execute(MULTI_ACTIVE)
    multi = int(cur.fetchone()[0])
    seqs = _sequence_issues(cur)
    return {"patients": patients, "beds": beds, "encounters": close + multi, "sequences": len(seqs)}, seqs


class Command(BaseCommand):
    help = "Repair legacy EMR data consistency + sequence alignment (idempotent; --check dry-run)."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="only report issues; exit 1 if any")

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            counts, seqs = _counts(cur)
        if options["check"]:
            ok = all(v == 0 for v in counts.values())
            self.stdout.write(json.dumps({"ok": ok, **counts}, ensure_ascii=False))
            if not ok:
                raise SystemExit(1)
            return
        with transaction.atomic():
            with connection.cursor() as cur:
                # 1) 每患者仅保留最新一条 active 就诊
                cur.execute("""
                    UPDATE records_encounter e
                    SET status = 'discharged',
                        closed_at = COALESCE(e.closed_at, e.admit_at + interval '1 day'),
                        discharge_note = 'auto-discharged by repair'
                    WHERE e.status = 'active' AND EXISTS (
                        SELECT 1 FROM records_encounter newer
                        WHERE newer.patient_id = e.patient_id AND newer.status = 'active' AND newer.id > e.id)
                """)
                enc_fixed = cur.rowcount
                # 2) 出院但 closed_at 为空 -> 按确定性规则补为 admit_at + 1 天
                cur.execute("""
                    UPDATE records_encounter
                    SET closed_at = admit_at + interval '1 day'
                    WHERE status = 'discharged' AND closed_at IS NULL
                """)
                enc_fixed += cur.rowcount
                # 2b) active 但 closed_at 非空 -> 清空
                cur.execute("UPDATE records_encounter SET closed_at = NULL WHERE status = 'active' AND closed_at IS NOT NULL")
                enc_fixed += cur.rowcount
                # 3) 患者反规范化列
                cur.execute("""
                    UPDATE records_patient p
                    SET encounter_count = (SELECT COUNT(*) FROM records_encounter e WHERE e.patient_id = p.id),
                        active_encounter_id = (SELECT e.id FROM records_encounter e
                                               WHERE e.patient_id = p.id AND e.status = 'active'
                                               ORDER BY e.id DESC LIMIT 1)
                    WHERE """ + PATIENT_BAD)
                pat_fixed = cur.rowcount
                # 4) 床位状态
                cur.execute("""
                    UPDATE records_bed b
                    SET status = CASE WHEN a.eid IS NULL THEN 'free' ELSE 'occupied' END,
                        current_encounter_id = a.eid
                    FROM (""" + BED_SOURCE + """) a
                    WHERE b.id = a.bid AND (""" + BED_BAD + """)
                """)
                bed_fixed = cur.rowcount
                # 5) 序列推进
                _, seqs = _counts(cur)
                seq_fixed = 0
                for _table, seq, max_id in seqs:
                    cur.execute("SELECT setval(%s, %s, true)", [seq, max_id])
                    seq_fixed += 1
        ok = True
        self.stdout.write(json.dumps({
            "ok": ok,
            "patients_fixed": int(pat_fixed),
            "beds_fixed": int(bed_fixed),
            "encounters_fixed": int(enc_fixed),
            "sequences_fixed": int(seq_fixed),
        }, ensure_ascii=False))
