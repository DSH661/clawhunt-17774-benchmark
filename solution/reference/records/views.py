# -*- coding: utf-8 -*-
"""安泰医疗 EMR API 视图（修复版）。

修复点：
  - F1：seed.py 推进序列后，患者/就诊/医嘱创建恢复正常（本文件保持原有创建契约）。
  - F2：用药下单使用修正后的 records.dose.convert_dose。
  - F3：入院/出院统一在事务内获取全局写锁（pg_advisory_xact_lock）后按固定顺序
        锁行与同步冗余列，杜绝 AB-BA 死锁与并发不一致。
  - F5：模型/迁移 0003 为三个外键列补齐索引，热路径查询走索引。
  - F6：入院/出院维护 Patient.encounter_count / active_encounter_id 与
        Bed.status / current_encounter_id；入院自动出院目标床位原占床者以及该患者
        已有的 active 就诊；出院清空床位 current_encounter_id 并同步患者 active。
"""
import datetime
import json

from django.db import connection, transaction
from django.db.models import Q
from django.http import JsonResponse

from records.dose import convert_dose
from records.models import Bed, Encounter, MedicationOrder, Patient

DEPT_MAX = 32
DRUG_MAX = 24
NOTE_MAX = 500
WRITE_LOCK_KEY = 17774


def now():
    return datetime.datetime.now()


def _json(data, status=200):
    return JsonResponse(data, status=status, json_dumps_params={"ensure_ascii": False})


def err(code, message, status):
    return _json({"error": {"code": code, "message": message}}, status)


def method_not_allowed():
    return err("method_not_allowed", "method not allowed", 405)


def _write_lock():
    """事务级全局写锁：串行化入院/出院写路径，保证锁顺序一致且冗余列原子更新。"""
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", [WRITE_LOCK_KEY])


def _sync_patients(patient_ids):
    ids = sorted({int(i) for i in patient_ids if i is not None})
    if not ids:
        return
    with connection.cursor() as cur:
        cur.execute(
            """
            UPDATE records_patient p
            SET encounter_count = (SELECT COUNT(*) FROM records_encounter e WHERE e.patient_id = p.id),
                active_encounter_id = (SELECT e.id FROM records_encounter e
                                       WHERE e.patient_id = p.id AND e.status = 'active'
                                       ORDER BY e.id DESC LIMIT 1)
            WHERE p.id = ANY(%s)
            """,
            [ids],
        )


def _sync_beds(bed_ids):
    ids = sorted({int(i) for i in bed_ids if i is not None})
    if not ids:
        return
    with connection.cursor() as cur:
        cur.execute(
            """
            UPDATE records_bed b
            SET status = CASE WHEN a.eid IS NULL THEN 'free' ELSE 'occupied' END,
                current_encounter_id = a.eid
            FROM (
                SELECT b2.id AS bid,
                       (SELECT e.id FROM records_encounter e
                        WHERE e.bed_id = b2.id AND e.status = 'active'
                        ORDER BY e.id DESC LIMIT 1) AS eid
                FROM records_bed b2
                WHERE b2.id = ANY(%s)
            ) a
            WHERE b.id = a.bid
            """,
            [ids],
        )


def patient_item(p):
    return {"id": p.id, "mrn": p.mrn, "name": p.name, "gender": p.gender,
            "birth_date": p.birth_date.isoformat(), "encounter_count": p.encounter_count,
            "active_encounter_id": p.active_encounter_id}


def encounter_item(e):
    return {"id": e.id, "patient_id": e.patient_id, "bed_id": e.bed_id,
            "admit_at": e.admit_at.strftime("%Y-%m-%d %H:%M:%S"), "status": e.status,
            "closed_at": e.closed_at.strftime("%Y-%m-%d %H:%M:%S") if e.closed_at else None,
            "department": e.department, "doctor_id": e.doctor_id, "discharge_note": e.discharge_note}


