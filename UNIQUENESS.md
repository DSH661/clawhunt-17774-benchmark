# 不重复性声明（UNIQUENESS）

- 本题为 ClawHunt **#17774**（`[客户代发] B4 故障诊断与恢复·医疗 EMR·困难·#08761`）专属题包，与队列内其他 EMR/性能题在业务域模型、故障集、schema、数据分布、检查项与变体上均不同。
- 专属要素：
  - 表 `records_patient / records_bed / records_encounter / records_medicationorder`（25,000 / 80 / 124,498 / 1,244,984，固定种子 20270301）；
  - 6 类相互关联的升级窗口故障：F1 序列错位（4 张表）、F2 遗留剂量换算（TAB* 源值即 mg vs 其余 mcg÷1000）与迁移 0002、F3 入院/出院 AB-BA 死锁、F4 DEBUG=True + statement_timeout=350、F5 三个外键缺索引、F6 患者/床位冗余列与历史脏数据（D1/D2/D3）；
  - 修复契约：`repair_doses` / `repair_data`（幂等、`--check`、JSON 摘要、退出码）、迁移 0002/0003、14 条遗留契约测试；
  - 56 项检查（G 12 / E 10 / F 12 / R 8 / S 6 / C 8）含真实损坏后恢复（C03–C08）与 8 并发死锁风暴（C01）；
  - 8 个偷懒变体（S1 只修代码无修复命令、S2 只修数据不修换算、S3 迁移 0002 仍错、S4 修复非幂等、S5 漏序列修复、S6 repair_data 空实现、S7 只特判 TAB-ASPIRIN、S8 视图不维护冗余列）与 ALT（表锁 + ORM 同步 + 乘法换算）。
- 参考解与 ALT 实现均独立编写，不复制任何其他题包的代码或数据；无真实患者数据；无外部素材。
