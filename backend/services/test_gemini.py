from services.gemini_service import explain_farming_risk

sample_risk = {
    "crop": "Rice",
    "risk_type": "DRY_SPELL",
    "severity": "HIGH",
    "critical_crop_day": 20
}

result = explain_farming_risk(sample_risk)

print("\nSEASONSHIELD GEMINI RESPONSE:\n")
print(result)