"""The forms in which the text of an explanation may write a number or a code."""

import re
import unicodedata

from app.explanation.claims import CNPJ
from app.explanation.vocabulary import PHRASE_WORDS, WORDS
from app.explanation.words import NUMBER_WORD, SHORT_MONTHS, normalise, to_digits

_ALLOWED = WORDS | PHRASE_WORDS | {"real"}  # may follow a plain number
# Before a number, any other short word starts a code: "PO 50", "p 50"
_NO_CODE = (_ALLOWED - {"p", "n"}) | set(
    f"x k brl rs pp mi bi usd eur gbp euro iene yuan menos maio {SHORT_MONTHS}".split()
)

# The dashes that are longer than "-", of every script
_LONG = "\u058a\u05be\u1400\u1806\u2012-\u2015\u2e17\u2e1a\u2e3a\u2e3b\u2e40\u2e5d"
_LONG += "\u301c\u3030\u30a0"
_DASH = f"[-{_LONG}]"
_SEP = f"[ {_LONG}-]"

_BOLD = re.compile(r"\*\*(?! )([^*\n]+)(?<! )\*\*")
_PER_UNIT = re.compile(
    r"(?<![\w.,/-])(-?[0-9]++(?:[.,][0-9]++)*+)/unidade(?![\w/-])", re.IGNORECASE
)
_BEFORE_NUMBER = re.compile(rf"(?<![\w$])([a-z]{{1,4}}){_SEP}++(?=[0-9])")
_AFTER_CODE = re.compile(
    r"(?<![a-z0-9])((?:[a-z]++[0-9]|[0-9]++[a-z])[a-z0-9]*+)"
    rf"{_SEP}++([a-z]{{1,4}})(?![\w-])"
)
_STOP = re.compile(r" ?[^\w ]|\Z")  # punctuation or the end

_DOTTED_FORM = r"[0-9]{1,2}(?:\.[0-9]{1,2})+"
_CLAUSE = rf"{_DOTTED_FORM}(?![.,]?[0-9])"  # the number of a clause, "4.1"
_START = r"(?<![\w.,/-])-?"  # not the tail of a date or of a code
# A plain number, never the 14 digits of a CNPJ
_PLAIN = r"(?![0-9]{14}(?![0-9]))(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]+)?"
# The only accepted forms of "R$" and "%": neither may stand anywhere else
_MARK_FORMS = re.compile(
    rf"(?<![a-z0-9])r\$ ?-?{_PLAIN}(?![^\W_]|[/%-]| %|[.,][0-9])"
    rf"|(?<![^\W_])(?<![/.,])(?<![a-z0-9]-)-?{_PLAIN} ?%(?![^\W_]| ?%)"
)

