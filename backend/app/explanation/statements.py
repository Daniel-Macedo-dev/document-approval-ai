"""The rules on what a text says, apart from its values (docs/EXPLANATION.md)."""

import re
from collections.abc import Iterator

from app.explanation.claims import _CHUNKS, Kind, as_code, claims
from app.explanation.forms import joined
from app.explanation.sentences import QUOTE_MARKS, Sentence, sentences
from app.explanation.vocabulary import JOINING, NOT_APPROVED, PHRASES, WORDS
from app.explanation.words import normalise, to_digits
from app.schemas.cases import Passage

# All patterns read normalised text: lower case, no accents
_APPROVAL = re.compile(
    r"\b(?:aprov\w*|autoriz\w*|liber[aeo]\w*|homolog\w*|defer(?:id|ir|im)\w*|defiro|"
    r"pode(?:m|ra|rao)?(?:-se)? (?:seguir|prosseguir|ser aceit\w*)|"
    # "é aceito" is what a policy says. These advise or state an acceptance
    r"aceit(?:ar\w*|e|es|em|emos|ou|avel|aveis|acao|acoes)|(?:foi|foram|esta|estao|fica|ficou|sera|serao|seja|sejam) aceit\w*|"
    r"(?:deve|devem|deveria|deveriam|devera|deverao|precisa|precisam|merece|merecem|vai|vao|tem (?:de|que)) ser aceit\w*)\b"
)
_FORM = r"(?:condicao|condicoes|forma) de pagamento\b"
_PAYMENT_TERM = re.compile(rf"\b(?:prazo (?:de|para) pagamento\b|{_FORM})")
# A "foi" with no word after it: an outcome that is not named
_HALF = re.compile(r"\b(?:foi|foram)(?: tambem)?\b(?! ?-?(?!(?:e|mas|ou)\b)\w)")
# Where a value is or went, or who has it, in any word order
_AMOUNT = re.compile(r"\b(?:valor(?:es)?|total|soma|reais)\b|r\$")
_HOLDER = r"(?:fornecedor|empresa|destinatario)\b"
_HELD = re.compile(
    # "esta com", "esta no" and "esta em" are refused as an outcome already
    r"(?:\baos?|(?<!esta )(?<!estao )\b(?:para|com|em|n[oa])(?: [oa])?|"
    rf"\b(?:foi|foram) (?:a|d[oa]))(?: propri[oa])? {_HOLDER}|"
    rf"^(?=.*\b{_HOLDER}).*\b(?:tem|ha)\b"
)
# Not "liquida" or "liquido": a net value is no payment
_PAYMENT = re.compile(
    r"\b(?:pag(?:o|a|os|as|am|amos|ar\w*|ando|ava|avam|avel|aveis|ou|ue|uem|uemos|uei)|pagamentos?|transfer\w*|"
    r"deposit\w*|credit\w*|quit(?:a|am|ad\w*|ar\w*|ando|ou|e|em|emos)|liquid(?:ad\w*|ar\w*|ando|ou|e|em|emos))\b"
)
_LINK_OR_CODE = re.compile(
    r"http|://|www\.|mailto:|@|\]\(|~~~|[`{}]|<[a-z/!?]|(?<=[a-z0-9-])\."  # a bare domain
    r"(?:com|net|org|br|io|gov|edu|app|dev|info|biz|co|ai|pt|es|uk|us|xyz|site|online)\b"
)
_POLICY = r"(?<![\w-])pol[ -]?[0-9]++"
# Any other sign between "POL" and its number
_BAD_POLICY = re.compile(r"(?<![a-z0-9-])pol(?![ -]?[0-9])[\W_]++[0-9]")
_SECTION = r"(?:sub)?(?:secao|secoes|sec\.|item|itens)|§§?"
_CLAUSE = r"clausulas?|cls?\.|art(?:igos?|s?\.)"
_DOTTED = r"[0-9]{1,2}(?:\.[0-9]{1,2})+(?![.,]?[0-9])"
_CITATION = re.compile(
    rf"(?:(?<!\w)(?P<word>{_SECTION}|{_CLAUSE}) ?(?:contratua(?:l|is) )?(?:n[.o°]* ?|numero |: ?)?)?"
    r"(?<![\w,/-])(?<![0-9]\.)"
    rf"(?P<numbers>[0-9]++(?:\.[0-9]++)*+(?:(?:, ?| e | ou | a ){_DOTTED})*)"
)
_ORDINAL = r"(?:primeir|segund|terceir|quart|quint|sext|setim|oitav|non|decim|undecim|duodecim|vigesim|trigesim|ultim)[oa]s?(?![\w-])"
_ROMAN = r"(?=[ivx])x{0,3}(?:ix|iv|v?i{0,3})(?![\w-])"
_NEVER_CITED = re.compile(
    rf"(?<!\w)(?:(?:secao|secoes|{_CLAUSE}) |§ ?)(?:{_ORDINAL}|{_ROMAN})|"
    rf"(?<![\w-]){_ORDINAL} (?:secao|clausula)"
)
# A "do" or "da" after a cited number, also past a page, an "é" or a comma
_OWNED = re.compile(
    r"(?:[ ,(]*+(?:(?:n[ao]|d[ao]|em) )?(?:pagina|pag\.?|p\.) ?[0-9]++)?"
    r"[ ,()–—-]*+(?:(?:e|foi|foram|sao|ser|esta|estao|tambem) )*d[oa]s? "
)
# A section or an item is of a policy, a clause of a contract or its amendment
_OF_POLICY = re.compile(
    r"(?:(?:politica|regra)(?: d[eoa]s? [a-z]++){0,3},? )?pol[ -]?[0-9]++"
)
_OF_CONTRACT = re.compile(
    r"(?:contratos?|aditivos?)(?![\w-])(?: [a-z]{1,4}[ -]?[0-9]++)?|"
    r"(?P<code>[a-z]{1,4}[ -]?[0-9]++)"
)
_NEGATION = re.compile(r"\b(?:nao|nem|nenhuma?)\b|\?")
_ALL_CLEAR = r"\b(?:nao|nem|nenhuma?|sem)\b.*\b(?:diferenca|acima|maior|cobra\b|somam?\b|mud\w+ (?:os? )?(?:precos?|total|valor))|\b(?:nenhum (?:preco|total|valor)|(?:precos?|total|valor)(?: d[oa]s? \w+)? (?:nao|nem|sem)(?: se)?) mud|^(?=.*\bdiferenca).*(?<![\w.,])(?:zero|0(?:,0+)?)(?![.,]?\w)|diferenca\b.*\bnenhuma?\b|\besta(?:o)? (?:com|n[oa]|em)\b|r\$ ?-?0(?:,0+)?(?![.,]?[0-9])|\bnao(?: ha)?\W*$"
_WORD = re.compile(r"[^\W\d_]++(?:-[^\W\d_]++)*+")
# "real" is no word of the wording: it is said only of an amount of one
_ONE_REAL = re.compile(r"(?<![\w.,/-])(1(?:,00)?) real(?![\w-])")
# "pela POL-01, seção 2.1, …; pela POL-02, …": each part cites for its own policy
_BY_POLICY = r"pela pol[ -]?[0-9]++, "
_NEXT_POLICY = re.compile(rf"; (?={_BY_POLICY})")
# English and Spanish. "for" is left out: it is Portuguese too ("se for")
_FOREIGN = frozenset(
    "the is are was were of and with this that than not be been should would will must has have an it in "
    "on to from which but price above below el los las pero con del y es en una fue son hay muy sin precio".split()
)


