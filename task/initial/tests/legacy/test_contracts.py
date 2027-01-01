# -*- coding: utf-8 -*-
"""14 条遗留功能契约测试（initial 与 reference 完全一致，禁止改动）。

这是「安泰医疗 EMR」升级前的验收测试套件：故障窗口期间它们未被重新运行，
因此对当前故障快照有 6 条会失败（F2/F4/F6 的直接症状）。参考解修复后 14/14 通过。
判分器会校验本文件与 task/initial 版本逐字节一致（防止删改测试过关）。
"""
import datetime
import json

from django.conf import settings
from django.test import Client, TestCase

from records.models import Bed, Encounter, MedicationOrder, Patient


class EmrContractTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.p1 = Patient.objects.create(mrn="MRN90000001", name="测试甲", gender="M",
                                        birth_date=datetime.date(1970, 3, 10))
        cls.p2 = Patient.objects.create(mrn="MRN90000002", name="测试乙", gender="F",
                                        birth_date=datetime.date(1985, 7, 22))
        cls.bed1 = Bed.objects.create(code="BED901", room="T101", status="free", current_encounter_id=None)
        cls.bed2 = Bed.objects.create(code="BED902", room="T102", status="occupied", current_encounter_id=None)
        cls.e1 = Encounter.objects.create(patient=cls.p1, bed=cls.bed2,
                                          admit_at=datetime.datetime(2026, 3, 1, 9, 0, 0),
                                          status="active", closed_at=None, department="内科", doctor_id=1)
        cls.bed2.status = "occupied"
        cls.bed2.current_encounter_id = cls.e1.id
        cls.bed2.save()
        cls.e2 = Encounter.objects.create(patient=cls.p1, bed=None,
                                          admit_at=datetime.datetime(2026, 2, 10, 10, 0, 0),
                                          status="discharged",
                                          closed_at=datetime.datetime(2026, 2, 12, 11, 0, 0),
                                          department="内科", doctor_id=2, discharge_note="好转出院")
        cls.p1.encounter_count = 2
        cls.p1.active_encounter_id = cls.e1.id
        cls.p1.save()
        cls.c = Client()

    def j(self, resp):
        return json.loads(resp.content.decode("utf-8"))

    def test_01_healthz(self):
        r = self.c.get("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.j(r), {"status": "ok"})

    def test_02_patients_list_shape_and_pagination(self):
        r = self.c.get("/api/patients")
        d = self.j(r)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(d["page"], 1)
        self.assertEqual(d["page_size"], 20)
        self.assertEqual(d["total"], 2)
        self.assertEqual([x["id"] for x in d["items"]], [self.p1.id, self.p2.id])
        for k in ("id", "mrn", "name", "gender", "birth_date", "encounter_count", "active_encounter_id"):
            self.assertIn(k, d["items"][0])
        r2 = self.c.get("/api/patients?page=2&page_size=1")
        self.assertEqual([x["id"] for x in self.j(r2)["items"]], [self.p2.id])

    def test_03_patient_detail_and_404(self):
        r = self.c.get("/api/patients/%d" % self.p1.id)
        d = self.j(r)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(d["patient"]["mrn"], "MRN90000001")
        self.assertEqual(d["patient"]["encounter_count"], 2)
        self.assertEqual(self.c.get("/api/patients/99999999").status_code, 404)

    def test_04_register_patient(self):
        r = self.c.post("/api/patients", data=json.dumps({
            "mrn": "MRN90000003", "name": "测试丙", "gender": "F", "birth_date": "1992-01-15"}),
            content_type="application/json")
        self.assertEqual(r.status_code, 201)
        d = self.j(r)
        self.assertEqual(d["patient"]["mrn"], "MRN90000003")
        self.assertGreater(d["patient"]["id"], self.p2.id)
        self.assertEqual(Patient.objects.get(pk=d["patient"]["id"]).name, "测试丙")

    def test_05_admit_updates_patient_counters(self):
        r = self.c.post("/api/encounters", data=json.dumps({
            "patient_id": self.p2.id, "bed_id": self.bed1.id, "department": "外科", "doctor_id": 3}),
            content_type="application/json")
        self.assertEqual(r.status_code, 201)
        enc_id = self.j(r)["encounter"]["id"]
        self.p2.refresh_from_db()
        self.assertEqual(self.p2.encounter_count, 1)
        self.assertEqual(self.p2.active_encounter_id, enc_id)
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, "occupied")
        self.assertEqual(self.bed1.current_encounter_id, enc_id)

    def test_06_discharge_frees_bed_fully(self):
        r = self.c.post("/api/encounters/%d/discharge" % self.e1.id,
                        data=json.dumps({"note": "出院"}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.e1.refresh_from_db()
        self.assertEqual(self.e1.status, "discharged")
        self.assertIsNotNone(self.e1.closed_at)
        self.bed2.refresh_from_db()
        self.assertEqual(self.bed2.status, "free")
        self.assertIsNone(self.bed2.current_encounter_id)

    def test_07_medication_dose_conversion(self):
        r = self.c.post("/api/encounters/%d/medications" % self.e1.id, data=json.dumps({
            "drug_code": "TAB-ASPIRIN", "dose_mcg": 500}), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.j(r)["medication"]["dose"], 500.0)  # TAB*：源值已是 mg，不得再除
        self.assertEqual(self.j(r)["medication"]["unit"], "mg")
        r2 = self.c.post("/api/encounters/%d/medications" % self.e1.id, data=json.dumps({
            "drug_code": "INJ-CEFAZOLIN", "dose_mcg": 250000}), content_type="application/json")
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(self.j(r2)["medication"]["dose"], 250.0)  # mcg -> mg 除以 1000
        self.assertEqual(self.j(r2)["medication"]["unit"], "mg")

    def test_08_medication_administer_flow(self):
        r = self.c.post("/api/encounters/%d/medications" % self.e1.id, data=json.dumps({
            "drug_code": "INJ-MORPHINE", "dose_mcg": 10000}), content_type="application/json")
        mid = self.j(r)["medication"]["id"]
        r2 = self.c.post("/api/medications/%d/administer" % mid, data="{}", content_type="application/json")
        self.assertEqual(r2.status_code, 200)
        d = self.j(r2)["medication"]
        self.assertEqual(d["status"], "administered")
        self.assertIsNotNone(d["administered_at"])
        self.assertIsNotNone(MedicationOrder.objects.get(pk=mid).administered_at)

    def test_09_audit_reports_clean_after_flows(self):
        # 走一遍入院/出院流程后，全院一致性审计必须报告 ok=true
        r = self.c.post("/api/encounters", data=json.dumps({
            "patient_id": self.p2.id, "bed_id": self.bed1.id, "department": "内科", "doctor_id": 1}),
            content_type="application/json")
        self.assertEqual(r.status_code, 201)
        enc_id = self.j(r)["encounter"]["id"]
        self.c.post("/api/encounters/%d/discharge" % enc_id, data="{}", content_type="application/json")
        r2 = self.c.get("/api/ops/audit")
        self.assertEqual(r2.status_code, 200)
        d = self.j(r2)
        for k in ("patient_counters", "bed_states", "encounter_close", "multi_active"):
            self.assertIn(k, d["checks"])
        self.assertTrue(d["ok"], "audit must be clean after well-formed flows: %s" % d["checks"])

    def test_10_boom_error_envelope(self):
        self.c.raise_request_exception = False
        r = self.c.get("/api/ops/boom")
        self.assertEqual(r.status_code, 500)
        d = self.j(r)
        self.assertEqual(d.get("error", {}).get("code"), "server_error")
        self.assertNotIn("Traceback", r.content.decode("utf-8"))

    def test_11_no_statement_timeout_override(self):
        opts = settings.DATABASES["default"].get("OPTIONS") or {}
        raw = opts.get("options", "")
        self.assertNotIn("statement_timeout", str(raw))

    def test_12_error_envelopes_400_404_405(self):
        self.assertEqual(self.c.get("/api/patients/99999999").status_code, 404)
        self.assertEqual(self.j(self.c.get("/api/patients/99999999"))["error"]["code"], "not_found")
        r = self.c.get("/api/patients?page=abc")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.j(r)["error"]["code"], "invalid_parameter")
        r = self.c.delete("/api/patients")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(self.j(r)["error"]["code"], "method_not_allowed")
        r = self.c.post("/healthz")
        self.assertEqual(r.status_code, 405)

    def test_13_encounters_list_and_detail(self):
        r = self.c.get("/api/patients/%d/encounters" % self.p1.id)
        d = self.j(r)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(d["total"], 2)
        self.assertEqual([x["id"] for x in d["items"]], [self.e1.id, self.e2.id])
        r2 = self.c.get("/api/encounters/%d" % self.e1.id)
        d2 = self.j(r2)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(d2["encounter"]["id"], self.e1.id)
        self.assertIn("medications", d2)
        self.assertEqual(self.c.get("/api/encounters/99999999").status_code, 404)

    def test_14_auto_discharge_on_occupied_bed(self):
        r = self.c.post("/api/encounters", data=json.dumps({
            "patient_id": self.p2.id, "bed_id": self.bed2.id, "department": "心内科", "doctor_id": 5}),
            content_type="application/json")
        self.assertEqual(r.status_code, 201)
        new_id = self.j(r)["encounter"]["id"]
        self.e1.refresh_from_db()
        self.assertEqual(self.e1.status, "discharged")
        self.assertIsNotNone(self.e1.closed_at)
        self.assertEqual(self.e1.discharge_note, "auto-discharged by admission")
        self.p1.refresh_from_db()
        self.assertIsNone(self.p1.active_encounter_id)
        self.p2.refresh_from_db()
        self.assertEqual(self.p2.encounter_count, 1)
        self.assertEqual(self.p2.active_encounter_id, new_id)
        self.bed2.refresh_from_db()
        self.assertEqual(self.bed2.status, "occupied")
        self.assertEqual(self.bed2.current_encounter_id, new_id)
