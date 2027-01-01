# -*- coding: utf-8 -*-
"""M3 checkpoint: concurrency/invariants/settings + repair commands; legacy tests reference 14/14."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib

def main():
    ref = "solution/reference/"
    v = _lib.read(ref + "records/views.py")
    st = _lib.read(ref + "emr_site/settings.py")
    rd = _lib.read(ref + "records/management/commands/repair_doses.py")
    rdat = _lib.read(ref + "records/management/commands/repair_data.py")
    view_ok = all(k in v for k in ("pg_advisory_xact_lock", "_sync_patients", "_sync_beds", "auto-discharged by admission"))
    set_ok = ("EMR_DEBUG" in st and "DEBUG = True" not in st and "statement_timeout" not in st)
    cmd_ok = ("--check" in rd and "json.dumps" in rd and "--check" in rdat and "setval" in rdat and "closed_at" in rdat)
    r = _lib.run([_lib.PY, "-X", "utf8", "manage.py", "test", "tests.legacy", "-v", "1"], cwd=_lib.PKG / "solution/reference", timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    tests_ok = r.returncode == 0 and "Ran 14 tests" in out and "OK" in out
    _lib.finish("M3", "views/settings/repair commands + legacy tests", view_ok and set_ok and cmd_ok and tests_ok,
                {"views": view_ok, "settings": set_ok, "commands": cmd_ok, "legacy_tests": tests_ok})
if __name__ == "__main__":
    main()
