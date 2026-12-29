"""Portuguese number words and dates, written as digits before they are read."""

import re
import unicodedata
from decimal import Decimal

_UP_TO_19 = (
    "zero um dois tres quatro cinco seis sete oito nove dez onze doze treze "
    "quatorze quinze dezesseis dezessete dezoito dezenove"
)
_TENS = "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa"
_HUNDREDS = "duzent trezent quatrocent quinhent seiscent setecent oitocent novecent"
_SCALES = {"mil": 10**3, "milhao": 10**6, "milhoes": 10**6}
_SCALES |= {"bilhao": 10**9, "bilhoes": 10**9}
_CARDINALS = {word: n for n, word in enumerate(_UP_TO_19.split())} | _SCALES
_CARDINALS |= {word: n * 10 for n, word in enumerate(_TENS.split(), 2)}
for _n, _stem in enumerate(_HUNDREDS.split(), 2):
    _CARDINALS[f"{_stem}os"] = _CARDINALS[f"{_stem}as"] = _n * 100
_CARDINALS |= {"uma": 1, "duas": 2, "catorze": 14, "cem": 100, "cento": 100}
_CARDINALS |= {"dezasseis": 16, "dezassete": 17, "dezanove": 19}
_ORDINALS = {"terceir": 3, "quart": 4, "quint": 5, "sext": 6, "setim": 7}
_ORDINALS |= {"oitav": 8, "non": 9, "decim": 10, "vigesim": 20, "trigesim": 30}
_MONTHS: list[str] = "janeiro fevereiro marco abril maio junho julho agosto".split()
_MONTHS += "setembro outubro novembro dezembro".split()
_MONTH = f"(?:{'|'.join(_MONTHS)})"
_WORD = rf"(?:{'|'.join(_CARDINALS)})\b"
_AFTER_ONE = r" ?(?:(?:real|reais|centavos?|dias?|unidades?|virgula|e mei[oa])\b|%)"
_GROUPED = r"(?<![0-9.,])([0-9]+(?:\.[0-9]{3})*)"  # 6195 or 6.195

# Looked for before the words become digits, and after it: nothing proves these
NEVER_PROVED = re.compile(
    r"\b(?:duzias?|dezenas?|centenas?|milhar(?:es)?|trilhao|trilhoes|tercos?|"
    r"dobro|triplo|metade|meio (?:mil|milhao|bilhao))\b"
    r"|(?<!\br)\$|[€£¥]"  # money that is not in reais
    r"|(?<![a-z])(?:usd|eur|gbp|euros?|dolar(?:es)?|libras?|ienes?|yuans?)(?![a-z])"
)
LEFT_OVER = re.compile(r"[0-9] ?(?:mi|bi|centavos?)\b")
LONE_DATE = re.compile(rf"\b{_MONTH}\b|\bdia (?:primeiro|[0-9]+)\b(?![./-][0-9])")


def normalise(text: str) -> str:
    """Plain lower case text: no accents, hidden characters or repeated spaces."""
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"(?<=[0-9])\.?[ºª]", "", text)  # before NFKC makes them letters
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u2212", "-").replace("\u2010", "-")
    decomposed = unicodedata.normalize("NFD", text)
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return " ".join(plain.casefold().split())


def to_digits(text: str) -> str:
    """A normalised text with number words and full dates written in digits."""
    sub = re.sub
    text = sub(r" ?\bpor ?cento\b", "%", text)  # before "cento" is read as 100
    scaled = rf"(?<![\w.,])([0-9.]*[0-9](?:,[0-9]+)?) ?({'|'.join(_SCALES)})\b"
    text = sub(scaled, lambda m: _written(_decimal(m[1]) * _SCALES[m[2]]), text)
    text = sub(rf"\b{_WORD}(?:(?: e | ){_WORD})*", _cardinals, text)
    ordinals = rf"\b({'|'.join(_ORDINALS)})[oa]\b(?!-feira)"
    text = sub(ordinals, lambda m: str(_ORDINALS[m[1]]), text)
    text = sub(rf"\bprimeiro de (?={_MONTH}\b)", "1 de ", text)
    decimals = r"(?<![0-9])([0-9]+) virgula ([0-9]+(?: [0-9]+)*)"
    text = sub(decimals, lambda m: f"{m[1]},{m[2].replace(' ', '')}", text)
    text = sub(_GROUPED + r" e mei[oa]\b", r"\1,5", text)
    text = sub(r"\bmeio ?%", "0,5%", text)
    # "50 000" is one number; the digits of a code like "po-4471" are left alone
    spaced = r"(?<![\w.,/])(?<![a-z0-9]-)([0-9]+) (?=[0-9]{3}(?![0-9]))"
    text = sub(spaced, r"\1", text)
    cents = rf"(?:{_GROUPED} (?:reais|real) e )?(?<![0-9.,])([0-9]+) centavos?\b"
    text = sub(
        cents,
        lambda m: _written(_decimal(m[1] or "0") + Decimal(m[2]) / 100) + " reais",
        text,
    )
    full = rf"\b([0-9]{{1,2}}) de ({_MONTH}) de ([0-9]{{4}})\b"
    return sub(full, lambda m: f"{m[1]}/{_MONTHS.index(m[2]) + 1}/{m[3]}", text)


def _decimal(written: str) -> Decimal:
    return Decimal(written.replace(".", "").replace(",", "."))


def _written(value: Decimal) -> str:
    return f"{value:f}".replace(".", ",")


def _cardinals(match: re.Match[str]) -> str:
    """A run of number words as one number, or as several where they do not add up."""
    run = match[0].split()
    if run in (["um"], ["uma"]):  # alone it is mostly an article
        counts = re.match(_AFTER_ONE, match.string[match.end() :])
        if not counts and not match.string[: match.start()].endswith("virgula "):
            return match[0]

    written, joiner, previous = "", " ", ""
    total = current = last_scale = 0  # last_scale: the last "mil" or "milhao"
    for word in run:
        if word == "e":
            joiner = " e "
            continue
        value = _CARDINALS[word]
        if word in _SCALES:
            joins = joiner == " " and current > 0 and value < (last_scale or 10**12)
        else:  # only in falling size: "vinte e um", never "um e dois"
            tens = current % 100 >= 20 and current % 10 == 0 and value < 10
            hundreds = current % 100 == 0 and value < 100
            fits = current > 0 and value > 0 and (tens or hundreds)
            joins = previous in _SCALES or (joiner == " e " and fits)
        if previous and not joins:
            written += f"{total + current}{joiner}"
            total = current = last_scale = 0
        if word in _SCALES:
            total, current, last_scale = total + max(current, 1) * value, 0, value
        else:
            current += value
        previous, joiner = word, " "
    return f"{written}{total + current}"
