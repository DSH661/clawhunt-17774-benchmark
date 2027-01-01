# -*- coding: utf-8 -*-
"""M4 checkpoint: verifier reports (56/56 vs 24/56) + discrimination + mutation."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib

def main():
    rep = _lib.load("verifier/report.json") or {}
    st = _lib.load("verifier/starter-report.json") or {}
    dr = _lib.load("verifier/discrimination-report.json") or {}
    mr = _lib.load("verifier/mutation-report.json") or {}
    ref_ok = (rep.get("summary") or {}).get("passed") == 56 and (rep.get("summary") or {}).get("failed") == 0
    st_ok = (st.get("summary") or {}).get("passed") == 24 and (st.get("summary") or {}).get("failed") == 32
    disc_ok = dr.get("ok") is True and len(dr.get("variants") or []) == 9
    mut_ok = mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0
    _lib.finish("M4", "verifier + discrimination + mutation", ref_ok and st_ok and disc_ok and mut_ok,
                {"ref": rep.get("summary"), "starter": st.get("summary"), "disc": dr.get("ok"), "mut": [mr.get("killed"), mr.get("alive")]})
if __name__ == "__main__":
    main()
