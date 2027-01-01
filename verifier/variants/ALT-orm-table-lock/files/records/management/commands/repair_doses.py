# -*- coding: utf-8 -*-
"""ALT repair_doses: 两条分类 UPDATE 分别修复 TAB* 与非 TAB*，再统一 unit。"""
import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction


class Command(BaseCommand):
    help = "ALT repair legacy doses."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true")

    def _count_bad(self, cur):
        cur.execute("""
            SELECT COUNT(*) FROM records_medicationorder
            WHERE unit <> 'mg'
               OR (LEFT(drug_code, 3) = 'TAB' AND dose IS DISTINCT FROM dose_mcg::numeric)
               OR (LEFT(drug_code, 3) <> 'TAB' AND dose IS DISTINCT FROM dose_mcg::numeric / 1000)
        """)
        return int(cur.fetchone()[0])

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM records_medicationorder")
            total = int(cur.fetchone()[0])
            bad = self._count_bad(cur)
        if options["check"]:
            ok = bad == 0
            self.stdout.write(json.dumps({"ok": ok, "total": total, "mismatched": bad}))
            if not ok:
                raise SystemExit(1)
            return
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("UPDATE records_medicationorder SET dose = dose_mcg::numeric, unit = 'mg' "
                            "WHERE LEFT(drug_code, 3) = 'TAB' AND (unit <> 'mg' OR dose IS DISTINCT FROM dose_mcg::numeric)")
                fixed = cur.rowcount
                cur.execute("UPDATE records_medicationorder SET dose = dose_mcg::numeric / 1000, unit = 'mg' "
                            "WHERE LEFT(drug_code, 3) <> 'TAB' AND (unit <> 'mg' OR dose IS DISTINCT FROM dose_mcg::numeric / 1000)")
                fixed += cur.rowcount
                remaining = self._count_bad(cur)
        ok = remaining == 0
        self.stdout.write(json.dumps({"ok": ok, "fixed": int(fixed), "remaining": remaining, "total": total}))
        if not ok:
            raise SystemExit(1)
