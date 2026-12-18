"""Shared matching for transcript quantities and calibrated ingredients."""
import re
from fractions import Fraction


_ALIASES = {
    "black pepper": ("kali mirch", "काली मिर्च"),
    "butter": ("makkhan", "मक्खन"),
    "chole masala": ("chana masala", "chickpeas masala", "chickpea masala", "छोले मसाला", "चना मसाला"),
    "kashmiri chilli": ("kashmiri chili", "kashmiri red chilli", "kashmiri red chili",
                        "kashmiri red chili powder", "kashmiri red chilli powder", "kashmiri chilli powder",
                        "kashmiri chili powder", "kashmiri lal mirch", "कश्मीरी लाल मिर्च"),
    "garam masala": ("गरम मसाला", "गर्म मसाला"),
    "potato": ("potatoes", "aloo", "alu", "आलू"),
    "ginger": ("adrak", "adarak", "अदरक"),
    "green chili": ("hari mirch", "hari mirchi", "हरी मिर्च", "green chilli", "green chilies", "green chillies"),
    "garlic": ("lehsun", "lahsun", "lasun", "लहसुन"),
    "ghee": ("desi ghee", "घी", "देसी घी"),
    "sugar": ("cheeni", "chini", "चीनी"),
    "milk": ("doodh", "dudh", "दूध"),
    "oil": ("tel", "तेल"),
    "salt": ("namak", "नमक"),
    "water": ("pani", "paani", "पानी"),
    "carrot": ("carrots", "gajar", "गाजर"),
    "onion": ("onions", "pyaaz", "pyaz", "pyaj", "pyaaj", "kanda", "प्याज", "प्याज़"),
    "tomato": ("tomatoes", "tamatar", "tamaatar", "टमाटर"),
    "turmeric powder": ("turmeric", "haldi", "हल्दी"),
    "coriander powder": ("ground coriander", "dhaniya powder", "धनिया पाउडर"),
    "red chili powder": ("red chilli powder", "lal mirch", "लाल मिर्च"),
    "curd (yogurt)": ("curd", "yogurt", "dahi", "दही"),
    "chickpeas": ("chana", "chole", "चना", "छोले"),
    "coriander leaves": ("dhaniya", "धनिया", "cilantro", "coriander", "fresh coriander", "fresh coriander leaves"),
    "cumin": ("jeera", "jira", "cumin seeds", "जीरा"),
    "cardamom": ("elaichi", "इलायची"),
    "flour": ("atta", "आटा"),
}
_NAMES = {alias: name for name, aliases in _ALIASES.items() for alias in aliases}


def ingredient_key(name: str) -> str:
    key = " ".join(name.casefold().split()).strip(".,।")
    return _NAMES.get(key, key)


_NUMBER = (
    r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?[½¼¾]?|[½¼¾]|one|two|three|four|five|half|"
    r"quarter|ek|do|teen|chaar|aadha|aadhi|paav|एक|दो|तीन|चार|आधा|आधी)"
)
_UNIT = (
    r"(?:tbsp|tsp|tablespoons?|teaspoons?|cups?|grams?|kg|gms?|g|ml|litres?|liters?|l|"
    r"kilos?|katoris?|chamm?ach|whole|pieces?|cloves?|bowls?|spoons?|pinch(?:es)?|"
    r"कप|(?:बड़[ाेी] |छोट[ाेी] )?चम्मच|ग्राम|किलो|लीटर|मिलीलीटर|टेबलस्पून|टीस्पून)"
)
_AMOUNT = rf"(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT})"
MEASURE = re.compile(rf"(?<!\w){_AMOUNT}(?!\w)", re.I)


def spoken_measurement(text: str, ingredient: str) -> str | None:
    """Keep the exact matched spelling and spacing, including compact units like 200g."""
    key = ingredient_key(ingredient)
    if not key:
        return None
    names = "|".join(re.escape(n) for n in (key, *_ALIASES.get(key, ())))
    target = rf"(?<!\w)(?:{names})(?!\w)"
    # A short alias must not claim the measurement of a different compound ingredient.
    if key == "coriander leaves":
        target += r"(?!\s+(?:powder|पाउडर))"
    elif key == "chickpeas":
        target += r"(?!\s+(?:masala|मसाला))"
    before = re.search(rf"(?<!\w)({_AMOUNT})\s+(?:of\s+)?{target}", text, re.I)
    if before:
        return before[1]
    # In "add onions 1 cup milk" the measurement belongs to milk. Only accept
    # a trailing quantity at a boundary or before a cooking verb/conjunction.
    boundary = (
        r"(?=$|[,.;:!?।]|\s+(?:and|then|of|aur|phir|add|mix|pour|stir|daal\w*|"
        r"dalenge|डाल\S*|और|फिर)(?:\s|[,.।]|$))"
    )
    after = re.search(rf"{target}\s+({_AMOUNT}){boundary}", text, re.I)
    return after[1] if after else None


def amount_and_unit(value: str) -> tuple[float | None, str | None]:
    match = MEASURE.search(value)
    if not match:
        return None, None
    number = match["number"]
    fractions = {"½": 0.5, "¼": 0.25, "¾": 0.75}
    try:
        if number[-1] in fractions:
            amount = float(number[:-1] or 0) + fractions[number[-1]]
        else:
            amount = sum(float(Fraction(part)) for part in number.split())
    except (ValueError, ZeroDivisionError, OverflowError):
        amount = None
    return amount, match["unit"]
