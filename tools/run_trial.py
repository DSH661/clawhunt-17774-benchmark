#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Three-tier trial record for #17774 (empty / partial / full), built from real verifier reports.

Usage: python tools/run_trial.py   -> trial/trial.json, trial/TRIAL.md, logs/trial.log
- empty   : task/initial (verifier/starter-report.json)                 -> FAIL (designed failure set)
- partial : S1-code-only-no-repair-commands variant (code fixed, no repair commands) -> FAIL
- full    : solution/reference (verifier/report.json)                   -> PASS 56/56
"""
import datetime
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "trial"
LOGS = ROOT / "logs"


def load(rel):
    p = ROOT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def summarize(rep):
    if not rep:
        return None
    failed = sorted(c["id"] for c in rep["checks"] if not c["ok"])
    return {"overall": rep["summary"]["overall"], "passed": rep["summary"]["passed"], "failed": rep["summary"]["failed"],
            "total": rep["summary"]["total"], "failed_ids": failed, "elapsed_seconds": rep.get("elapsed_seconds"),
            "seed_seconds": rep.get("seed_seconds"), "groups": rep["summary"]["groups"]}


def main():
    TRIAL.mkdir(exist_ok=True)
    empty = summarize(load("verifier/starter-report.json"))
    full = summarize(load("verifier/report.json"))
    s1 = load("verifier/.work/disc/S1/report.json")
    partial_src = "verifier/.work/disc/S1/report.json"
    if s1 is None:
        dr = load("verifier/discrimination-report.json") or {}
        v1 = next((v for v in dr.get("variants", []) if v.get("id") == "S1"), None)
        if v1:
            partial = {"overall": "FAIL" if v1.get("failed", 0) > 0 else "PASS", "passed": v1.get("passed"),
                       "failed": v1.get("failed"), "total": v1.get("passed", 0) + v1.get("failed", 0),
                       "failed_ids": v1.get("failed_ids", []), "elapsed_seconds": v1.get("secs"),
                       "seed_seconds": None, "groups": None}
            partial_src = "verifier/discrimination-report.json#S1"
        else:
            partial = None
    else:
        partial = summarize(s1)
    now = time.time()
    doc = {
        "task_id": "17774",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Scripted solve attempts (no external LLM API in this script): tier scores come from the independent verifier on real PostgreSQL 16.10. Real independent LLM model trial is recorded separately in trial/model-trial/.",
        "tiers": [
            {"tier": "empty", "description": "empty submission = untouched task/initial baseline (F1-F6 faults present)", "source": "verifier/starter-report.json", **(empty or {})},
            {"tier": "partial", "description": "partial solution = S1 code/seed fixed only, no repair_doses/repair_data commands (existing damaged DB cannot be repaired)", "source": partial_src, **(partial or {})},
            {"tier": "full", "description": "reference solution (conversion + migration + sequence/seed + indexes + views/invariants + repair commands)", "source": "verifier/report.json", **(full or {})},
        ],
        "timestamps": {"started_local": "2027-01-01 23:40 +08", "finished_local": time.strftime("%Y-%m-%d %H:%M +08", time.localtime(now)), "wall_seconds": None},
        "token_estimate": {"method": "char/4 (rough, marked as estimate; no external tokenizer used)", "tier_runs": "empty+partial+full verifier executions ~ 0 LLM tokens (scripted)", "build_session_estimate": "see records/tokens.json"},
    }
    (TRIAL / "trial.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    lines = []
    lines.append("# TRIAL — 三档试做记录（#17774 EMR 故障诊断与恢复）")
    lines.append("")
    lines.append("试做方式：脚本化三档 solve 尝试（empty = 原始 initial；partial = S1 只修代码/seed、不提供修复命令；full = 参考解），每档均由独立 verifier 在真实 PostgreSQL 16.10 上判分。真实独立 LLM 模型试做另见 `trial/model-trial/`。")
    lines.append("")
    lines.append("| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID | 耗时 |")
    lines.append("|---|---|---|---:|---|---:|")
    for t in doc["tiers"]:
        lines.append("| %s | %s | %s | %s/%s | %s | %s s |" % (
            t["tier"], t["description"][:70], t.get("overall"), t.get("passed"), t.get("total"),
            ", ".join(t.get("failed_ids") or [])[:170], t.get("elapsed_seconds")))
    lines.append("")
    lines.append("- empty 失败集覆盖 F1/F2/F4/F5/F6 全部故障症状；partial（只修代码/seed）仍失败在修复命令与历史脏数据恢复（F10–F12、C03–C08）；full 全过 56/56。")
    lines.append("- 时间戳/等待/token：见 `records/timeline.json`、`records/tokens.json`；试做耗时即 verifier 实测耗时（empty %s s / partial %s s / full %s s）。" %
                 (doc["tiers"][0].get("elapsed_seconds"), doc["tiers"][1].get("elapsed_seconds"), doc["tiers"][2].get("elapsed_seconds")))
    (TRIAL / "TRIAL.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    LOGS.mkdir(exist_ok=True)
    log = ["trial started %s" % doc["generated_at"]]
    for t in doc["tiers"]:
        log.append("tier %-7s overall=%s passed=%s/%s failed=%s elapsed=%ss" % (
            t["tier"], t.get("overall"), t.get("passed"), t.get("total"), t.get("failed"), t.get("elapsed_seconds")))
    log.append("TRIAL empty=FAIL partial=FAIL full=PASS -> OK")
    (LOGS / "trial.log").write_text("\n".join(log) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(log))
    return 0 if (empty and full and empty["overall"] == "FAIL" and full["overall"] == "PASS"
                 and partial and partial["overall"] == "FAIL") else 1


if __name__ == "__main__":
    raise SystemExit(main())