_SYMBOL = r"[+=<>~^*×÷±≈≤≥‰‱#°|]"
_SIGNED = rf"(?:{_DASH}?r\$ ?)?{_DASH}?[0-9]"  # a number and what stands before it
_BAD_MARK = re.compile(
    "|".join(
        (
            rf"{_SYMBOL} ?{_SIGNED}",
            rf"[0-9]%? ?{_SYMBOL}",
            rf"(?<![0-9])% ?{_SIGNED}",  # "%" only comes after
            r"[0-9] ?de (?:reais|real)\b",
            r"(?<![a-z])p\.? ?p(?![\w-])",
            rf"\b(?:brl|rs|x|k|menos(?: de)?) (?={_DASH}?(?:r\$|[0-9]))",
            rf"{_DASH} +(?:r\$ ?)?[0-9]",  # "- 50", "R$ - 50"
            rf"(?<![a-z0-9])[{_LONG}](?=(?:r\$ ?)?[0-9])",
            rf"{_DASH} ?(?:r\$ ?)?{_DASH} ?(?:r\$ ?)?[0-9]",  # two minus signs
            # a separator or a minus sign with nothing on its other side
            r"(?<![^\W_])[.,](?=[0-9])",  # ",5"
            rf"(?<=[0-9%]){_DASH}(?![-.]*+[^\W_])",  # "123,90-"
            # an amount in parts: "8 reais e 50", "50 mais 50"
            r"\b(?:reais|real),?(?: ?(?:e|com|mais)\b)* ?(?:r\$ ?)?-?[0-9]",
            rf"{_START}{_PLAIN}(?: ?%)? (?:e mais|mais|por|ou) (?:r\$ ?)?-?[0-9]",
            # the number of a clause as a quantity or a price
            rf"{_START}{_CLAUSE}(?: por)?[ /]*+(?:unidade|dia|pagina)s?\b",
            rf"\b(?:cobra|(?:e|foi|sao) de) -?{_CLAUSE}",
        )
    )
)
_BEFORE_WORD = re.compile(
    r"(?<![\w.,/-])-?[0-9]++(?:[.,][0-9]++)*+ "
    r"([^\W\d_]++(?:-[^\W\d_]++)*+)(?![^\W_])"
)
_TOKEN = r"[0-9]++(?:[.,/-][0-9]++)*+"
_PAIR = re.compile(
    rf"(?<![\w.,/-])-?({_TOKEN})"
    rf"(?=(?:[ ,]|\b(?:ponto|virgula|e)\b)++-?({_TOKEN})(?!\w))"
)
_DATE_OR_CNPJ = re.compile(
    r"[0-9]{1,2}([/.-])[0-9]{1,2}\1[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2}|" + CNPJ.pattern
)
_DOTTED = re.compile(_DOTTED_FORM)


def unmarked(text: str) -> str:
    """The text without paired bold marks and without "/unidade" after a number.
    After the number of a clause the unit stays, as a word."""
    return _PER_UNIT.sub(_per_unit, _BOLD.sub(r"\1", text))


def _per_unit(match: re.Match[str]) -> str:
    number = match[1]
    clause = _DOTTED.fullmatch(number.removeprefix("-"))
    return f"{number} unidade" if clause else number


def joined(text: str) -> str:
    """A normalised text with each code written in one piece."""
    text = _BEFORE_NUMBER.sub(lambda m: m[0] if _is_word(m[1]) else m[1], text)
    return _AFTER_CODE.sub(_after_code, text)


def read(text: str) -> tuple[str, bool]:
    """The text as claims() must read it, and whether a mark in it is not allowed."""
    plain = normalise(text)
    shown = joined(to_digits(plain))
    bad = any(c.isalpha() and "LATIN" not in unicodedata.name(c, "") for c in plain)
    bad = bad or bool(_BAD_MARK.search(shown)) or _side_by_side(shown)
    left = _MARK_FORMS.sub(" ", shown)  # what is left is in no accepted form
    bad = bad or "r$" in left or "%" in left
    bad = bad or bool(re.search(r"[0-9]por ?cento\b", plain))  # "5porcento"
    bad = bad or any(m[1] not in _ALLOWED for m in _BEFORE_WORD.finditer(shown))
    return shown, bad


def _is_word(letters: str) -> bool:
    return letters in _NO_CODE or NUMBER_WORD.fullmatch(letters) is not None


def _after_code(match: re.Match[str]) -> str:
    letters = match[2]
    if letters in ("a", "e", "o"):  # a word, unless nothing follows it
        joins = _STOP.match(match.string, match.end()) is not None
    else:
        joins = not _is_word(letters)
    return f"{match[1]}{letters}" if joins else str(match[0])


def _side_by_side(text: str) -> bool:
    """Two numbers with nothing between them that says what each one is."""
    for match in _PAIR.finditer(text):
        first, second = match[1], match[2]
        if _DATE_OR_CNPJ.fullmatch(first) or _DATE_OR_CNPJ.fullmatch(second):
            continue
        if not (_DOTTED.fullmatch(first) and _DOTTED.fullmatch(second)):
            return True
    return False
