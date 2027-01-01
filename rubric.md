# Rubric — #17774 医疗 EMR·故障诊断与恢复（是/否判定）

共 30 项，可用 **是/否** 判定，覆盖 **功能**（14）、**定量**（10）、**视觉/文档呈现**（6）。每项给出判定方法与证据路径；全部为「是」时视为交付达标。

| ID | 类别 | 判定项（是/否） | 方法 | 证据 |
|---|---|---|---|---|
| R-F01 | 功能 | TAB* 口服药换算后 dose == dose_mcg 且 unit == 'mg' | 独立 SQL 全表核对 records_medicationorder | verifier/report.json G02 |
| R-F02 | 功能 | 非 TAB 药品换算后 dose == dose_mcg/1000 且 unit == 'mg' | 独立 SQL 全表核对 | verifier/report.json G03 |
| R-F03 | 功能 | POST /api/patients 在 seed 后可成功注册并返回 201 | HTTP POST 实测 + 数据库持久化核对 | verifier/report.json F01 |
| R-F04 | 功能 | POST /api/encounters 在 seed 后可成功创建活跃就诊 | HTTP POST 实测 + 数据库行核对 | verifier/report.json F02 |
| R-F05 | 功能 | POST /api/encounters/<id>/medications 按正确规则换算并持久化 | HTTP POST TAB/INJ 两例 + oracle 对比 | verifier/report.json G10 |
| R-F06 | 功能 | 迁移 0002 对历史遗留行执行条件换算而非一律除以 1000 | 隔离库 0001 -> 插入原始行 -> migrate 核对 | verifier/report.json E09 |
| R-F07 | 功能 | repair_doses --check 能检测历史错误剂量且修复命令幂等 | 模拟 500 行损坏后执行 --check/修复/二次修复 | verifier/report.json C03–C05 |
| R-F08 | 功能 | repair_data 能修复患者计数、床位状态、closed_at 与序列且幂等 | 模拟损坏 + 3 个序列回退后执行 --check/修复/二次修复 | verifier/report.json C06–C08 |
| R-F09 | 功能 | 入院自动出院目标床位原占床者及该患者旧 active，并维护冗余列 | 遗留测试 test_14 + API 流程 + SQL 不变式 | verifier/report.json G/F/S02 |
| R-F10 | 功能 | 出院释放床位（清 current_encounter_id）并同步患者 active_encounter_id | 遗留测试 test_06 + SQL 不变式 | verifier/report.json S02/F04–F07 |
| R-F11 | 功能 | 8 并发入院/出院风暴无 5xx、无死锁、结束后不变式全部为 0 | 8 线程 x 6 对真实 HTTP 请求 | verifier/report.json C01 |
| R-F12 | 功能 | GET /api/ops/audit 返回 200 且 ok=true、四项 violations 全 0 | HTTP 实测（全量 1,244,984 医嘱） | verifier/report.json F08/C02 |
| R-F13 | 功能 | GET /api/ops/boom 返回 JSON 500 错误信封且不泄露堆栈 | HTTP 实测（DEBUG 默认关闭） | verifier/report.json F09 |
| R-F14 | 功能 | 三条外键索引存在且患者就诊/医嘱列表查询计划走索引无 Seq Scan | PostgreSQL 系统目录 + EXPLAIN (FORMAT JSON) | verifier/report.json E01–E10 |
| R-Q01 | 定量 | 固定种子数据量精确为 25,000 患者 / 124,498 就诊 / 1,244,984 医嘱 / 80 床位 | 独立 SQL count(*) 与 gen_data 一致 | verifier/report.json G01 |
| R-Q02 | 定量 | 参考解独立 verifier 通过 56/56 项，失败 0 | verifier/run_verifier.py 全量实测 | verifier/report.json |
| R-Q03 | 定量 | 空提交 task/initial 独立 verifier 通过 24/56 项（32 项设计内失败） | verifier/run_verifier.py 全量实测 | verifier/starter-report.json |
| R-Q04 | 定量 | ALT 第二套正确实现通过 56/56，S1–S8 每个至少 1 项失败且命中 must_fail | verifier/check_discrimination.py 实测 | verifier/discrimination-report.json |
| R-Q05 | 定量 | 12 个逻辑变异体全部 killed（alive=0） | tools/mutate_tests.py 小规模实测 | verifier/mutation-report.json |
| R-Q06 | 定量 | 14 条遗留契约测试参考解全部通过，initial 失败 6 条 | manage.py test tests.legacy 实测 | logs/legacy-tests.log |
| R-Q07 | 定量 | TAB 错误行数基线为 498,002（占全部 1,244,984 医嘱 40.0%） | 独立 SQL 统计 initial seed 结果 | task/docs/BASELINE.md |
| R-Q08 | 定量 | 序列推进后 4 张表 nextval 均大于 max(id) | verifier SQL 核对 pg_sequence 状态 | verifier/report.json F01–F03/C07 |
| R-Q09 | 定量 | 历史上限 drug_code 长度 24，长药名（如 TAB-HYDROCHLOROTHIAZIDE）可导入 | seed 全量实测 + 迁移 0001 检查 | task/docs/repro.md |
| R-Q10 | 定量 | 全量 seed 与 56 项 verifier 端到端耗时在 logs 与 BENCHMARKS 中记录且可复现 | 见 logs/verifier-reference.log、solution/BENCHMARKS.md | solution/BENCHMARKS.md |
| R-V01 | 视觉 | README.md 清晰列出题包结构、结果速查与一分钟验证命令 | 人工检查 README.md 长度与章节 | README.md |
| R-V02 | 视觉 | TASK.md 完整描述 API 契约、不变式、修复命令与禁止条款 | 检查 TASK.md 结构与关键词 | task/TASK.md |
| R-V03 | 视觉 | repair_doses/repair_data 输出单行合法 JSON 且字段名与 TASK 一致 | 解析命令 stdout JSON | verifier/report.json F10/C03/C06 |
| R-V04 | 视觉 | DESIGN.md 与 BENCHMARKS.md 可读呈现根因、修复与实测数字 | 检查文件长度、章节与数字 | solution/DESIGN.md |
| R-V05 | 视觉 | rubric.md 与 rubric.json 逐项对应且明确是/否判定与证据 | 脚本核对 30 项 id/category | rubric.md |
| R-V06 | 视觉 | logs/ 保留原始输出（回归、判分、变异、试做、里程碑、复现）可追溯 | 目录与文件内容检查 | logs/ |

## 判定口径
- **功能**：以独立 verifier 的黑盒 HTTP/SQL/系统目录检查为准，不读取实现细节；参考解必须 56/56，ALT 必须 56/56。
- **定量**：所有数字来自真实 PostgreSQL 16.10 实测日志与报告，不使用估算；数据规模固定种子 20270301。
- **视觉**：面向交付读者的文档/JSON/日志可读性与一致性，人工按文件内容给出是/否。
