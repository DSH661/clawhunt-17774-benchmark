#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run all #17774 milestone checkpoints sequentially and write logs/milestones.log."""
import subprocess
import sys
import time
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
LOGS = PKG / "logs"
CP = PKG / "milestones" / "checkpoints"


def main():
    LOGS.mkdir(exist_ok=True)
    lines = ["milestones run started %s" % time.strftime("%Y-%m-%d %H:%M:%S")]
    ok_n = 0
    for i in range(1, 6):
        script = CP / ("checkpoint_m%d.py" % i)
        t0 = time.time()
        r = subprocess.run([sys.executable, "-X", "utf8", str(script)], cwd=str(PKG), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=600)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        ok = r.returncode == 0
        ok_n += 1 if ok else 0
        lines.append("[%s] M%d rc=%d %.1fs :: %s" % ("PASS" if ok else "FAIL", i, r.returncode, time.time() - t0, out[-500:]))
        print(lines[-1], flush=True)
    lines.append("milestones: %d/5 checkpoints OK" % ok_n)
    (LOGS / "milestones.log").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(lines[-1])
    return 0 if ok_n == 5 else 1


if __name__ == "__main__":
    sys.exit(main())
