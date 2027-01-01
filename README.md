# #17774 — 医疗 EMR·故障诊断与恢复（Harbor 超长程基准题包）

一个完整、自包含的 **Harbor** 基准任务包：**医疗 EMR · 故障诊断与恢复 · 困难**（来源订单 ClawHunt #17774 / `#08761`）。
把「2026-03 升级窗口」后多故障并发的 Django 5.2 + PostgreSQL 16 EMR 生产快照（25,000 患者 / 124,498 就诊 / 1,244,984 用药医嘱 / 80 床位）诊断并恢复：
剂型换算与历史迁移事故（TAB* 源值已是 mg 却被再除 1000）、4 张表序列错位、入院/出院 AB-BA 死锁、DEBUG=True + statement_timeout=350、三个外键缺索引、患者/床位/出院时间冗余列与历史数据不一致；
交付幂等 `repair_doses` / `repair_data` 管理命令（支持 `--check`）恢复已脏生产库——同时保持 8 个 HTTP 接口契约与 14 条遗留契约测试不变，直到独立判分器 **56/56** 通过。

## 包结构与四件套

| 部分 | 路径 | 内容 |
|---|---|---|
| **Harbor 入口** | `task.toml`、`instruction.md`、`environment/Dockerfile`、`solution/solve.sh`、`tests/test.sh` | 题元数据、任务指令、环境镜像（参考，未在本机执行）、参考解/判分入口 |
| **task 题** | `task/TASK.md`、`task/docs/{BASELINE,DIAGNOSIS,repro}.md`、`task/initial/` | 完整规格、故障/不变式/恢复命令契约；基线实测与诊断；可运行 initial（Django 工程、故障快照、14 条遗留契约测试、确定性数据生成/导入/bench） |
| **solution 参考解** | `solution/DESIGN.md`、`solution/BENCHMARKS.md`、`solution/reference/`、`solution/reference-solution.patch` | 修复 dose/migration 0002/0003/seed/views/settings/models，新增 `repair_doses`/`repair_data`；patch 可 `git apply` 到 initial 并逐字节一致 |
| **verifier 判分** | `verifier/run_verifier.py`、`verifier/oracle.py`、`verifier/goldens.json`、`verifier/check_discrimination.py`、`verifier/variants/`、`verifier/{report,starter-report,discrimination-report,mutation-report}.json` | 独立黑盒判分 56 项（G 12 / E 10 / F 12 / R 8 / S 6 / C 8）；9 个判别变体（ALT + S1–S8）；12 个逻辑变异体 |
| **Harbor 附加件** | `milestones/`（M1–M5 + DAG + 5 检查点）、`records/`（时间戳/等待/token）、`trial/`（三档试做 + 真实独立模型试做 `model-trial/`）、`audit/`（16 项反作弊） | 满足「里程碑拆解+依赖图+检查点、时间戳/等待时长/token 记录、模型试做、反作弊审计」 |
| **溯源** | `LICENSE`（MIT + 中英双语 AI 训练/评测/改写授权）、`SOURCES.md`、`THIRD-PARTY.md`、`UNIQUENESS.md`、`rubric.md/json`（30 项）、`tools/`、`logs/`、`MANIFEST.sha256`、`package-report.json` | 原创 + 合成数据声明、100 分 rubric（是/否）、原始日志、SHA-256 清单 |

## 结果速查（全部真实实测）

| 目标 | 结果 | 分组 G/E/F/R/S/C | 耗时 |
|---|---|---|---:|
| `solution/reference` | **56/56 PASS** | G 12/12 · E 10/10 · F 12/12 · R 8/8 · S 6/6 · C 8/8 | 45.2 s（seed 13.7 s） |
| `task/initial`（空提交） | **24/56 FAIL**（32 项设计失败） | G 9/12 · E 3/10 · F 1/12 · R 6/8 · S 5/6 · C 0/8 | 94.7 s（seed 13.8 s） |
| ALT（第二套正确实现） | **56/56 PASS** | 全组 | 22.3 s |
| S1–S8（偷懒变体） | **全部 FAIL 且命中 must_fail** | 见 `verifier/discrimination-report.json` | — |
| M01–M12（变异体） | **12/12 killed** | 见 `verifier/mutation-report.json` | — |
| 独立模型试做（`trial/model-trial/`，`opencode-go/deepseek-v4.1-flash`，新会话） | **56/56**（失败 0） | G 12/12 · E 10/10 · F 12/12 · R 8/8 · S 6/6 · C 8/8 | 判分 36.0 s；试做 41 条消息/60 工具调用 |

## 一分钟验证

```powershell
$env:PYTHONUTF8="1"; $env:EMR_DB_HOST="127.0.0.1"; $env:EMR_DB_PORT="54330"; $env:EMR_DB_USER="postgres"
python tools\check_package.py --no-write                # 4/4 parts present + manifest ok
python verifier\run_verifier.py --target solution\reference --out verifier\report.json   # 56/56
python verifier\run_verifier.py --target task\initial --out verifier\starter-report.json # 24/56 FAIL
python verifier\check_discrimination.py                 # ALT PASS; S1-S8 FAIL
python tools\mutate_tests.py                            # 12/12 killed
```

## 边界说明
- 造题机无 Docker/make/Harbor 运行器：相关脚本仅静态提供，未在本机执行；全部实测来自原生 PostgreSQL 16.10 + Django 5.2.20 + psycopg 3.3.11。
- 数据 100% 固定种子合成（seed=20270301），无真实患者/隐私/凭证；`scripts/gen_data.py` 与 `tests/legacy/test_contracts.py` 为冻结文件（SHA-256 见 `verifier/goldens.json`）。
- 历史恢复契约：`repair_doses` / `repair_data` 均幂等、支持 `--check` 并在 stdout 输出单行 JSON；验证器会真实损坏数据后检验检测、修复、二次幂等与修复后写入。
