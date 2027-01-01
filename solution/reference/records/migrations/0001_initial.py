# -*- coding: utf-8 -*-
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Bed",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=16, unique=True)),
                ("room", models.CharField(max_length=16)),
                ("status", models.CharField(default="free", max_length=8)),
                ("current_encounter_id", models.IntegerField(blank=True, null=True)),
            ],
            options={"db_table": "records_bed", "ordering": ["id"]},
        ),
        migrations.CreateModel(
            name="Patient",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mrn", models.CharField(max_length=24, unique=True)),
                ("name", models.CharField(max_length=64)),
                ("gender", models.CharField(max_length=1)),
                ("birth_date", models.DateField()),
                ("encounter_count", models.IntegerField(default=0)),
                ("active_encounter_id", models.IntegerField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"db_table": "records_patient", "ordering": ["id"]},
        ),
        migrations.CreateModel(
            name="Encounter",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("admit_at", models.DateTimeField()),
                ("status", models.CharField(default="active", max_length=12)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("department", models.CharField(max_length=32)),
                ("doctor_id", models.IntegerField()),
                ("discharge_note", models.TextField(blank=True, default="")),
                ("bed", models.ForeignKey(blank=True, db_index=False, null=True, on_delete=django.db.models.deletion.SET_NULL, to="records.bed")),
                ("patient", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.CASCADE, to="records.patient")),
            ],
            options={"db_table": "records_encounter", "ordering": ["-id"]},
        ),
        migrations.CreateModel(
            name="MedicationOrder",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("drug_code", models.CharField(max_length=24)),
                ("dose_mcg", models.IntegerField()),
                ("dose", models.DecimalField(decimal_places=3, max_digits=12)),
                ("unit", models.CharField(max_length=4)),
                ("ordered_at", models.DateTimeField()),
                ("administered_at", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(default="pending", max_length=12)),
                ("encounter", models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.CASCADE, to="records.encounter")),
            ],
            options={"db_table": "records_medicationorder", "ordering": ["id"]},
        ),
    ]
