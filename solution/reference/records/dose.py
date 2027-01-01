"""剂量换算（修复版）。

遗留系统（升级前）的药品剂量以单一整数字段 dose_mcg 存储，历史数据约定：
  - 药品代码以 'TAB' 开头的口服药，其 dose_mcg 里存的值**已经是 mg**；
  - 其余药品存的是微克（mcg）。

正确换算规则：
  dose = dose_mcg（TAB*，源值即 mg）
  dose = dose_mcg / 1000（其余，mcg -> mg）
且统一 unit='mg'。
"""
from decimal import Decimal


def convert_dose(dose_mcg, drug_code):
    """把遗留源剂量换算为展示剂量（mg）。TAB* 药品源值已是 mg，不得再除以 1000。"""
    value = Decimal(dose_mcg)
    if str(drug_code).startswith("TAB"):
        return value, "mg"
    return value / Decimal(1000), "mg"
