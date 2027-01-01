"""安泰医疗 EMR 数据模型（修复版：补齐三个外键索引的模型声明）。"""
from django.db import models


class Patient(models.Model):
    mrn = models.CharField(max_length=24, unique=True)
    name = models.CharField(max_length=64)
    gender = models.CharField(max_length=1)  # M / F
    birth_date = models.DateField()
    encounter_count = models.IntegerField(default=0)          # 反规范化冗余：由 API/修复命令维护
    active_encounter_id = models.IntegerField(null=True, blank=True)  # 反规范化冗余
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "records_patient"
        ordering = ["id"]


class Bed(models.Model):
    code = models.CharField(max_length=16, unique=True)
    room = models.CharField(max_length=16)
    status = models.CharField(max_length=8, default="free")   # free | occupied
    current_encounter_id = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "records_bed"
        ordering = ["id"]


class Encounter(models.Model):
    patient = models.ForeignKey("Patient", on_delete=models.CASCADE, db_index=False)
    bed = models.ForeignKey("Bed", on_delete=models.SET_NULL, null=True, blank=True, db_index=False)
    admit_at = models.DateTimeField()
    status = models.CharField(max_length=12, default="active")  # active | discharged
    closed_at = models.DateTimeField(null=True, blank=True)
    department = models.CharField(max_length=32)
    doctor_id = models.IntegerField()
    discharge_note = models.TextField(default="", blank=True)

    class Meta:
        db_table = "records_encounter"
        ordering = ["-id"]
        indexes = [
            models.Index(fields=["patient_id"], name="ix_encounter_patient"),
            models.Index(fields=["bed_id"], name="ix_encounter_bed"),
        ]


class MedicationOrder(models.Model):
    encounter = models.ForeignKey("Encounter", on_delete=models.CASCADE, db_index=False)
    drug_code = models.CharField(max_length=24)
    dose_mcg = models.IntegerField()  # 遗留源字段：TAB* 药品存的是 mg，其余存 mcg
    dose = models.DecimalField(max_digits=12, decimal_places=3)  # 换算后的展示剂量（mg）
    unit = models.CharField(max_length=4)  # 统一换算后应为 'mg'
    ordered_at = models.DateTimeField()
    administered_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, default="pending")  # pending | administered | cancelled

    class Meta:
        db_table = "records_medicationorder"
        ordering = ["id"]
        indexes = [
            models.Index(fields=["encounter_id"], name="ix_medorder_encounter"),
        ]
