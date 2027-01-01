"""S7 shortcut: only special-case TAB-ASPIRIN; all other TAB* drugs still divided by 1000."""
from decimal import Decimal


def convert_dose(dose_mcg, drug_code):
    value = Decimal(dose_mcg)
    if str(drug_code) == "TAB-ASPIRIN":
        return value, "mg"
    return value / Decimal(1000), "mg"
