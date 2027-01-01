# 反作弊审计（ANTI_CHEAT）#17774

1. 判分器不 import 目标实现：`verifier/run_verifier.py` 与 `verifier/oracle.py` 仅使用标准库 + psycopg，从不 `import records` / `emr_site`；目标仅作为子进程（`manage.py migrate/seed/runserver/repair_doses/repair_data`）与 HTTP 服务被黑盒调用。
2. 一次性数据库：每次判分创建 `emr_v_<pid>_<rand>` 与 `emr_m_<pid>_<rand>` 库，结束后 `DROP DATABASE ... WITH (FORCE)` 并删除临时拷贝目录（`EMR_VERIFY_KEEP=1` 仅用于调试）。
3. 独立 oracle：期望值由 `oracle.py` 用独立 SQL 复算（患者分页/详情、就诊、医嘱、剂量），零容差对比 API JSON 与系统目录/EXPLAIN，不读取目标实现代码。
4. 动态夹具：`pick_fixtures()` 从实际 seed 数据中选择患者/就诊/TAB 医嘱/active 就诊/pending 医嘱/已出院就诊（不硬编码 id）。
5. 数据确定性：`scripts/gen_data.py` 固定种子 20270301 + 内置 golden 计数与冻结 SHA-256（`verifier/goldens.json`）；`tests/legacy/test_contracts.py` 与 `scripts/gen_data.py` 在 target 中必须与 initial 逐字节一致（verifier S05 直接校验 SHA-256 与 14 条测试计数）。
6. 空提交必败：`task/initial` 判分 24/56 FAIL（32 项设计内失败：G02/G10/G12、E01–E05/E09/E10、F01–F06/F08–F12、R01/R05、S02、C01–C08）。
7. 偷懒变体必败：S1 只修代码无修复命令、S2 只修数据不修换算、S3 迁移 0002 仍错、S4 修复非幂等、S5 漏序列修复、S6 repair_data 空实现、S7 只特判 TAB-ASPIRIN、S8 视图不维护冗余列——各自命中 must_fail（详见 `verifier/discrimination-report.json`）。
8. 第二套正确实现可过：ALT（表锁 + ORM 同步 + 乘法换算 + 分类 UPDATE 修复）56/56 PASS。
9. 变异测试：12 个逻辑/契约变异体 12/12 killed（`tools/mutate_tests.py`，小规模快速判分）；覆盖 dose/migration/seed/views/settings/repair_doses 核心逻辑。
10. 目标工作区不被污染：判分在 `shutil.copytree` 的临时副本上执行，原 target 目录只读。
11. 无外部网络/服务：判分只访问 `127.0.0.1` 上的目标 runserver 与本地 PostgreSQL。
12. 无凭证/密钥/隐私：源码无 token/私钥；数据 100% 合成（虚构姓名/科室/药品/剂量，无真实 PII）。
13. 报告完备：reference/starter/discrimination/mutation 四份报告 id 齐全（56 项、无重复），逐项 evidence 可追溯。
14. 原始日志留证：`logs/` 保存 verifier-reference/starter、bench、discrimination、mutation、trial、milestones、legacy-tests、clean-repro、check_package 原始输出。
15. 历史脏数据恢复不可伪造：判分器在一次性库中真实执行 SQL 损坏（500 行剂量 + 25 患者/10 床位/5 就诊/3 序列）后调用目标修复命令，核对 `--check` 检测、修复计数、二次幂等、SQL 不变式与修复后 HTTP 写入。

程序化核对见 `audit/anti_cheat_checks.json`（`python tools/run_anti_cheat.py` 重新生成）。

## 独立模型试做反作弊审计

- 独立会话与沙箱隔离：真实独立模型试做（`trial/model-trial/`）在隔离沙箱 `trials/17774/model-trial-1` 中运行，只含 `instruction.md`、`task/TASK.md`、`task/docs/*`、`workspace/`（= `task/initial` 副本）；沙箱内没有 `solution/`、`verifier/`、`oracle.py`、报告或其它订单产物；prompt 明确只读写沙箱、禁止联网/新依赖、仅允许自有 PostgreSQL 库 `emr_trial_17774_*`。
- 静态扫描（`trial/model-trial/safety-scan.json`，脚本 `scan_transcript.py`）逐条检查所有工具调用路径、shell 命令与写入内容：沙箱外访问、禁止路径、联网、非允许依赖、冻结文件改动均应为 0；具体数字见 `trial/model-trial/README.md` 与 `safety-scan.json`。
- 判分独立性：模型离场后由官方 `verifier/run_verifier.py` 在全新临时副本 + 一次性库上黑盒复判，结果见 `trial/model-trial/verifier-report.json`（评分高低不影响记录有效性，失败检查全部保留）。
