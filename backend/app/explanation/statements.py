"""The rules on what a text says, apart from its values (docs/EXPLANATION.md)."""

import re
from collections.abc import Iterator

from app.explanation.claims import as_code
from app.explanation.sentences import QUOTE_MARKS, Sentence, sentences
from app.explanation.words import normalise, to_digits
from app.schemas.cases import Passage

# All patterns read normalised text: lower case, no accents
_APPROVAL = re.compile(
    r"\b(?:aprov\w*|autoriz\w*|liber[aeo]\w*|homolog\w*|defer(?:id|ir|im)\w*|defiro|"
    r"pode(?:m|ra|rao)?(?:-se)? (?:seguir|prosseguir|ser aceit\w*)|"
    # "é aceito" is what a policy says. These advise or state an acceptance
    r"aceit(?:ar\w*|e|es|em|emos|ou|avel|aveis|acao|acoes)|"
    r"(?:deve|devem|deveria|deveriam|devera|deverao|precisa|precisam|merece|merecem|"
    r"vai|vao|tem (?:de|que)) ser aceit\w*|"
    r"(?:foi|foram|esta|estao|fica|ficou|sera|serao|seja|sejam) aceit\w*)\b"
)
_PAYMENT_TERM = re.compile(
    r"\b(?:prazo (?:de|para)|(?:condicao|condicoes|forma|data) de) pagamento\b"
)
_PAYMENT = re.compile(
    r"\b(?:pag(?:o|a|os|as|am|amos|ar\w*|ando|ava|avam|avel|aveis|ou|ue|uem|uemos|uei)|"
    r"pagamentos?|quit(?:a|am|ad\w*|ar\w*|ando|ou|e|em|emos)|"
    # not "liquida" or "liquido": a net value is no payment
    r"liquid(?:ad\w*|ar\w*|ando|ou|e|em|emos))\b"
)
_LINK_OR_CODE = re.compile(
    r"http|://|www\.|mailto:|@|\]\(|[`{}]|<[a-z/!?]|"
    r"(?<=[a-z0-9-])\."  # a bare domain
    r"(?:com|net|org|br|io|gov|edu|app|dev|info|biz|co|ai|pt|es|uk|us|xyz|site|online)\b"
)

_POLICY = r"(?<![\w-])pol[ -]?[0-9]++"
_SECTION = r"(?:sub)?(?:secao|secoes|sec\.|item|itens)|§§?"
_CLAUSE = r"clausulas?|cls?\."
_DOTTED = r"[0-9]{1,2}(?:\.[0-9]{1,2})+(?![.,]?[0-9])"
_CITATION = re.compile(
    rf"(?:(?P<before>{_POLICY})[,:]? ?\(?(?:(?:na|no|em) )?)?"
    rf"(?:(?<!\w)(?P<word>{_SECTION}|{_CLAUSE}) ?(?:(?:n[o°]?\.?|numero|:) ?)?)?"
    r"(?<![\w,/-])(?<![0-9]\.)"
    rf"(?P<numbers>[0-9]++(?:\.[0-9]++)*+(?:(?:, ?| e | ou | a ){_DOTTED})*)"
    rf"(?:,? ?\(?(?:(?:da|de|do|na|no) )?(?:politica )?(?P<after>{_POLICY}))?"
)
_ORDINAL = (
    r"(?:primeir|segund|terceir|quart|quint|sext|setim|oitav|non|decim|undecim|"
    r"duodecim|vigesim|trigesim|ultim)[oa]s?(?![\w-])"
)
_ROMAN = r"(?=[ivx])x{0,3}(?:ix|iv|v?i{0,3})(?![\w-])"
_NEVER_CITED = re.compile(
    rf"(?<!\w)(?:(?:secao|secoes|{_CLAUSE}) |§ ?)(?:{_ORDINAL}|{_ROMAN})|"
    rf"(?<![\w-]){_ORDINAL} (?:secao|clausula)"
)