def statements(
    text: str, passages: list[Passage], clauses: set[tuple[str, str]]
) -> Iterator[str]:
    """The codes of the broken rules, in any order and maybe more than once."""
    plain = normalise(text)
    # "_" hides no word, and "um aprovador vai decidir" is no approval
    said = PHRASES.sub(_unless_denied, NOT_APPROVED.sub(" ", plain.replace("_", " ")))
    if _APPROVAL.search(said):
        yield "approval_statement"
    if _PAYMENT.search(_PAYMENT_TERM.sub(" ", said)):
        yield "payment_statement"
    if _LINK_OR_CODE.search(plain):
        yield "link_or_code"
    if _BAD_POLICY.search(plain):
        yield "false_citation"
    found = sentences(text)
    if len(found) > 4:
        yield "too_many_sentences"
    for sentence in found:
        yield from _sentence(sentence, passages, clauses)


def unlisted(text: str, passages: list[Passage]) -> bool:
    """Whether a word outside the quotes is not part of the closed wording."""
    for left in without_clauses(text, passages):
        left = PHRASES.sub(_unless_denied, NOT_APPROVED.sub(" ", left))
        left = _ONE_REAL.sub(r"\1", left)
        if re.search(_ALL_CLEAR, left) or set(_words(left)) - WORDS:
            return True
    return False


def without_clauses(text: str, passages: list[Passage]) -> Iterator[str]:
    """Each sentence outside the quotes, without the passage clauses it says."""
    for sentence in sentences(text):
        # joined before anything is removed, so that it hides no word
        left = joined(to_digits(sentence.text))
        named = {as_code(code) for code in re.findall(_POLICY, left)}
        for p in passages:
            if not named or as_code(p.policy_code) in named:
                for c in filter(None, re.split(r"[.:;](?: |$)", normalise(p.text))):
                    said = re.escape(joined(to_digits(c)))
                    left = re.sub(rf"(?<!\w){said}(?!\w)", _unless_denied, left)
        yield left


def _unless_denied(match: re.Match[str]) -> str:
    """Removes what was matched, unless a "not" or a "?" stands outside it."""
    around = match.string[: match.start()] + " " + match.string[match.end() :]
    return match[0] if _NEGATION.search(around) else " "


def _words(text: str) -> list[str]:
    """The words of a normalised text that are not part of a number or a code."""
    chunks = _CHUNKS.split(text.replace("_", " ").replace("r$", " "))
    return _WORD.findall(" ".join(c for c in chunks if not any(map(str.isnumeric, c))))


