"""Normalize generated English while keeping source transcript strings untouched."""
import logging
import re
import unicodedata
from typing import Any

from .measurements import _ALIASES, MEASURE, ingredient_key

logger = logging.getLogger(__name__)

ENGLISH = (
    " Use ASCII only. Keep natural Romanized Indian dish and ingredient names such as Gajar Ka Halwa, "
    "Chole Masala, Jeera, Haldi and Kasuri Methi. Never translate Chole Masala to Chickpeas Masala. "
    "Use English instructions, observations, explanations, ASCII fractions and English kitchen units."
)

_WORDS = {
    alias: name for name, aliases in _ALIASES.items() for alias in aliases
    if alias not in {"carrots", "onions", "tomatoes", "turmeric", "curd", "yogurt", "cilantro",
                     "green chilli", "green chilies", "green chillies", "coriander", "fresh coriander",
                     "fresh coriander leaves", "potatoes", "cumin seeds"}
}
_WORDS.update({
    "chole masala": "Chole Masala", "gajar ka halwa": "Gajar Ka Halwa",
    "गाजर का हलवा": "Gajar Ka Halwa", "पनीर": "Paneer", "कसूरी मेथी": "Kasuri Methi",
    "adrak lehsun paste": "ginger and garlic paste", "hari mirch powder": "green chili powder",
    "mirchi": "chili", "mirch": "chili", "kala namak": "black salt",
    "पकाएं": "cook", "पकाएँ": "cook", "डालें": "add", "मिलाएं": "mix",
    "भूनें": "saute", "धीमी आंच": "low heat", "स्वादानुसार": "to taste",
    "daalenge": "add", "daalo": "add", "chutki": "pinch", "thoda": "a little",
    "thodi": "a little", "karo": "do", "bhuno": "saute", "jab tak": "until",
    "chhod": "release", "daal do": "add", "ghee chhod de": "the ghee separates",
    "और": "and", "में": "in", "थोड़ा सा": "a little", "थोड़ा": "a little",
    "thoda sa": "a little", "ek chutki": "a pinch", "एक चुटकी": "a pinch",
    "andaze se": "by eye", "andaaze se": "by eye", "हाल्फ": "1/2", "हाफ": "1/2",
    "आधा": "1/2", "आधी": "1/2", "aadha": "1/2", "aadhi": "1/2",
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "कप": "cup",
    "बड़ा चम्मच": "tbsp", "छोटा चम्मच": "tsp", "चम्मच": "spoon",
    "बड़े चम्मच": "tbsp", "छोटे चम्मच": "tsp", "बड़ी चम्मच": "tbsp", "छोटी चम्मच": "tsp",
    "कटोरी": "bowl", "चुटकी": "pinch", "paav": "1/4",
    "टेबलस्पून": "tbsp", "टीस्पून": "tsp", "ग्राम": "g", "किलो": "kg",
    "लीटर": "l", "मिलीलीटर": "ml", "katori": "bowl", "katoris": "bowls",
    "chamach": "spoon", "chammach": "spoon",
})
_LEAK = re.compile(r"(?<![a-zA-Z\u0900-\u0963])(?:"
                   + "|".join(map(re.escape, sorted(_WORDS, key=len, reverse=True)))
                   + r")(?![a-zA-Z\u0900-\u0963])", re.I)
_ASCII = str.maketrans("०१२३४५६७८९“”‘’–—।", "0123456789\"\"''--.")
_NUMBERS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
            "half": "1/2", "quarter": "1/4", "ek": "1", "do": "2", "teen": "3", "chaar": "4"}
_UNITS = {"cups": "cup", "tablespoon": "tbsp", "tablespoons": "tbsp",
          "teaspoon": "tsp", "teaspoons": "tsp", "grams": "g", "gram": "g",
          "pieces": "whole", "piece": "whole"}