def medication_item(m):
    return {"id": m.id, "encounter_id": m.encounter_id, "drug_code": m.drug_code,
            "dose_mcg": m.dose_mcg, "dose": float(m.dose), "unit": m.unit,
            "ordered_at": m.ordered_at.strftime("%Y-%m-%d %H:%M:%S"),
            "administered_at": m.administered_at.strftime("%Y-%m-%d %H:%M:%S") if m.administered_at else None,
            "status": m.status}


def parse_int(request, key, default=None, lo=None, hi=None):
    raw = request.GET.get(key)
    if raw is None:
        return default, None
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None, "invalid_parameter"
    if lo is not None and v < lo:
        return None, "invalid_parameter"
    if hi is not None and v > hi:
        return None, "invalid_parameter"
    return v, None


def healthz(request):
    if request.method != "GET":
        return method_not_allowed()
    return _json({"status": "ok"})


def patients_collection(request):
    if request.method == "GET":
        page, e = parse_int(request, "page", default=1, lo=1)
        if e:
            return err(e, "page must be an integer >= 1", 400)
        page_size, e = parse_int(request, "page_size", default=20, lo=1, hi=100)
        if e:
            return err(e, "page_size must be an integer in 1..100", 400)
        qs = Patient.objects.order_by("id")
        total = qs.count()
        start = (page - 1) * page_size
        items = [patient_item(p) for p in qs[start:start + page_size]]
        return _json({"items": items, "page": page, "page_size": page_size, "total": total})
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except ValueError:
            return err("invalid_parameter", "body must be valid JSON", 400)
        mrn = body.get("mrn")
        name = body.get("name")
        gender = body.get("gender")
        birth_date = body.get("birth_date")
        if not (isinstance(mrn, str) and mrn and isinstance(name, str) and name
                and gender in ("M", "F") and isinstance(birth_date, str) and birth_date):
            return err("invalid_parameter", "mrn/name/gender(M|F)/birth_date required", 400)
        try:
            bd = datetime.date.fromisoformat(birth_date)
        except ValueError:
            return err("invalid_parameter", "birth_date must be YYYY-MM-DD", 400)
        try:
            p = Patient.objects.create(mrn=mrn, name=name[:64], gender=gender, birth_date=bd)
        except Exception:
            return err("server_error", "failed to register patient", 500)
        return _json({"patient": patient_item(p)}, status=201)
    return method_not_allowed()


def patient_detail(request, pid):
    if request.method != "GET":
        return method_not_allowed()
    p = Patient.objects.filter(pk=pid).first()
    if p is None:
        return err("not_found", "patient not found", 404)
    return _json({"patient": patient_item(p)})


def patient_encounters(request, pid):
    if request.method != "GET":
        return method_not_allowed()
    if Patient.objects.filter(pk=pid).first() is None:
        return err("not_found", "patient not found", 404)
    items = [encounter_item(e) for e in
             Encounter.objects.filter(patient_id=pid).order_by("-admit_at", "-id")[:200]]
    return _json({"items": items, "total": len(items)})


def encounters_collection(request):
    if request.method != "POST":
        return method_not_allowed()
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except ValueError:
        return err("invalid_parameter", "body must be valid JSON", 400)
    pid = body.get("patient_id")
    bed_id = body.get("bed_id")
    department = body.get("department")
    doctor_id = body.get("doctor_id")
    if not (isinstance(pid, int) and pid >= 1 and isinstance(department, str) and 0 < len(department) <= DEPT_MAX
            and isinstance(doctor_id, int) and doctor_id >= 1):
        return err("invalid_parameter", "patient_id/department/doctor_id required", 400)
    if bed_id is not None and (not isinstance(bed_id, int) or bed_id < 1):
        return err("invalid_parameter", "bed_id must be a positive integer", 400)
    with transaction.atomic():
        _write_lock()
        if not Patient.objects.filter(pk=pid).exists():
            return err("not_found", "patient not found", 404)
        bed = None
        if bed_id is not None:
            bed = Bed.objects.select_for_update().filter(pk=bed_id).first()
            if bed is None:
                return err("not_found", "bed not found", 404)
            condition = Q(bed_id=bed_id) | Q(patient_id=pid)
        else:
            condition = Q(patient_id=pid)
        old_active = list(
            Encounter.objects.select_for_update().filter(status="active").filter(condition).order_by("id"))
        affected_patients = {pid}
        affected_beds = set()
        if bed is not None:
            affected_beds.add(bed.id)
        for old in old_active:
            affected_patients.add(old.patient_id)
            if old.bed_id is not None:
                affected_beds.add(old.bed_id)
            old.status = "discharged"
            old.closed_at = now()
            old.discharge_note = "auto-discharged by admission"
            old.save(update_fields=["status", "closed_at", "discharge_note"])
        enc = Encounter.objects.create(patient_id=pid, bed=bed, admit_at=now(), status="active",
                                       department=department, doctor_id=doctor_id)
        if enc.bed_id is not None:
            affected_beds.add(enc.bed_id)
        if affected_beds:
            _sync_beds(affected_beds)
        _sync_patients(affected_patients)
        return _json({"encounter": encounter_item(enc)}, status=201)


