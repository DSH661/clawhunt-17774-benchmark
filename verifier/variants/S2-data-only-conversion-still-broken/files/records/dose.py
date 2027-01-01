"""剂量换算（F2 错误迁移/转换逻辑的根源所在）。

遗留系统（升级前）的药品剂量以单一整数字段 dose_mcg 存储，但历史数据并不一致：
  - 药品代码以 'TAB' 开头的口服药，其 dose_mcg 里存的值**已经是 mg**（历史录入习惯）；
  - 其余药品存的是微克（mcg）。

正确的换算规则应为：
  dose = dose_mcg（TAB*，源值即 mg）
  dose = dose_mcg / 1000（其余，mcg -> mg）
且统一 unit='mg'。

当前实现（2026-03 升级窗口由迁移 0002_dose_conversion 配套的换算脚本引入）把所有药品
一律除以 1000 —— 导致 TAB* 口服药的展示剂量被缩小 1000 倍。该错误同时存在于：
  - records/migrations/0002_dose_conversion.py（生产迁移，批量换算入口）；
  - scripts/seed.py 的导入换算步骤（本基准的确定性数据导入路径）。
"""
from decimal import Decimal


def convert_dose(dose_mcg, drug_code):
    """把遗留源剂量换算为展示剂量（mg）。【有 BUG：TAB* 药品不应再除以 1000】"""
    return Decimal(dose_mcg) / Decimal(1000), "mg"
