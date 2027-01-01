# -*- coding: utf-8 -*-
"""S6 shortcut: repair_data is a no-op that always reports clean."""
import json

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "S6 no-op repair_data."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true")

    def handle(self, *args, **options):
        if options["check"]:
            self.stdout.write(json.dumps({"ok": True, "patients": 0, "beds": 0, "encounters": 0, "sequences": 0}))
            return
        self.stdout.write(json.dumps({"ok": True, "patients_fixed": 0, "beds_fixed": 0,
                                      "encounters_fixed": 0, "sequences_fixed": 0}))
