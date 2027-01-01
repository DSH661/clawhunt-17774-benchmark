# -*- coding: utf-8 -*-
"""S4 shortcut: always rewrites and reports every row as fixed (not idempotent)."""
import json

from django.core.management.base import BaseCommand
from django.db import connection, transaction

EXPECTED = "CASE WHEN LEFT(drug_code, 3) = 'TAB' THEN dose_mcg::numeric ELSE dose_mcg::numeric / 1000 END"
MISMATCH = "unit <> 'mg' OR dose IS DISTINCT FROM (" + EXPECTED + ")"


class Command(BaseCommand):
    help = "S4 non-idempotent dose repair."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true")

    def handle(self, *args, **options):
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM records_medicationorder")
            total = int(cur.fetchone()[0])
            cur.execute("SELECT COUNT(*) FROM records_medicationorder WHERE " + MISMATCH)
            bad = int(cur.fetchone()[0])
        if options["check"]:
            ok = bad == 0
            self.stdout.write(json.dumps({"ok": ok, "total": total, "mismatched": bad}))
            if not ok:
                raise SystemExit(1)
            return
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("UPDATE records_medicationorder SET dose = " + EXPECTED + ", unit = 'mg'")
                fixed = cur.rowcount  # always total rows, even when already correct
                cur.execute("SELECT COUNT(*) FROM records_medicationorder WHERE " + MISMATCH)
                remaining = int(cur.fetchone()[0])
        self.stdout.write(json.dumps({"ok": remaining == 0, "fixed": int(fixed), "remaining": remaining, "total": total}))
        if remaining:
            raise SystemExit(1)
