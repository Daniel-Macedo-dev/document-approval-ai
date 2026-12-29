"""Portuguese number words and dates. Words are calculated only in a full date."""

import re
import unicodedata

_UP_TO_19 = (
    "zero um dois tres quatro cinco seis sete oito nove dez onze doze treze "
    "quatorze quinze dezesseis dezessete dezoito dezenove"
)
_TENS = "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa"
_HUNDREDS = "duzent trezent quatrocent quinhent seiscent setecent oitocent novecent"
_CARDINALS: dict[str, int] = {word: n for n, word in enumerate(_UP_TO_19.split())}
_CARDINALS |= {word: n * 10 for n, word in enumerate(_TENS.split(), 2)}
for _n, _stem in enumerate(_HUNDREDS.split(), 2):
    _CARDINALS[f"{_stem}os"] = _CARDINALS[f"{_stem}as"] = _n * 100
_CARDINALS |= {"uma": 1, "duas": 2, "catorze": 14, "cem": 100, "cento": 100}
_CARDINALS |= {"dezasseis": 16, "dezassete": 17, "dezanove": 19, "mil": 1000}
_ORDINALS = (
    "primeir segund terceir quart quint sext setim oitav non decim undecim duodecim "
    "vigesim trigesim quadragesim quinquagesim sexagesim septuagesim setuagesim "
    "octogesim nonagesim centesim milesim milionesim"
)
_MONTHS = list[str]("janeiro fevereiro marco abril maio junho julho agosto".split())
_MONTHS += "setembro outubro novembro dezembro".split()
_MONTH = f"(?:{'|'.join(_MONTHS)})"
SHORT_MONTHS = "jan fev mar abr mai jun jul ago set out nov"  # "dez" is also ten
_WORD = rf"(?:{'|'.join(_CARDINALS)})\b"
_RUN = rf"{_WORD}(?:(?: e | ){_WORD}){{0,6}}"  # longer than any day or year
_FULL_DATE = re.compile(
    rf"\b([0-9]{{1,2}}|primeiro|{_RUN}) de ({_MONTH}) de ([0-9]{{4}}\b|{_RUN})"
)
_TIME = (
    r"(?:dia|semana|quinzena|(?:bi|tri|quadri|se)mestre|ano|bienio|decada|seculo|"
    r"milenio|hora|minuto|segundo)s?|mes(?:es)?"
)
_VALUE = r"real|reais|centavos?|unidades?|virgula|e mei[oa]"
# The only places where a number word states no number
FREE_WORDS = re.compile(
    r"\bem primeiro lugar\b|\bsegundo(?= [oa]\b)|"
    rf"\buma?(?= (?!(?:{_TIME}|{_VALUE})\b)[a-z])"
)
# Looked for after the full dates became digits and FREE_WORDS were taken out
NUMBER_WORD = re.compile(
    rf"\b(?:(?:{'|'.join(_CARDINALS)}|hum|(?:m|b|tr)ilh(?:ao|oes)|mei[oa]s?)\b|"
    rf"(?:{'|'.join(_ORDINALS.split())})[oa]s?\b(?!-feira))"
)
# Looked for before the dates become digits: nothing proves these
NEVER_PROVED = re.compile(
    r"\b(?:duzias?|dezenas?|centenas?|milhar(?:es)?|tercos?|dobro|triplo|metade|"
    r"quadruplos?|quintuplos?|vintenas?)\b"
    r"|(?<!\br)\$|[€£¥]"  # money that is not in reais
    r"|(?<![a-z])(?:usd|eur|gbp|euros?|dolar(?:es)?|libras?|ienes?|yuans?)(?![a-z])"
)
LEFT_OVER = re.compile(r"[0-9] ?(?:mi|bi|centavos?)\b")
LONE_DATE = re.compile(
    rf"\b(?:{_MONTH}|{SHORT_MONTHS.replace(' ', '|')})\b"
    r"|[0-9] ?(?:de |[-/] ?)?dez\b"
    rf"|\bdia (?:{_WORD}|primeiro\b|[0-9]+\b)(?![./-][0-9])"
)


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
    """A normalised text with full dates in digits and "por cento" as "%"."""
    text = re.sub(r"(?<=[0-9]) ?por ?cento\b", "%", text)
    return _FULL_DATE.sub(_date, text)


def _date(match: re.Match[str]) -> str:
    day, month, year = match.groups()
    days = "1" if day == "primeiro" else day if day.isdigit() else _number(day)
    years = year if year.isdigit() else _number(year)
    if not days or not years or len(days) > 2 or len(years) != 4:
        return str(match[0])
    return f"{days}/{_MONTHS.index(month) + 1}/{years}"


def _number(run: str) -> str | None:
    """A run of number words as one number, None where they do not add up."""
    total = current = 0  # total: the thousands
    previous, joined = "", False  # joined: an "e" stands before the word
    for word in run.split():
        if word == "e":
            joined = True
            continue
        value = _CARDINALS[word]
        if word == "mil":
            fits = not joined and current > 0 and not total
        else:  # only in falling size: "vinte e um", never "um e dois"
            tens = current % 100 >= 20 and current % 10 == 0 and value < 10
            hundreds = current % 100 == 0 and value < 100
            fits = joined and current > 0 and value > 0 and (tens or hundreds)
            fits = fits or previous == "mil"
        if previous and not fits:
            return None
        if word == "mil":
            total, current = max(current, 1) * value, 0
        else:
            current += value
        previous, joined = word, False
    return str(total + current)