_WORD = re.compile(r"(?<![\w-])[^\W\d_]++(?:-[^\W\d_]++)*+(?![\w-])")
# English and Spanish. "for" is left out: it is Portuguese too ("se for")
_FOREIGN = frozenset(
    "the is are was were of and with this that than not be been should would will "
    "must has have an it in on to from which but price above below "
    "el los las pero con del y es en una fue son hay muy sin precio".split()
)
_PORTUGUESE = frozenset(
    "o a os as um uma uns umas de do da dos das em no na nos nas que nao e ou se ao "
    "aos com por para pelo pela pelos pelas mais mas como ate sem sob sobre entre "
    "este esta esse essa isso isto foi foram ser sao estao ha tem ja seu sua".split()
)


def statements(text: str, passages: list[Passage], clauses: set[str]) -> Iterator[str]:
    """The codes of the broken rules, in any order and maybe more than once."""
    plain = normalise(text)
    if _APPROVAL.search(plain):
        yield "approval_statement"
    if _PAYMENT.search(_PAYMENT_TERM.sub(" ", plain)):
        yield "payment_statement"
    if _LINK_OR_CODE.search(plain):
        yield "link_or_code"
    found = sentences(text)
    if len(found) > 4:
        yield "too_many_sentences"
    for sentence in found:
        yield from _sentence(sentence, passages, clauses)


def _sentence(
    sentence: Sentence, passages: list[Passage], clauses: set[str]
) -> Iterator[str]:
    text = sentence.text
    named = {as_code(code) for code in re.findall(_POLICY, text)}
    false = bool(_NEVER_CITED.search(text))
    false |= not named <= {as_code(p.policy_code) for p in passages}

    cites_section = False
    quotable: list[Passage] = []  # the passages a quote of this sentence may be from
    for is_clause, number, policies in _references(text):
        if is_clause:
            false |= number not in clauses or bool(policies)
            continue
        holding = [
            p
            for p in passages
            if p.section == number
            and all(policy == as_code(p.policy_code) for policy in policies)
        ]
        false |= not holding
        cites_section = True
        quotable += holding
    if false:
        yield "false_citation"

    # The text of a clause is not in the findings, so it proves no quote
    if not cites_section and not re.search(rf"(?<!\w)(?:{_CLAUSE})", text):
        quotable = [p for p in passages if not named or as_code(p.policy_code) in named]
    unproved = [
        quote
        for quote in sentence.quotes
        if not any(_holds(p.text, quote) for p in quotable)
    ]
    if unproved or any(mark in text for mark in QUOTE_MARKS):
        yield "false_quote"
    if _is_foreign(" ".join([text, *unproved])):
        yield "not_portuguese"


def _references(text: str) -> Iterator[tuple[bool, str, list[str]]]:
    """Each section or clause: whether a clause, its number and the policies with it."""
    for match in _CITATION.finditer(to_digits(text)):
        word = match["word"] or ""
        policies = [as_code(p) for p in (match["before"], match["after"]) if p]
        if not (word or policies):
            continue  # a number alone cites nothing
        # "item 2" or "POL-05, 40" is not a section; "seção 2" is one that none has
        dotted_only = not word or word.removeprefix("sub").startswith("ite")
        for number in re.findall(r"[0-9]+(?:\.[0-9]+)*", match["numbers"]):
            if "." in number or not dotted_only:
                yield word.startswith("cl"), number, policies


def _holds(text: str, quote: str) -> bool:
    """Whether the quote is in the text, on whole words and whole numbers."""
    whole = rf"(?<!\w)(?<![0-9][.,]){re.escape(quote)}(?!\w|[.,][0-9])"
    return bool(quote) and re.search(whole, normalise(text)) is not None


def _is_foreign(text: str) -> bool:
    words = _WORD.findall(text.replace("r$", " "))
    if _FOREIGN.intersection(words):
        return True
    return len(words) >= 4 and not _PORTUGUESE.intersection(words)