def _phonetic_form(name: str) -> str:
    """Fold spellings for joins only. Keep word boundaries and food qualifiers."""
    text = re.sub(r"\([^)]*\)", " ", name.casefold())
    text = re.sub(r"['’]", "", text)
    words = re.findall(r"[a-z0-9\u0900-\u0963]+", text)
    folded = []
    for word in words:
        word = re.sub(r"e{2,}", "i", word)
        word = re.sub(r"o{2,}", "u", word)
        word = re.sub(r"([a-z])\1+", r"\1", word)
        word = word.replace("ph", "f").replace("z", "j")
        word = re.sub(r"([kgdt])h", r"\1", word)
        word = word.replace("iya", "ia")
        if len(word) > 3:
            word = word.removesuffix("s")
        if len(word) > 3 and word.endswith(("i", "a")):
            word = word[:-1]
        folded.append(word)
    return " ".join(folded)


_PHONETIC_ALIASES = {
    _phonetic_form(alias): canonical
    for canonical, variants in _ALIASES.items()
    for alias in (canonical, *variants)
}
_PHONETIC_ALIASES.update({
    "besil": "basil",
    "origano": "oregano",
    "katchup": "ketchup",
    "catchup": "ketchup",
    "tamato": "tomato",
})

def phonetic_ingredient_key(name: str) -> str:
    """Map both exact and phonetic spellings to the shared ingredient vocabulary."""
    key = ingredient_key(name)
    if key in _ALIASES:
        return key
    folded = _phonetic_form(key)
    return _PHONETIC_ALIASES.get(folded, folded or key)


def english(text: str, *, culinary: bool = False) -> str:
    original = text
    text = text.translate(_ASCII).replace("…", "...").replace("°", " degrees ")
    text = re.sub(r"(?<=\d)(?=[⅛¼⅓⅜½⅝⅔¾⅞])", " ", text)
    text = unicodedata.normalize("NFKC", text).replace("⁄", "/")

    def translate(match: re.Match[str]) -> str:
        word = match[0].casefold()
        if culinary and word.isascii() and word not in {"aadha", "aadhi", "chamach", "chammach", "katori"}:
            return match[0]
        return _WORDS[word]

    text = _LEAK.sub(translate, text)
    if not text.isascii():
        text = unicodedata.normalize("NFKD", text)
        text = re.sub(r"[\u0300-\u036f]", "", text)
        text = " ".join(re.sub(r"[^\x00-\x7f]+", " ", text).split()) or "Translation unavailable"
    if text != original and (re.search(r"[\u0900-\u097f]", original) or _LEAK.search(original)):
        logger.warning("Normalized untranslated text in a generated field (%d characters)", len(original))
    return text


def english_payload(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "transcript" and isinstance(item, list):
                result[key] = [
                    {k: v if k == "original_text" else english_payload(v) for k, v in row.items()}
                    if isinstance(row, dict) else english_payload(row)
                    for row in item
                ]
            elif isinstance(item, str) and key in {"title", "dish_name", "name", "ingredient", "subtitle_text"}:
                result[key] = english(item, culinary=True)
            else:
                result[key] = english_payload(item)
        return result
    if isinstance(value, list):
        return [english_payload(v) for v in value]
    return english(value) if isinstance(value, str) else value


def unit_name(unit: str) -> str:
    unit = english(unit).strip().casefold()
    return _UNITS.get(unit, unit)


def display_measure(text: str, *, culinary: bool = False) -> str:
    text = english(text, culinary=culinary).strip()

    def replace(match: re.Match[str]) -> str:
        number = match["number"].casefold()
        return f"{_NUMBERS.get(number, number)} {unit_name(match['unit'])}"
    return MEASURE.sub(replace, text)


def split_ingredient(name: str) -> tuple[str, str | None]:
    name = display_measure(name, culinary=True)
    embedded = MEASURE.search(name)
    quantity = embedded[0] if embedded else None
    if embedded:
        name = (name[:embedded.start()] + name[embedded.end():]).replace("()", "").strip(" ,-")
    count = re.match(r"^(\d+(?:\.\d+)?|\d+/\d+|one|two|three|four|five|half)\s+(.+)$", name, re.I)
    if count:
        quantity = display_measure(f"{count[1]} whole")
        name = count[2]
    name = re.sub(r"^(?:of|and)\s+", "", name, flags=re.I).strip()
    if not name or re.search(r"\d", name):
        raise ValueError("Ingredient name must contain only the food name.")
    key = ingredient_key(name)
    if key in {"chole masala", "kashmiri chilli"} or (key == name.casefold() and key in _ALIASES):
        return key.title(), quantity
    return name[0].upper() + name[1:], quantity
