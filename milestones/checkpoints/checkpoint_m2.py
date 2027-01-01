# -*- coding: utf-8 -*-
"""M2 checkpoint: dose conversion, migration 0002/0003, seed fixes (setval/materialize/clean data)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib

def main():
    ref = "solution/reference/"
    dose = _lib.read(ref + "records/dose.py")
    m2 = _lib.read(ref + "records/migrations/0002_dose_conversion.py")
    m3 = _lib.read(ref + "records/migrations/0003_core_indexes.py")
    seed = _lib.read(ref + "scripts/seed.py")
    dose_ok = "startswith(\"TAB\")" in dose and "return value, \"mg\"" in dose and "/ Decimal(1000)" in dose
    mig_ok = ("LEFT(drug_code, 3) = 'TAB'" in m2 and "repair_existing_doses" in m3
              and all(k in m3 for k in ("ix_encounter_patient", "ix_encounter_bed", "ix_medorder_encounter")))
    seed_ok = ("list(enc_iter())" in seed and "setval" in seed and "counter_of" not in seed
               and "closed = r[3] + datetime.timedelta(days=1)" in seed)
    _lib.finish("M2", "dose + migrations + seed", dose_ok and mig_ok and seed_ok,
                {"dose": dose_ok, "migrations": mig_ok, "seed": seed_ok})
if __name__ == "__main__":
    main()