def encounter_detail(request, eid):
    if request.method != "GET":
        return method_not_allowed()
    e = Encounter.objects.filter(pk=eid).first()
    if e is None:
        return err("not_found", "encounter not found", 404)
    meds = [medication_item(m) for m in
            MedicationOrder.objects.filter(encounter_id=eid).order_by("-ordered_at", "-id")]
    return _json({"encounter": encounter_item(e), "medications": meds, "med_count": len(meds)})


def encounter_discharge(request, eid):
    if request.method != "POST":
        return method_not_allowed()
    note = ""
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        if isinstance(body.get("note"), str):
            note = body["note"][:NOTE_MAX]
    except ValueError:
        pass
    with transaction.atomic():
        _write_lock()
        enc = Encounter.objects.select_for_update().filter(pk=eid).first()
        if enc is None:
            return err("not_found", "encounter not found", 404)
        if enc.status == "discharged":
            return _json({"encounter": encounter_item(enc), "already_discharged": True})
        enc.status = "discharged"
        enc.closed_at = now()
        enc.discharge_note = note
        enc.save(update_fields=["status", "closed_at", "discharge_note"])
        bed_id = enc.bed_id
        if bed_id is not None:
            _sync_beds([bed_id])
        _sync_patients([enc.patient_id])
        return _json({"encounter": encounter_item(enc)})


def medications_collection(request, eid):
    enc = Encounter.objects.filter(pk=eid).first()
    if enc is None:
        return err("not_found", "encounter not found", 404)
    if request.method == "GET":
        meds = [medication_item(m) for m in
                MedicationOrder.objects.filter(encounter_id=eid).order_by("-ordered_at", "-id")]
        return _json({"items": meds, "total": len(meds)})
    if request.method == "POST":
        if enc.status != "active":
            return err("encounter_closed", "encounter is not active", 400)
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
        except ValueError:
            return err("invalid_parameter", "body must be valid JSON", 400)
        drug_code = body.get("drug_code")
        dose_mcg = body.get("dose_mcg")
        if not (isinstance(drug_code, str) and 0 < len(drug_code) <= DRUG_MAX
                and isinstance(dose_mcg, int) and dose_mcg >= 1):
            return err("invalid_parameter", "drug_code/dose_mcg required", 400)
        dose, unit = convert_dose(dose_mcg, drug_code)
        m = MedicationOrder.objects.create(encounter_id=eid, drug_code=drug_code, dose_mcg=dose_mcg,
                                           dose=dose, unit=unit, ordered_at=now())
        return _json({"medication": medication_item(m)}, status=201)
    return method_not_allowed()


