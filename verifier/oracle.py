# -*- coding: utf-8 -*-
"""Independent Oracle for the #17774 EMR fault-recovery task.

Uses only plain SQL against the verifier's own psycopg connection and the documented
HTTP JSON contract.  Never imports target code.
"""
from __future__ import annotations

from decimal import Decimal

SCALE_COUNTS = {
    "full": (25000, 124498, 1244984, 80),
    "small": (2500, 12433, 124340, 80),
}

DRUG_TAB_PREFIX = "TAB"
UNIT = "mg"


def expected_dose_decimal(drug_code, dose_mcg):
    d = Decimal(int(dose_mcg))
    if str(drug_code).startswith(DRUG_TAB_PREFIX):
        return d
    return d / Decimal(1000)


def expected_dose_float(drug_code, dose_mcg):
    return float(expected_dose_decimal(drug_code, dose_mcg))


def _ts(v):
    return v.strftime("%Y-%m-%d %H:%M:%S") if v is not None and hasattr(v, "strftime") else v


def _patient_row(r):
    return {
        "id": int(r[0]), "mrn": r[1], "name": r[2], "gender": r[3],
        "birth_date": r[4].isoformat() if hasattr(r[4], "isoformat") else str(r[4]),
        "encounter_count": int(r[5]), "active_encounter_id": int(r[6]) if r[6] is not None else None,
    }


def _encounter_row(r):
    return {
        "id": int(r[0]), "patient_id": int(r[1]), "bed_id": int(r[2]) if r[2] is not None else None,
        "admit_at": _ts(r[3]), "status": r[4], "closed_at": _ts(r[5]),
        "department": r[6], "doctor_id": int(r[7]), "discharge_note": r[8],
    }


def _med_row(r):
    return {
        "id": int(r[0]), "encounter_id": int(r[1]), "drug_code": r[2], "dose_mcg": int(r[3]),
        "dose": float(r[4]), "unit": r[5], "ordered_at": _ts(r[6]), "administered_at": _ts(r[7]),
        "status": r[8],
    }


PATIENT_COLS = "id, mrn, name, gender, birth_date, encounter_count, active_encounter_id"
ENCOUNTER_COLS = "id, patient_id, bed_id, admit_at, status, closed_at, department, doctor_id, discharge_note"
MED_COLS = "id, encounter_id, drug_code, dose_mcg, dose, unit, ordered_at, administered_at, status"


def exp_counts(cur):
    cur.execute(
        "SELECT (SELECT count(*) FROM records_patient), (SELECT count(*) FROM records_encounter), "
        "(SELECT count(*) FROM records_medicationorder), (SELECT count(*) FROM records_bed)")
    return tuple(int(x) for x in cur.fetchone())


def exp_patients(cur, page=1, page_size=20):
    cur.execute("SELECT count(*) FROM records_patient")
    total = int(cur.fetchone()[0])
    cur.execute(
        "SELECT " + PATIENT_COLS + " FROM records_patient ORDER BY id LIMIT %s OFFSET %s",
        [page_size, (page - 1) * page_size])
    return {"items": [_patient_row(r) for r in cur.fetchall()], "page": page,
            "page_size": page_size, "total": total}


def exp_patient(cur, pid):
    cur.execute("SELECT " + PATIENT_COLS + " FROM records_patient WHERE id = %s", [pid])
    row = cur.fetchone()
    return _patient_row(row) if row else None


def exp_patient_encounters(cur, pid):
    cur.execute("SELECT " + ENCOUNTER_COLS + " FROM records_encounter WHERE patient_id = %s "
                "ORDER BY admit_at DESC, id DESC LIMIT 200", [pid])
    items = [_encounter_row(r) for r in cur.fetchall()]
    return {"items": items, "total": len(items)}


def exp_encounter_detail(cur, eid):
    cur.execute("SELECT " + ENCOUNTER_COLS + " FROM records_encounter WHERE id = %s", [eid])
    row = cur.fetchone()
    if row is None:
        return None
    cur.execute("SELECT " + MED_COLS + " FROM records_medicationorder WHERE encounter_id = %s "
                "ORDER BY ordered_at DESC, id DESC", [eid])
    meds = [_med_row(r) for r in cur.fetchall()]
    return {"encounter": _encounter_row(row), "medications": meds, "med_count": len(meds)}


def exp_medications(cur, eid, page=1, page_size=20):
    cur.execute("SELECT count(*) FROM records_medicationorder WHERE encounter_id = %s", [eid])
    total = int(cur.fetchone()[0])
    cur.execute(
        "SELECT " + MED_COLS + " FROM records_medicationorder WHERE encounter_id = %s "
        "ORDER BY ordered_at DESC, id DESC LIMIT %s OFFSET %s",
        [eid, page_size, (page - 1) * page_size])
    return {"items": [_med_row(r) for r in cur.fetchall()], "page": page,
            "page_size": page_size, "total": total}


def exp_medication(cur, mid):
    cur.execute("SELECT " + MED_COLS + " FROM records_medicationorder WHERE id = %s", [mid])
    row = cur.fetchone()
    return _med_row(row) if row else None


def pick_fixtures(cur):
    """Deterministically pick fixture ids from the actual seeded database."""
    fx = {}
    cur.execute("SELECT id FROM records_patient ORDER BY id LIMIT 1 OFFSET 100")
    row = cur.fetchone()
    fx["patient"] = int(row[0]) if row else int(cur.execute("SELECT min(id) FROM records_patient").fetchone()[0])

    cur.execute("SELECT id FROM records_encounter WHERE patient_id = %s ORDER BY id LIMIT 1", [fx["patient"]])
    row = cur.fetchone()
    if row is None:
        row = cur.execute("SELECT id FROM records_encounter ORDER BY id LIMIT 1").fetchone()
    fx["encounter"] = int(row[0])

    cur.execute("SELECT m.encounter_id FROM records_medicationorder m "
                "JOIN records_encounter e ON e.id = m.encounter_id "
                "WHERE LEFT(m.drug_code, 3) = 'TAB' AND e.status = 'active' "
                "ORDER BY m.encounter_id, m.id LIMIT 1")
    row = cur.fetchone()
    fx["tab_encounter"] = int(row[0])

    cur.execute("SELECT e.id FROM records_encounter e WHERE e.status = 'active' "
                "AND EXISTS (SELECT 1 FROM records_medicationorder m WHERE m.encounter_id = e.id) "
                "ORDER BY e.id LIMIT 1")
    row = cur.fetchone()
    if row is None:
        row = cur.execute("SELECT id FROM records_encounter WHERE status = 'active' ORDER BY id LIMIT 1").fetchone()
    fx["active_encounter"] = int(row[0])

    cur.execute("SELECT id FROM records_medicationorder WHERE status = 'pending' ORDER BY id LIMIT 1")
    row = cur.fetchone()
    fx["pending_medication"] = int(row[0])

    cur.execute("SELECT id FROM records_encounter WHERE status = 'discharged' AND closed_at IS NOT NULL ORDER BY id LIMIT 1")
    row = cur.fetchone()
    fx["discharged_encounter"] = int(row[0])

    cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_patient")
    fx["max_patient_id"] = int(cur.fetchone()[0])
    cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_encounter")
    fx["max_encounter_id"] = int(cur.fetchone()[0])
    cur.execute("SELECT COALESCE(MAX(id), 0) FROM records_medicationorder")
    fx["max_medication_id"] = int(cur.fetchone()[0])
    return fx
