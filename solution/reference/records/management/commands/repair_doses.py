# -*- coding: utf-8 -*-
"""修复历史错误剂量数据（幂等，可 --check）。

用法：
  python manage.py repair_doses          # 按正确规则重算全表错误行，输出 JSON 摘要
  python manage.py repair_doses --check  # 只检查不修改；存在错误行时退出码 1

正确规则：TAB* -> dose = dose_mcg（源值即 mg）；其余 -> dose = dose_mcg / 1000；unit='mg'。
"""
import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction

EXPECTED = "CASE WHEN LEFT(drug_code, 3) = 'TAB' THEN dose_mcg::numeric ELSE dose_mcg::numeric / 1000 END"
MISMATCH = "unit <> 'mg' OR dose IS DISTINCT FROM (" + EXPECTED + ")"


class Command(BaseCommand):
    help = "Repair legacy medication dose/unit rows (idempotent; --check dry-run)."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="only report mismatches; exit 1 if any")

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE " + MISMATCH + ") FROM records_medicationorder")
            total, bad = cur.fetchone()
        if options["check"]:
            ok = int(bad) == 0
            self.stdout.write(json.dumps({"ok": ok, "total": int(total), "mismatched": int(bad)}, ensure_ascii=False))
            if not ok:
                raise SystemExit(1)
            return
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(
                    "UPDATE records_medicationorder SET dose = " + EXPECTED + ", unit = 'mg' WHERE " + MISMATCH
                )
                fixed = cur.rowcount
                cur.execute("SELECT COUNT(*) FILTER (WHERE " + MISMATCH + ") FROM records_medicationorder")
                remaining = int(cur.fetchone()[0])
        ok = remaining == 0
        self.stdout.write(json.dumps({"ok": ok, "fixed": int(fixed), "remaining": remaining, "total": int(total)},
                                     ensure_ascii=False))
        if not ok:
            raise SystemExit(1)
