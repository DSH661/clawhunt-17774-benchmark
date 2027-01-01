# -*- coding: utf-8 -*-
"""修复迁移：修复历史剂量数据并补齐三个外键列索引。

1) RunPython：对升级窗口中已按错误规则写入的剂量做一次幂等纠正（TAB* 保持 mg，
   其余 mcg/1000，unit='mg'）。对空库/已正确数据为零变更。
2) AddIndex：records_encounter(patient_id)、records_encounter(bed_id)、
   records_medicationorder(encounter_id) —— 修复 F5 缺索引。
"""
from django.db import migrations, models


def repair_existing_doses(apps, schema_editor):
    schema_editor.execute("""
        UPDATE records_medicationorder
        SET dose = CASE WHEN LEFT(drug_code, 3) = 'TAB'
                        THEN dose_mcg::numeric
                        ELSE dose_mcg::numeric / 1000 END,
            unit = 'mg'
        WHERE unit <> 'mg'
           OR dose <> CASE WHEN LEFT(drug_code, 3) = 'TAB'
                           THEN dose_mcg::numeric
                           ELSE dose_mcg::numeric / 1000 END
    """)


class Migration(migrations.Migration):
    dependencies = [("records", "0002_dose_conversion")]

    operations = [
        migrations.RunPython(repair_existing_doses, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["patient_id"], name="ix_encounter_patient"),
        ),
        migrations.AddIndex(
            model_name="encounter",
            index=models.Index(fields=["bed_id"], name="ix_encounter_bed"),
        ),
        migrations.AddIndex(
            model_name="medicationorder",
            index=models.Index(fields=["encounter_id"], name="ix_medorder_encounter"),
        ),
    ]
