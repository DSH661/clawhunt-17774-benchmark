"""ALT 剂量换算实现（乘 0.001 而非除以 1000）。"""
from decimal import Decimal


def convert_dose(dose_mcg, drug_code):
    value = Decimal(str(dose_mcg))
    if str(drug_code)[:3] == "TAB":
        return value, "mg"
    return value * Decimal("0.001"), "mg"
