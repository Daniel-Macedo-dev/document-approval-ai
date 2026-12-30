"""The closed wording of an explanation: normalised words, phrases and shapes."""

import re
from typing import NamedTuple

from app.statuses import Reason

# Words that join others. A sentence in Portuguese has one of them
JOINING = frozenset(
    "o a os as um uma uns umas de do da dos das d em no na nos nas que nao e ou se ao aos com por para "
    "pelo pela pelos pelas mais mas como ate sem sob sobre entre este esta esse essa isso isto foi foram "
    "ser sao estao ha tem seu sua nenhum nenhuma".split()
)
# With JOINING, every word that may be said. None states or advises an outcome
WORDS = JOINING | frozenset(
    "abaixo acima aditivo antecipacao antes ativo cada caso citados clausula clausulas cnpj cobra cobrada cobradas cobrado cobrados "
    "compra condicao condicoes contratado contrato contratos data depois dias diferenca diz documento ela empresa "
    "entrega fiscal fixa for forma fornecedor item itens limite liquido maior maximo menor muda mudam "
    "mudaram mudou nota notas pagamento pagina paginas peca pede pedido planilha politica prazo preco precos "
    "primeiro quantidade reais recebida registro regra secao secoes segundo sexta-feira soma somam tambem tolerancia total tratam "
    "unidade unidades unitario valor vence vencimento ver vigencia "
    "cadastro calculado cita citado destinatario difere erp informado linha linhas outro "
    "pedidos propria varias varios "
    "art cl inc ltda n o p pag sec sr sra".split()  # of a reference or a name
)
NOT_APPROVED = re.compile(
    r"\bnao foi aprovad[oa](?= e (?:espera|aguarda|precisa|exige)\b)"
)
# Whole clauses of the text of code whose "não" or "sem" denies only that clause.
# They are taken out first, so they refuse nothing beside them in a sentence
NOT_KNOWN = re.compile(
    r"(?:^|(?<=[;,] ))(?:"
    r"sem (?:resposta do erp|fornecedor identificado|um pedido valido), nao foi possivel conferir "
    r"(?:o fornecedor|o pedido|a quantidade|o preco|o total no pedido|a duplicidade|o vencimento|o contrato)|"
    r"a conferencia nao foi feita|o pedido nao tem um item do documento|"
    r"nao ha registro de entrega de um item|nao ha preco de contrato para um item|"
    r"ha paginas que nao foram lidas|o fornecedor do documento esta sem cadastro no erp"
    r")(?=\.?(?:;|$))"
)
# The outcome, and words that could approve elsewhere, only as a whole phrase
PHRASES = re.compile(
    r"\b(?:(?:precisam? d[ea]|exigem?|aguardam?|esperam?) (?:uma |a )?revisao(?: por uma pessoa)?|"
    r"uma? (?:pessoa|aprovador) (?:precisa|deve|vai) decidir|(?:esperam?|aguardam?) (?:a decisao de )?uma pessoa|"
    r"pass(?:a|am|ou|aram) d[oa]s? (?=contratado|maximo|total|preco|pedido|contrato)|"
    r"(?<!\w )conforme (?=[ao] )|vencimento correto e(?= [0-9])|em primeiro lugar|"
    r"(?:no|[0-9]+) dia|(?:antes|depois) do permitido|(?:regra|o que) vale|"
    r"fornecedor do documento esta inativo|total da nota e (?:nulo|negativo)|valor negativo|valores negativos|"
    r"outro documento parece ser o mesmo|"
    r"pedido citado no documento (?:esta (?:encerrado|cancelado)|e inexistente no erp)|"
    r"soma cobrada no pedido e de no minimo(?= r\$)|soma das quantidades|quantidade e nula ou negativa|"
    r"esta fora da vigencia do contrato|as datas de inicio e fim da vigencia estao invertidas|"
    r"ha um preco unitario nulo ou negativo|prazo de pagamento e negativo|ha um dado incerto|"
    r"falta um dado para a conferencia|falta o total de outra nota do pedido|a leitura do documento falhou|"
    r"ha contratos com dados que diferem|o documento cita varios vencimentos|"
    r"o documento tem itens demais para a leitura completa|falta o contrato que o aditivo cita|"
    r"(?<!\w )valem? (?=[ao]s? ))\b"
)
# With WORDS, what may follow a number: words of PHRASES, and "dizem" before a quote
PHRASE_WORDS = frozenset(
    "aguarda aguardam aprovador conforme correto decidir decisao deve dia dizem "
    "espera esperam exige exigem passa passam passaram passou permitido pessoa "
    "precisa precisam revisao vai vale valem".split()
)