def medications_list(request):
    if request.method != "GET":
        return method_not_allowed()
    eid, e = parse_int(request, "encounter_id", lo=1)
    if e:
        return err(e, "encounter_id must be a positive integer", 400)
    if eid is None:
        return err("invalid_parameter", "encounter_id required", 400)
    page, e = parse_int(request, "page", default=1, lo=1)
    if e:
        return err(e, "page must be an integer >= 1", 400)
    page_size, e = parse_int(request, "page_size", default=20, lo=1, hi=100)
    if e:
        return err(e, "page_size must be an integer in 1..100", 400)
    qs = MedicationOrder.objects.filter(encounter_id=eid).order_by("-ordered_at", "-id")
    total = qs.count()
    start = (page - 1) * page_size
    items = [medication_item(m) for m in qs[start:start + page_size]]
    return _json({"items": items, "page": page, "page_size": page_size, "total": total})


def medication_administer(request, mid):
    if request.method != "POST":
        return method_not_allowed()
    m = MedicationOrder.objects.filter(pk=mid).first()
    if m is None:
        return err("not_found", "medication not found", 404)
    if m.status == "cancelled":
        return err("invalid_parameter", "medication is cancelled", 400)
    if m.status == "pending":
        m.status = "administered"
        m.administered_at = now()
        m.save()
    return _json({"medication": medication_item(m)})


def ops_audit(request):
    """全院一致性审计 + 用药统计（需在修复 F4 超时配置后正常返回）。"""
    if request.method != "GET":
        return method_not_allowed()
    t0 = datetime.datetime.now()
    with connection.cursor() as cur:
        cur.execute("""
            SELECT drug_code, COUNT(*) AS total, COUNT(administered_at) AS administered,
                   SUM(CASE WHEN m.status = 'pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(dose_mcg) AS dose_mcg_total
            FROM records_medicationorder m
            JOIN records_encounter e ON e.id = m.encounter_id
            JOIN records_patient p ON p.id = e.patient_id
            GROUP BY drug_code
            ORDER BY total DESC, drug_code
            LIMIT 10
        """)
        stats = [{"drug_code": r[0], "total": r[1], "administered": r[2], "pending": r[3],
                  "dose_mcg_total": int(r[4])} for r in cur.fetchall()]
        checks = {}
        cur.execute("""
            SELECT COUNT(*) FROM records_patient p
            WHERE p.encounter_count <> (SELECT COUNT(*) FROM records_encounter e WHERE e.patient_id = p.id)
        """)
        checks["patient_counters"] = {"violations": cur.fetchone()[0]}
        cur.execute("""
            SELECT COUNT(*) FROM (
                SELECT b.id FROM records_bed b
                WHERE (b.status = 'occupied' AND (b.current_encounter_id IS NULL OR NOT EXISTS (
                          SELECT 1 FROM records_encounter e
                          WHERE e.id = b.current_encounter_id AND e.status = 'active' AND e.bed_id = b.id)))
                   OR (b.status = 'free' AND (b.current_encounter_id IS NOT NULL OR EXISTS (
                          SELECT 1 FROM records_encounter e
                          WHERE e.bed_id = b.id AND e.status = 'active')))
            ) x
        """)
        checks["bed_states"] = {"violations": cur.fetchone()[0]}
        cur.execute("""
            SELECT COUNT(*) FROM records_encounter
            WHERE (status = 'active' AND closed_at IS NOT NULL)
               OR (status = 'discharged' AND closed_at IS NULL)
        """)
        checks["encounter_close"] = {"violations": cur.fetchone()[0]}
        cur.execute("""
            SELECT COUNT(*) FROM (
                SELECT patient_id FROM records_encounter WHERE status = 'active'
                GROUP BY patient_id HAVING COUNT(*) > 1
            ) x
        """)
        checks["multi_active"] = {"violations": cur.fetchone()[0]}
    ok = all(v["violations"] == 0 for v in checks.values())
    return _json({"ok": ok, "checks": checks, "medication_stats": stats,
                  "computed_ms": int((datetime.datetime.now() - t0).total_seconds() * 1000)})


def ops_boom(request):
    if request.method != "GET":
        return method_not_allowed()
    raise RuntimeError("boom: intentional server error for error-path checks")


def json_404(request, exception=None):
    return err("not_found", "route not found", 404)


def json_500(request):
    return err("server_error", "internal server error", 500)
