import re
from typing import List, Tuple

_WORD_NUMS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
    "fifty": "50", "hundred": "100",
}
_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "mn": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}
_UNIT_FACTORS = {
    "km": (1000.0, "m"), "kilometer": (1000.0, "m"), "kilometers": (1000.0, "m"), "m": (1.0, "m"), "meter": (1.0, "m"), "meters": (1.0, "m"),
    "kg": (1000.0, "g"), "kilogram": (1000.0, "g"), "g": (1.0, "g"), "gram": (1.0, "g"),
    "tb": (1024.0, "GB"), "gb": (1.0, "GB"), "mb": (1.0 / 1024.0, "GB"),
}


def normalize_numbers_and_units(text: str) -> str:
    if not text:
        return ""
    out = text
    out = re.sub(r"(?i)\b(fifty)\s+percent\b", "50%", out)
    out = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1%", out)
    for word, digit in _WORD_NUMS.items():
        out = re.sub(rf"(?i)\b{word}\b", digit, out)

    def _money_sub(m: re.Match) -> str:
        val = float(m.group(1).replace(",", ""))
        mult = _SCALE.get((m.group(2) or "").lower(), 1.0)
        return f"{int(round(val * mult))} USD"

    out = re.sub(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|trillion|bn|mn|[kmb])\b", _money_sub, out, flags=re.I)
    out = re.sub(r"\$\s*(\d[\d,]*(?:\.\d+)?)", lambda m: f"{int(round(float(m.group(1).replace(',', ''))))} USD", out)

    def _unit_sub(m: re.Match) -> str:
        val = float(m.group(1).replace(",", ""))
        factor, base = _UNIT_FACTORS[m.group(2).lower()]
        norm = val * factor
        return f"{int(norm) if norm.is_integer() else round(norm, 3)} {base}"

    unit_pat = r"\b(\d[\d,]*(?:\.\d+)?)\s*(km|kilometers?|meters?|m|kg|kilograms?|grams?|g|tb|gb|mb)\b"
    out = re.sub(unit_pat, _unit_sub, out, flags=re.I)
    return out


def extract_normalized_quantities(text: str) -> List[Tuple[float, str]]:
    norm = normalize_numbers_and_units(text)
    found: List[Tuple[float, str]] = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(USD|%|m|g|GB)\b", norm):
        found.append((float(m.group(1)), m.group(2)))
    for m in re.finditer(r"\b(\d[\d,]*(?:\.\d+)?)\b", norm):
        val = float(m.group(1).replace(",", ""))
        if not any(abs(val - v) < 1e-6 for v, _ in found):
            found.append((val, "NUM"))
    return found
