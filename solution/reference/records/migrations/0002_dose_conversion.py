# -*- coding: utf-8 -*-
"""2026-03 升级窗口：遗留剂量字段 -> 展示剂量换算（修复版）。

原缺陷：对所有药品一律除以 1000，导致 TAB* 口服药（源值已是 mg）被缩小 1000 倍。
修复：TAB* 源值直接作为 mg；其余 mcg 除以 1000；unit 统一为 'mg'。
"""
from django.db import migrations


def convert_dosages(apps, schema_editor):
    schema_editor.execute("""
        UPDATE records_medicationorder
        SET dose = CASE WHEN LEFT(drug_code, 3) = 'TAB'
                        THEN dose_mcg::numeric
                        ELSE dose_mcg::numeric / 1000 END,
            unit = 'mg'
    """)


class Migration(migrations.Migration):
    dependencies = [("records", "0001_initial")]

    operations = [
        migrations.RunPython(convert_dosages, migrations.RunPython.noop),
    ]
