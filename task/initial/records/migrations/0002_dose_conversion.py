# -*- coding: utf-8 -*-
"""2026-03 升级窗口：遗留剂量字段 -> 展示剂量换算（错误迁移，F2 诊断证据）。

本迁移在升级窗口中被用于批量换算遗留系统的剂量数据；其逻辑与
records/dose.py（scripts/seed.py 导入路径所用）一致，且同样存在
「TAB* 口服药源值已是 mg，却再次除以 1000」的错误。

修复方向：本迁移的换算规则必须与修正后的 records.dose.convert_dose 一致；
基准环境每次从空库重建，数据由 scripts/seed.py 导入，因此判分以导入后的
数据库状态为准（独立 verifier 直接核对全表剂量不变式）。
"""
from decimal import Decimal

from django.db import migrations


def convert_dosages(apps, schema_editor):
    MedicationOrder = apps.get_model("records", "MedicationOrder")
    # 有缺陷的换算：所有药品一律除以 1000（TAB* 药品源值已是 mg，不应再除）
    for order in MedicationOrder.objects.all():
        order.dose = Decimal(order.dose_mcg) / Decimal(1000)
        order.unit = "mg"
        order.save(update_fields=["dose", "unit"])


class Migration(migrations.Migration):
    dependencies = [("records", "0001_initial")]

    operations = [
        migrations.RunPython(convert_dosages, migrations.RunPython.noop),
    ]
