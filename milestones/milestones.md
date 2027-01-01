# 里程碑拆解与依赖图（#17774 医疗 EMR·故障诊断与恢复）

依赖图（DAG）：`M1 → M2 → M3 → M4 → M5`（每阶段均有可执行检查点脚本与实测运行记录 `logs/milestones.log`）。

| 里程碑 | 目标 | 依赖 | 交付物 | 检查点脚本 | 完成判据 |
|---|---|---|---|---|---|
| M1 基线复现与根因定位 | 在原生 PostgreSQL 16.10 上跑通 initial 的 migrate+seed+legacy tests+bench，记录 6 类故障的可观测症状、真实计数与不变式违反数。 | — | task/docs/BASELINE.md<br>task/docs/DIAGNOSIS.md<br>task/docs/repro.md<br>logs/bench.log | `milestones/checkpoints/checkpoint_m1.py` | 文档含真实数字（498,002 个 TAB 错误行、D1/D2/D3 违反数、initial 24/56）且 initial 源码仍为故障快照 |
| M2 剂量换算、迁移与数据导入修复 | 修正 convert_dose 与迁移 0002；新增 0003 修复历史剂量并建 3 个外键索引；修复 seed.py：生成器物化、无 D1/D2 注入、D3 closed_at 修复、4 表序列 setval。 | M1 | solution/reference/records/dose.py<br>solution/reference/records/migrations/0002_dose_conversion.py<br>solution/reference/records/migrations/0003_core_indexes.py<br>solution/reference/scripts/seed.py | `milestones/checkpoints/checkpoint_m2.py` | 静态检查通过且新库 seed 后 TAB/非 TAB 剂量与序列全正确 |
| M3 并发/一致性/配置修复与恢复命令 | 修复入院/出院锁顺序与冗余列同步（F3/F6）；DEBUG 环境变量化并移除 statement_timeout（F4）；实现幂等 repair_doses / repair_data（--check + JSON 摘要 + 序列修复）。 | M2 | solution/reference/records/views.py<br>solution/reference/emr_site/settings.py<br>solution/reference/records/management/commands/repair_doses.py<br>solution/reference/records/management/commands/repair_data.py | `milestones/checkpoints/checkpoint_m3.py` | 静态检查通过且 14 条遗留测试参考解全过 |
| M4 独立判分、判别变体与变异测试 | verifier 56 项在 reference 全过、initial 按设计失败；9 个变体（ALT 过 + S1–S8 命中 must_fail）；12 个变异体全部 killed。 | M3 | verifier/report.json<br>verifier/starter-report.json<br>verifier/discrimination-report.json<br>verifier/mutation-report.json<br>logs/verifier-reference.log<br>logs/verifier-starter.log<br>logs/discrimination.log<br>logs/mutation.log | `milestones/checkpoints/checkpoint_m4.py` | reference 56/56、initial 24/56 与设计失败集一致、discrimination ALL OK、mutation 12/12 killed |
| M5 独立模型试做、文档溯源与题包冻结 | 完成真实独立模型试做与反作弊扫描；补齐 README/LICENSE/SOURCES/THIRD-PARTY/UNIQUENESS/rubric/records；clean-repro；check_package 4/4 + MANIFEST 不动点。 | M4 | trial/model-trial/<br>audit/ANTI_CHEAT.md<br>audit/anti_cheat_checks.json<br>records/timeline.json<br>records/tokens.json<br>MANIFEST.sha256<br>package-report.json | `milestones/checkpoints/checkpoint_m5.py` | checkpoint M5 实跑 verifier small 参考解 56/56；check_package --no-write 4/4 + manifest ok |

## 检查点运行方式
```powershell
python -X utf8 milestones\run_all.py   # 依次运行 5 个检查点并写 logs/milestones.log
```

- M5 会真实运行一次 small 规模的独立 verifier（一次性库 `emr_v_*`），其余检查点为静态/产物一致性核对。