# A sentence with one of these compares two things
COMPARES = re.compile(
    r"\b(?:abaixo|acima|antecipacao|antes|depois|maior|menor|mais|muda\w*|mudou|"
    r"passa|passam|passou|passaram|ate|sob|sobre|entre|como|vencimento correto|"
    r"no (?:prazo|limite|dia permitido)|"
    # "the same as", said with none of the words above
    r"(?:e|sao|esta|estao) (?:(?:o|a|os|as) )?"
    r"(?:d[oa]s?|contratad[oa]s?|recebid[oa]s?|permitid[oa]s?|conforme|maximo|limite)|"
    r"tem (?:[oa] )?(?:preco|prazo|total|quantidade|valor|vencimento) d[eoa]s?|"
    r"(?:cobra|soma|pede) [oa] (?:(?:preco|total|valor|quantidade) )?"
    r"(?:d[oa]s?|contratad[oa]|recebid[oa]|maximo|limite))\b"
)


class Shape(NamedTuple):
    """One way to say the comparison of a finding, the invoice side first."""

    reason: Reason
    down: bool  # says "less", which only a computed total can be
    pattern: re.Pattern[str]  # "before" and "after" the word of the direction


# A number or a code, and its unit. A number of days is never a subject's own value
_NUMBER = r"(?:-?r\$ ?)?-?[a-z]*+[0-9](?:[\w%./-]|,(?=[0-9]))*+"
_UNIT = r"unidades?|reais"
_VALUE = rf"{_NUMBER}(?: (?:dias?|{_UNIT}))?"
_SAID = rf"(?:,? (?:de |em )?{_NUMBER}(?: (?:{_UNIT}))?,?)?"
_ABOVE = (
    r"(?:acima(?: d(?:e|[oa]s?))?|pass(?:a|ou) d(?:e|[oa]s?)|"
    r"mais (?:do )?que(?: [oa]s?)?|maior(?: (?:do )?que(?: [oa]s?)?)?)"
)
_BELOW = r"(?:abaixo(?: d(?:e|[oa]s?))?|menor(?: (?:do )?que(?: [oa]s?)?)?)"
_THEN = (
    r"(?:(?:,(?: e| por isso)?|;) "
    r"(?:uma pessoa precisa decidir|a nota precisa de revisao(?: por uma pessoa)?))?"
)


def _shape(
    reason: Reason, before: str, direction: str, after: str, down: bool = False
) -> Shape:
    pattern = rf"(?:(?:se|por isso,) )?{before} {direction}"
    return Shape(reason, down, re.compile(rf"{pattern}(?P<after>{after}){_THEN}"))


def _subject(words: str) -> str:
    """The subject and its value, a verb and the amount of the difference."""
    amount = rf"(?P<amount>(?: {_VALUE}(?: a)?)?)"
    return rf"(?P<before>{words}{_SAID})(?: (?:esta|e|for))?{amount}"


_INVOICE_TOTAL = r"o total(?: cobrado| da nota)*"
_DUE = r"(?:o vencimento(?: da nota)?|a nota vence)"
SHAPES = (
    _shape(
        Reason.price_above_contract,
        _subject(rf"o preco(?: unitario| cobrado| da nota| do item {_VALUE})*"),
        _ABOVE,
        rf"(?: (?:preco )?(?:do )?contrat(?:o|ado))?{_SAID}"
        rf"(?: do contrato(?: {_VALUE})?)?",
    ),
    _shape(
        Reason.quantity_above_allowed,
        _subject(rf"a quantidade(?: cobrada| da nota| do item {_VALUE})*"),
        _ABOVE,
        rf"(?: (?:quantidade )?(?:do )?(?:pedido|limite))?{_SAID}",
    ),
    _shape(
        Reason.total_above_tolerance,
        _subject(
            rf"(?:{_INVOICE_TOTAL}|(?:a nota|ela)(?: tambem)? cobra|"
            # "é" before the value, or "é de no mínimo" when the sum is not whole
            r"a soma cobrada no pedido(?: e(?: de no minimo(?= r\$))?)?)"
        ),
        _ABOVE,
        rf"(?: (?:total )?(?:do )?(?:pedido|maximo|limite))?{_SAID}",
    ),
    *(
        _shape(reason, _subject(words), direction, after, down)
        for direction, down in ((_ABOVE, False), (_BELOW, True))
        for reason, words, after in (
            (
                Reason.total_differs,
                _INVOICE_TOTAL,
                rf"(?: soma(?: dos itens)?)?{_SAID}",
            ),
            (
                Reason.line_total_differs,
                rf"o total do item(?: {_VALUE})?(?: da nota)?",
                _SAID,
            ),
        )
    ),
    _shape(
        Reason.due_too_early,
        _subject(_DUE),
        "antes",
        rf" do (?:permitido|prazo(?: do contrato)?){_SAID}",
    ),
    _shape(
        Reason.due_too_early,
        _subject(r"o prazo(?: de pagamento)?(?: da nota)?"),
        "menor (?:do )?que o",
        " do contrato",
    ),
    _shape(
        Reason.due_too_early,
        r"(?P<before>o vencimento(?: da nota)?)(?P<amount>)",
        "correto e",
        r" [0-9]{1,4}[/.-][0-9]{1,2}[/.-][0-9]{1,4}",  # a date, no other number
    ),
)
