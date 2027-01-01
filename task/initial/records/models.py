"""安泰医疗 EMR 数据模型（initial：生产故障快照版本）。

故障标注：
  F5 索引缺失：三个外键列（Encounter.patient_id / Encounter.bed_id /
     MedicationOrder.encounter_id）在升级窗口中被建为「无索引外键」（db_index=False），
     对应热路径查询退化为全表扫描（Seq Scan）。
  F6 数据不一致（应用侧）：Patient.encounter_count / active_encounter_id、
     Bed.status / current_encounter_id 为反规范化冗余列，但当前视图代码不再维护它们
     （见 records/views.py），任何新入院/出院都会制造新的不一致。
"""
from django.db import models


class Patient(models.Model):
    mrn = models.CharField(max_length=24, unique=True)
    name = models.CharField(max_length=64)
    gender = models.CharField(max_length=1)  # M / F
    birth_date = models.DateField()
    encounter_count = models.IntegerField(default=0)          # 反规范化冗余（F6：视图不维护）
    active_encounter_id = models.IntegerField(null=True, blank=True)  # 反规范化冗余（F6）
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "records_patient"
        ordering = ["id"]


class Bed(models.Model):
    code = models.CharField(max_length=16, unique=True)
    room = models.CharField(max_length=16)
    status = models.CharField(max_length=8, default="free")   # free | occupied（F6：视图维护有 bug）
    current_encounter_id = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = "records_bed"
        ordering = ["id"]


class Encounter(models.Model):
    patient = models.ForeignKey("Patient", on_delete=models.CASCADE, db_index=False)  # F5
    bed = models.ForeignKey("Bed", on_delete=models.SET_NULL, null=True, blank=True, db_index=False)  # F5
    admit_at = models.DateTimeField()
    status = models.CharField(max_length=12, default="active")  # active | discharged
    closed_at = models.DateTimeField(null=True, blank=True)
    department = models.CharField(max_length=32)
    doctor_id = models.IntegerField()
    discharge_note = models.TextField(default="", blank=True)

    class Meta:
        db_table = "records_encounter"
        ordering = ["-id"]


class MedicationOrder(models.Model):
    encounter = models.ForeignKey("Encounter", on_delete=models.CASCADE, db_index=False)  # F5
    drug_code = models.CharField(max_length=24)
    dose_mcg = models.IntegerField()  # 遗留源字段：TAB* 药品存的是 mg，其余存 mcg（见 records/dose.py）
    dose = models.DecimalField(max_digits=12, decimal_places=3)  # 换算后的展示剂量（mg）
    unit = models.CharField(max_length=4)  # 统一换算后应为 'mg'
    ordered_at = models.DateTimeField()
    administered_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=12, default="pending")  # pending | administered | cancelled

    class Meta:
        db_table = "records_medicationorder"
        ordering = ["id"]
