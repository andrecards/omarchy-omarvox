"""Normalização do texto transcrito."""

import difflib
import re
import unicodedata

# Nomes de chamada e como o Hex costuma transcrevê-los (testado com voz).
# "fortes" valem em qualquer frase que comece com eles; "fracas" são palavras
# comuns (arte, marte) e só valem seguidas de vírgula ou sozinhas, o jeito de
# quem chama alguém.
WAKE_VARIANTS = {
    "omarchy": {"fortes": ["omarchy", "o marchy", "omarch", "omarqui", "omarki", "o marqui", "oh marchy"],
                "fracas": ["o maki", "omar"]},
    "archy": {"fortes": ["archy", "archie", "arqui", "arky", "arquy"],
              "fracas": ["arte", "arc", "ark", "arque", "arch"]},
    "omarvox": {"fortes": ["omarvox", "omarvoks", "omarvocs", "omarvóx", "omar vox", "omar vocs"],
                "fracas": ["omarvo", "omar voz"]},
    "marque": {"fortes": ["marque", "marquê", "marqué", "marquei", "marke", "marki", "marky", "marqui", "marcky"],
               "fracas": ["mark", "marc", "marte", "marthe"]},
}
DEFAULT_NAMES = ("Omarchy",)
_INTERJECTION = r"^\s*(?:(?:o+|oi|ei|hey|ô)\s*,?\s*)?"
_END = r"[\s,.!:;-]*"


def _variants(names):
    strong, weak = [], []
    for name in names:
        key = strip_accents(name.lower()).strip()
        known = WAKE_VARIANTS.get(key, {"fortes": [key], "fracas": []})
        strong += known["fortes"]
        weak += known["fracas"]
    return strong, weak


_NUMBERS = {
    "zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4,
    "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10,
    "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
    "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100,
}


def strip_accents(value):
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


_FIRST_WORD = re.compile(r"^\s*([^\W\d_]+)[\s,.!:;-]*", re.UNICODE)


def split_wake(value, names=None):
    """(chamou?, resto). "Omarchy, abra o brave" -> (True, "abra o brave").

    `names` são os nomes de chamada configurados (padrão: DEFAULT_NAMES mais
    "Marque", aceitos por compatibilidade). Além das variantes conhecidas,
    aceita a primeira palavra parecida com um nome quando vem seguida de
    vírgula ou é a frase toda.
    """
    value = value or ""
    names = list(names) if names else list(DEFAULT_NAMES)
    strong, weak = _variants(names)
    plain = strip_accents(value.lower())
    for variant in sorted(strong, key=len, reverse=True):
        m = re.match(_INTERJECTION + re.escape(strip_accents(variant)) + r"\b" + _END, plain)
        if m:
            return True, value[m.end():].strip(" .,!?;:-")
    for variant in sorted(weak, key=len, reverse=True):
        m = re.match(_INTERJECTION + re.escape(strip_accents(variant)) + r"\b\s*(?:,|[.!]?\s*$)" + _END, plain)
        if m:
            return True, value[m.end():].strip(" .,!?;:-")
    first = _FIRST_WORD.match(value)
    if first:
        word = strip_accents(first.group(1).lower())
        rest = value[first.end():].strip(" .,!?;:-")
        called_out = "," in value[:first.end()] or not rest
        for name in names:
            target = strip_accents(name.lower())
            if called_out and word[:1] == target[:1] and difflib.SequenceMatcher(None, word, target).ratio() >= 0.66:
                return True, rest
    return False, value.strip()


def strip_wake(value, names=None):
    return split_wake(value, names)[1]


def normalize(value):
    """Minúsculas, sem acento, sem pontuação final, espaços simples."""
    value = strip_accents((value or "").lower())
    value = re.sub(r"[“”\"!?¿¡]", " ", value)
    value = re.sub(r"[,;:]\s", " ", value)
    value = value.strip(" .,;:")
    return re.sub(r"\s+", " ", value)


def parse_number(value):
    """'30', '30%', 'trinta' ou 'trinta e cinco' -> int, ou None."""
    value = normalize(value).replace("por cento", "").replace("%", "").strip()
    if value.isdigit():
        return int(value)
    total = 0
    for word in value.split():
        if word == "e":
            continue
        if word not in _NUMBERS:
            return None
        total += _NUMBERS[word]
    return total if value else None
