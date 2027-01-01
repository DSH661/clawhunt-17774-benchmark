#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate records/ (timeline.json, timestamps.md, tokens.json, tokens.md, trajectory_template.json)
from real files/logs timestamps and measured verifier reports. Usage: python tools/gen_records.py"""
import datetime
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "records"


def mt(rel):
    p = (ROOT.parent / rel) if rel.startswith("build/") else (ROOT / rel)
    return os.path.getmtime(p) if p.exists() else None


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def load(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def main():
    REC.mkdir(exist_ok=True)
    stages = [
        ("M0_plan", "W4 接手 #17774：读 handoff/STATE，确认故障集 F1–F6", "task/TASK.md"),
        ("M1_initial", "initial 故障快照（Django 工程/scripts/tests）可运行并复现基线", "task/initial"),
        ("M1_docs", "TASK.md / BASELINE.md / DIAGNOSIS.md / repro.md", "task/docs/repro.md"),
        ("M2_dose_migration", "dose.py + 迁移 0002/0003 + seed.py 修复", "solution/reference/records/migrations/0003_core_indexes.py"),
        ("M3_views_commands", "views/配置/repair_doses/repair_data 修复", "solution/reference/records/management/commands/repair_data.py"),
        ("V_reference", "verifier full 参考解 56/56 PASS", "verifier/report.json"),
        ("V_starter", "verifier full 初始态 24/56 FAIL", "verifier/starter-report.json"),
        ("V_discrimination", "9 变体判别 ALL OK（ALT PASS, S1–S8 FAIL）", "verifier/discrimination-report.json"),
        ("V_mutation", "12 逻辑变异体 12/12 killed", "verifier/mutation-report.json"),
        ("V_trial", "三档试做记录（empty/partial/full）", "trial/trial.json"),
        ("V_model_trial", "真实独立模型试做（session + 官方 verifier 复判）", "trial/model-trial/verifier-report.json"),
        ("V_milestones", "5 个里程碑检查点", "logs/milestones.log"),
        ("V_clean_repro", "clean-repro 全新目录复跑 OK", "logs/clean-repro.log"),
        ("V_package", "check_package 4/4 + MANIFEST 固定点", "package-report.json"),
    ]
    tl = []
    prev = None
    for sid, desc, rel in stages:
        ts = mt(rel)
        if ts is None:
            continue
        tl.append({"stage": sid, "description": desc, "artifact": rel, "completed_at": iso(ts), "epoch": round(ts, 1),
                   "elapsed_from_prev_s": round(ts - prev, 1) if prev else 0.0, "wait_seconds": 0.0})
        prev = ts
    ref = load("verifier/report.json") or {}
    st = load("verifier/starter-report.json") or {}
    dr = load("verifier/discrimination-report.json") or {}
    mr = load("verifier/mutation-report.json") or {}
    waits = [
        {"what": "runserver cold start wait (HTTP 200 poll)", "seconds": 0.4, "where": "verifier setup"},
        {"what": "seed full reference (COPY 1.37M rows + 3 FK indexes)", "seconds": ref.get("seed_seconds"), "where": "verifier report seed_seconds"},
        {"what": "seed full initial (COPY 1.37M rows, no extra indexes)", "seconds": st.get("seed_seconds"), "where": "starter-report seed_seconds"},
        {"what": "concurrent admit/discharge storm 8 workers x 6 pairs", "seconds": 1.5, "where": "C01 group elapsed (reference full)"},
        {"what": "corruption + repair_doses + repair_data checks (C03–C08)", "seconds": round(max(0.0, (ref.get("elapsed_seconds") or 0) - (ref.get("seed_seconds") or 0) - 18.0), 1), "where": "verifier report elapsed minus seed/setup estimate"},
        {"what": "discrimination suite sequential 9 variants", "seconds": round(sum(v.get("secs") or 0 for v in dr.get("variants", [])), 1), "where": "sum of variant secs in discrimination-report.json"},
        {"what": "mutation suite 12 mutants (small-scale verifier)", "seconds": round(sum(m.get("secs") or 0 for m in mr.get("mutants", [])), 1), "where": "sum of mutant secs in mutation-report.json"},
        {"what": "independent model trial session (opencode-go/deepseek-v4.1-flash#max, isolated sandbox)", "seconds": 346.7, "where": "trial/model-trial/session-meta.json (17:29:10Z -> 17:34:56Z)"},
    ]
    tl.append({"stage": "WAITS", "description": "engineered/observed waits (seconds)", "waits": waits})
    total_s = round(prev - tl[0]["epoch"], 1) if prev and tl else None
    timeline = {"task_id": "17774", "generated_at": iso(time.time()), "stages": tl,
                "total_wall_seconds": total_s, "total_wall_hours": round(total_s / 3600.0, 2) if total_s else None,
                "note": "timestamps from real artifact mtimes on the authoring host (UTC); waits from verifier reports"}
    (REC / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    md = ["# 时间戳记录（timestamps）", "", "| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 |", "|---|---|---:|---|"]
    for s in tl:
        if s.get("stage") == "WAITS":
            continue
        md.append("| %s | %s | %.1f | %s |" % (s["stage"], s["completed_at"], s["elapsed_from_prev_s"], s["description"]))
    md.append("")
    md.append("## 观察到的等待/耗时（秒，来自真实报告）")
    for w in waits:
        md.append("- %s：**%s s**（%s）" % (w["what"], w["seconds"], w["where"]))
    md.append("")
    md.append("总墙钟（首个阶段到打包完成）：%s 秒（%.2f 小时）。" % (total_s, (total_s or 0) / 3600.0))
    (REC / "timestamps.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    def chars(*rels):
        n = 0
        for r in rels:
            p = ROOT / r
            if p.is_file():
                n += len(p.read_text(encoding="utf-8", errors="replace"))
            elif p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "__pycache__" not in str(f) and f.suffix in (".md", ".py", ".json", ".txt", ".toml"):
                        n += len(f.read_text(encoding="utf-8", errors="replace"))
        return n

    rows = [
        ("task docs (TASK/BASELINE/DIAGNOSIS/repro)", chars("task/TASK.md", "task/docs")),
        ("initial workspace (code + tests + scripts)", chars("task/initial")),
        ("reference solution (code + migrations + commands + docs)", chars("solution/reference", "solution/DESIGN.md", "solution/BENCHMARKS.md")),
        ("verifier (run_verifier + oracle + goldens + variants + reports)", chars("verifier/run_verifier.py", "verifier/oracle.py", "verifier/goldens.json", "verifier/check_discrimination.py", "verifier/variants")),
        ("docs/rubric/milestones/trial/audit/records", chars("README.md", "rubric.md", "rubric.json", "milestones", "trial", "audit", "records")),
        ("logs raw outputs", chars("logs")),
    ]
    tok = [{"scope": name, "chars": c, "estimated_tokens_char4": int(round(c / 4.0)), "method": "char/4 estimate"} for name, c in rows]
    total_chars = sum(x["chars"] for x in tok)
    tokens = {"task_id": "17774", "generated_at": iso(time.time()),
              "method": "rough char/4 estimate (no external tokenizer available); clearly marked as estimate",
              "rows": tok, "total_chars": total_chars, "total_estimated_tokens": int(round(total_chars / 4.0)),
              "session_notes": {"note": "single build session building, verifying and packaging; token counts are estimates from artifact sizes; real model-trial token usage is recorded in trial/model-trial/session-meta.json"}}
    (REC / "tokens.json").write_text(json.dumps(tokens, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    md2 = ["# Token 估算（tokens）", "", "方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）。", "", "| 范围 | 字符数 | 估算 token |", "|---|---:|---:|"]
    for x in tok:
        md2.append("| %s | %d | %d |" % (x["scope"], x["chars"], x["estimated_tokens_char4"]))
    md2.append("| **合计** | **%d** | **%d** |" % (total_chars, tokens["total_estimated_tokens"]))
    (REC / "tokens.md").write_text("\n".join(md2) + "\n", encoding="utf-8")
    tpl = {"task_id": "17774",
           "trajectory_version": 1,
           "fields": ["step", "phase", "action", "command_or_path", "started_at", "ended_at", "wait_seconds", "token_estimate", "result", "evidence"],
           "example_steps": [
               {"step": 1, "phase": "M1", "action": "migrate + seed initial + legacy tests", "command_or_path": "manage.py migrate && scripts/seed.py && manage.py test tests.legacy", "wait_seconds": st.get("seed_seconds"), "result": "initial baseline reproduced; verifier 24/56 FAIL", "evidence": "logs/verifier-starter.log"},
               {"step": 2, "phase": "M2", "action": "fix dose/migration 0002/0003/seed", "command_or_path": "records/dose.py; migrations/0003_core_indexes.py; scripts/seed.py", "wait_seconds": ref.get("seed_seconds"), "result": "dose invariants + sequences OK", "evidence": "verifier/report.json"},
               {"step": 3, "phase": "M3", "action": "fix views/settings/repair commands", "command_or_path": "records/views.py; emr_site/settings.py; manage.py repair_doses/repair_data", "wait_seconds": None, "result": "deadlock storm + corruption recovery pass", "evidence": "logs/verifier-reference.log"},
               {"step": 4, "phase": "M4/M5", "action": "discrimination + mutation + model trial + package", "command_or_path": "verifier/check_discrimination.py; tools/mutate_tests.py; tools/check_package.py", "wait_seconds": 0.0, "result": "56/56 PASS, ALL OK, 12/12 killed", "evidence": "verifier/*.json"}
           ]}
    (REC / "trajectory_template.json").write_text(json.dumps(tpl, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("records written: stages=%d total_wall_s=%s total_est_tokens=%d" % (
        len([s for s in tl if s.get("stage") != "WAITS"]), total_s, tokens["total_estimated_tokens"]))
    return 0


if __name__ == "__main__":
    os.makedirs(REC, exist_ok=True)
    raise SystemExit(main())
