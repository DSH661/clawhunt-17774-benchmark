# -*- coding: utf-8 -*-
"""M1 checkpoint: baseline diagnosis/docs present with real numbers; initial stays broken snapshot."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib

def main():
    base = _lib.read("task/docs/BASELINE.md")
    diag = _lib.read("task/docs/DIAGNOSIS.md")
    repro = _lib.read("task/docs/repro.md")
    dose_i = _lib.read("task/initial/records/dose.py")
    set_i = _lib.read("task/initial/emr_site/settings.py")
    docs_ok = (len(base) > 800 and len(diag) > 800 and len(repro) > 600
               and "498,002" in base and "24/56" in base and "F1" in diag and "F6" in diag)
    initial_ok = ('return Decimal(dose_mcg) / Decimal(1000), "mg"' in dose_i
                  and "startswith(\"TAB\")" not in dose_i
                  and "DEBUG = True" in set_i and "statement_timeout=350" in set_i)
    _lib.finish("M1", "baseline diagnosis & docs", docs_ok and initial_ok,
                {"docs": docs_ok, "initial_snapshot_broken": initial_ok})
if __name__ == "__main__":
    main()
