# -*- coding: utf-8 -*-
"""安泰医疗 EMR API 视图（initial：生产故障快照版）。

HTTP 契约（响应字段与语义必须保持；详见 task/TASK.md）：
  GET  /healthz                                  -> {"status": "ok"}
  GET  /api/patients?page=&page_size=            -> {"items":[PatientItem...],"page","page_size","total"}
  POST /api/patients                             -> 201 {"patient": PatientItem}
  GET  /api/patients/<id>                        -> {"patient": PatientItem}
  GET  /api/patients/<id>/encounters             -> {"items":[EncounterItem...],"total"}
  POST /api/encounters                           -> 201 {"encounter": EncounterItem}（占床时自动出院旧占床者）
  GET  /api/encounters/<id>                      -> {"encounter": EncounterItem, "medications":[...], "med_count": int}
  POST /api/encounters/<id>/discharge            -> 200 {"encounter": EncounterItem}
  POST /api/encounters/<id>/medications          -> 201 {"medication": MedicationItem}
  GET  /api/medications?encounter_id=&page=&page_size= -> {"items":[MedicationItem...],"page","page_size","total"}
  POST /api/medications/<id>/administer          -> 200 {"medication": MedicationItem}
  GET  /api/ops/audit                            -> {"ok": bool, "checks": {...}, "medication_stats": [...], "computed_ms": int}
  GET  /api/ops/boom                             -> 500（错误路径）

本文件包含的故障：
  F3 死锁：入院（POST /api/encounters）先锁床位再锁旧占床就诊（B -> E），
     出院（POST .../discharge）先锁就诊再锁床位（E -> B），并发下形成 AB-BA 死锁（40P01）。
  F6 数据不一致：入院/出院均不维护 Patient.encounter_count / active_encounter_id；
     出院时床位 status 置 'free' 但未清 current_encounter_id。
  F2 剂量换算：用药下单直接使用 records.dose.convert_dose（TAB* 药品换算错误）。
"""
import datetime
import json

from django.db import connection
from django.http import JsonResponse

from records.dose import convert_dose
from records.models import Bed, Encounter, MedicationOrder, Patient

DEPT_MAX = 32
DRUG_MAX = 24
NOTE_MAX = 500


def now():
    return datetime.datetime.now()


def _json(data, status=200):
    return JsonResponse(data, status=status, json_dumps_params={"ensure_ascii": False})


def err(code, message, status):
    return _json({"error": {"code": code, "message": message}}, status)


def method_not_allowed():
    return err("method_not_allowed", "method not allowed", 405)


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
            # F1 序列错位：sequence 落后于显式 id 导入的数据 -> duplicate key -> 500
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
    if not Patient.objects.filter(pk=pid).exists():
        return err("not_found", "patient not found", 404)
    bed = None
    if bed_id is not None:
        if not isinstance(bed_id, int) or bed_id < 1:
            return err("invalid_parameter", "bed_id must be a positive integer", 400)
        bed = Bed.objects.select_for_update().filter(pk=bed_id).first()  # 锁 B（F3：先床）
        if bed is None:
            return err("not_found", "bed not found", 404)
        if bed.status == "occupied" and bed.current_encounter_id:
            occupant = Encounter.objects.select_for_update().filter(  # 再锁 E（F3：后就诊）
                pk=bed.current_encounter_id).first()
            if occupant is not None and occupant.status == "active":
                occupant.status = "discharged"
                occupant.closed_at = now()
                occupant.discharge_note = "auto-discharged by admission"
                occupant.save()
    enc = Encounter.objects.create(patient_id=pid, bed=bed, admit_at=now(), status="active",
                                   department=department, doctor_id=doctor_id)
    if bed is not None:
        bed.status = "occupied"
        bed.current_encounter_id = enc.id
        bed.save()
    # F6：未维护 Patient.encounter_count / active_encounter_id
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
    enc = Encounter.objects.select_for_update().filter(pk=eid).first()  # 锁 E（F3：先就诊）
    if enc is None:
        return err("not_found", "encounter not found", 404)
    note = ""
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
        if isinstance(body.get("note"), str):
            note = body["note"][:NOTE_MAX]
    except ValueError:
        pass
    if enc.status == "discharged":
        return _json({"encounter": encounter_item(enc), "already_discharged": True})
    enc.status = "discharged"
    enc.closed_at = now()
    enc.discharge_note = note
    enc.save()
    bed_id = enc.bed_id
    if bed_id:
        bed = Bed.objects.filter(pk=bed_id).first()
        if bed is not None:
            bed.status = "free"  # F6：未清 current_encounter_id；再锁 B（F3：后床位）
            bed.save()
    # F6：未维护 Patient.active_encounter_id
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
        dose, unit = convert_dose(dose_mcg, drug_code)  # F2：TAB* 药品换算错误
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
    """全院一致性审计 + 用药统计（升级窗口后新增）。

    注意：medication_stats 聚合覆盖全部约 120 万条用药记录（三表 JOIN + GROUP BY），
    是刻意保留的重查询 —— 用于暴露 F4 的 statement_timeout=350 配置故障：
    正常配置下本查询约 1~2 秒，350ms 超时配置下会被 PG 直接取消（HTTP 500）。
    """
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