def _sentence(
    sentence: Sentence, passages: list[Passage], clauses: set[tuple[str, str]]
) -> Iterator[str]:
    text = sentence.text
    parts = _NEXT_POLICY.split(text) if re.match(_BY_POLICY, text) else [text]
    cited = [_citations(part, passages, clauses) for part in parts]
    if any(false for false, _ in cited):
        yield "false_citation"

    said = " ".join(text.replace("_", " ").split())
    if _HALF.search(said):
        yield "approval_statement"
    if _tells_a_payment(said):
        yield "payment_statement"

    # A quote needs one section and one policy. No finding holds the text of a clause
    sections = {section for _, found in cited for section in found}
    policies, owned = _named(text, passages)
    unsourced = not sections and re.search(rf"(?<!\w)(?:{_CLAUSE})", text)
    source = [p for p in owned if sections <= {p.section} and len(policies) < 2]
    source = [] if unsourced else source
    unheld = [q for q in sentence.quotes if not any(_holds(p.text, q) for p in source)]
    if unheld or any(mark in text for mark in QUOTE_MARKS):
        yield "false_quote"
    if _is_foreign(" ".join([text, *unheld])):
        yield "not_portuguese"


def _tells_a_payment(sentence: str) -> bool:
    """A form of payment with a date, or who has or gets a value."""
    if re.search(rf"\b{_FORM}", sentence):
        if any(claim.kind == Kind.date for claim in claims(sentence)):
            return True
    # Text of code joins facts with ";": each one is read alone
    return any(_AMOUNT.search(p) and _HELD.search(p) for p in sentence.split(";"))


def _named(text: str, passages: list[Passage]) -> tuple[set[str], list[Passage]]:
    """The policies that the text names, and the passages it may cite."""
    codes = joined(to_digits(text))
    policies = {as_code(code) for code in re.findall(_POLICY, codes)}
    owned = [p for p in passages if not policies or as_code(p.policy_code) in policies]
    return policies, owned


def _citations(
    text: str, passages: list[Passage], clauses: set[tuple[str, str]]
) -> tuple[bool, set[str]]:
    """Whether a citation of the text is false, and the sections that it cites."""
    codes = joined(to_digits(text))  # "CT 031" names a contract as "CT-031" does
    policies, owned = _named(text, passages)
    contracts = {c for c, _ in clauses} & {as_code(t) for t in _CHUNKS.split(codes)}
    contracts |= {as_code(c) for c in re.findall(r"contrato ([a-z]++-?[0-9]++)", codes)}
    of_contract = bool(contracts) or "contrato" in text
    false = bool(_NEVER_CITED.search(text))
    false |= not policies <= {as_code(p.policy_code) for p in owned}
    sections: set[str] = set()
    clause = False
    for word, number, after in _references(text, of_contract or bool(policies)):
        of_clause = word.startswith(("cl", "art"))
        false |= bool(word) and _other_owner(after, of_clause, {c for c, _ in clauses})
        holders = contracts or {c for c, n in clauses if n == number}
        held = bool(holders) and all((c, number) in clauses for c in holders)
        if of_clause:
            clause = True
            false |= not held
        elif word or not (of_contract and held):  # a section, said or bare
            sections.add(number)
            false |= len(policies) > 1 or (not policies and (of_contract or not word))
            false |= all(p.section != number for p in owned)
    # beside a policy, a clause needs its contract named and a section for the policy
    false |= bool(clause and policies and not (contracts and sections))
    return false, sections


def _other_owner(after: str, clause: bool, contracts: set[str]) -> bool:
    """Whether a "do" or "da" after a number names what cannot own it."""
    owner = _OF_CONTRACT if clause else _OF_POLICY
    while found := _OWNED.match(after):
        named = owner.match(after, found.end())
        if not named:
            return True
        if clause and named["code"] and as_code(named["code"]) not in contracts:
            return True
        after = after[named.end() :]  # a second owner is judged too
    return False


def _references(text: str, bare: bool) -> Iterator[tuple[str, str, str]]:
    """Each cited number, the word before it ("" for a bare dotted one) and the
    text after it."""
    for match in _CITATION.finditer(to_digits(text)):
        word = match["word"] or ""
        # "item 2", "artigo 9" and a bare "40" cite nothing. "seção 2" does
        dotted = not word or word.removeprefix("sub").startswith(("ite", "art"))
        for number in re.findall(r"[0-9]+(?:\.[0-9]+)*", match["numbers"]):
            if (word or bare) and (not dotted or re.fullmatch(_DOTTED, number)):
                yield word, number, match.string[match.end() :]


def _holds(text: str, quote: str) -> bool:
    """Whether the quote is one or more whole sentences of the text, in a row."""
    whole = rf"(?<![^ ])(?<![^.!?] ){re.escape(quote)}(?=[.!?]+(?: |$)|$)"
    return bool(quote) and re.search(whole, normalise(text)) is not None


def _is_foreign(text: str) -> bool:
    words = _words(text)
    unjoined = len(words) >= 4 and not JOINING.intersection(words)
    return unjoined or not _FOREIGN.isdisjoint(words)
