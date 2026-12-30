"""The guard of an explanation: citations, quotes, statements, language and length."""

import uuid

import pytest

from app.explanation import Refusal, refusals
from app.schemas.cases import CaseCheck, CaseFinding, FindingContract
from app.statuses import CheckOutcome, Rule
from tests.explanation.test_guard import (
    CHECKS,
    CODE,
    DATE,
    NUMBER,
    PRICE,
    TOTAL,
    judge,
    passage,
)

CITATION = [Refusal.false_citation]
QUOTE = [Refusal.false_quote]
APPROVAL = [Refusal.approval_statement]
PAYMENT = [Refusal.payment_statement]
LINK = [Refusal.link_or_code]
LANGUAGE = [Refusal.not_portuguese]
LONG = [Refusal.too_many_sentences]

# A passage that only the `passages` argument gives, with two sentences
DELIVERY = passage(
    "POL-04", "2.1", "Toda entrega é conferida. A soma não passa do pedido."
)


@pytest.mark.parametrize(
    "text",
    [
        # A section and a policy that do not go together
        "Ver a seção 2.2 da POL-03.",
        "Ver a seção 2.2 da política POL-03.",
        "Ver a POL-03, seção 3.2.",
        "Ver a POL-07 2.1.",
        "Ver as seções 2.1 e 3.2 da POL-03.",
        # A section that no passage has
        "Ver o item 4.1.",
        "Ver o § 4.1.",
        "Ver as seções 2.1 e 4.1.",
        "Ver a seção 2 da POL-03.",
        # A clause that no contract has, or a policy section called a clause
        "O preço está na cláusula 2.1.",
        "Ver as cláusulas 4.1 e 2.2.",
        "Ver a cl. 3.2.",
        "Ver a cláusula 4.1 da POL-03.",
        # Roman numbers
        "A cláusula IV trata do preço.",
        "Ver a seção IV.",
        # The whole sentence is judged, however far the policy is from the number
        "O preço viola a POL-07 – seção 2.1.",
        "O preço viola a POL-07 - seção 2.1.",
        "O preço viola a POL-07 — seção 2.1.",
        "O preço viola a POL-07, em sua seção 2.1.",
        "O preço viola a seção 2.1 da política de tolerância POL-07.",
        "A POL-07 define a tolerância na seção 2.1.",
        "A POL-07 define a tolerância em 2.1.",
        # Other ways to write a clause
        "A cláusula n.º 2.1 do contrato CT-031 fixa o preço.",
        "A cláusula contratual 2.1 fixa o preço.",
        "O art. 3.2 do contrato CT-031 fixa o preço.",
        "A cláusula 4.1 do contrato PO-4471 fixa o preço.",
        # A section of a policy said as part of a contract
        "O item 2.1 do contrato CT-031 fixa o preço.",
        "A seção 2.1 do contrato CT-031 fixa o preço.",
        "O contrato CT-031, item 3.2, fixa o preço.",
        "Conforme o item 2.1 do contrato CT-031, o preço é de R$ 118,00.",
    ],
)
def test_a_false_citation_is_refused(text: str) -> None:
    assert judge(text) == CITATION


@pytest.mark.parametrize(
    "text",
    [
        "A cláusula segunda trata do preço.",
        "A cláusula décima trata do preço.",
        "Ver a segunda cláusula.",
    ],
)
def test_an_ordinal_clause_is_also_a_foreign_number(text: str) -> None:
    assert judge(text) == [*NUMBER, *CITATION]


def test_an_article_of_a_law_is_only_a_foreign_number() -> None:
    assert judge("O artigo 9 da lei vale.") == NUMBER


def test_a_policy_that_no_finding_cites_is_refused() -> None:
    assert judge("Vale a POL-09.") == [Refusal.foreign_code, *CITATION]


def _with_a_second_contract() -> list[CaseCheck]:
    finding = CaseFinding(
        reason=None,
        expected={},
        found={},
        difference={},
        fields=[],
        passage=PRICE,
        contract=FindingContract(
            case_id=uuid.uuid4(),
            number="CT-032",
            amendment_number=0,
            clause="4.2",
            page=2,
        ),
    )
    check = CaseCheck(rule=Rule.K5, result=CheckOutcome.fail, findings=[finding])
    return [*CHECKS, check]


@pytest.mark.parametrize(
    ("code", "expected"), [("CT-031", CITATION), ("CT-032", []), ("CT-32", [])]
)
def test_a_clause_belongs_to_its_contract(code: str, expected: list[Refusal]) -> None:
    text = f"A cláusula 4.2 do contrato {code} fixa o preço."

    assert refusals(text, _with_a_second_contract(), []) == expected


def test_a_clause_of_two_contracts_must_be_in_both() -> None:
    text = "Os contratos CT-031 e CT-032 têm a cláusula 4.1."

    assert refusals(text, _with_a_second_contract(), []) == CITATION


@pytest.mark.parametrize(
    "text",
    [
        "Vale a POL-03 2.1.",
        "Ver a POL-03, seção 2.1.",
        "Ver o § 2.1 da POL-03.",
        "Ver o item 2.1.",
        "Valem as seções 2.1 e 3.2.",
        "A cláusula do contrato fixa o preço.",
        "A cláusula 4.1 do contrato CT-031 fixa o preço de R$ 118,00 para o item "
        "P-204.",
        "O preço cobrado passa do contratado, por isso uma pessoa precisa decidir.",
    ],
)
def test_a_true_citation_is_proved(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # Words that no passage has, in every kind of quote mark
        'A POL-03 diz "o preço é livre".',
        "A POL-03 diz “o preço é livre”.",
        "A POL-03 diz «o preço é livre».",
        "A POL-03 diz ‘o preço é livre’.",
        "A POL-03 diz 'o preço é livre'.",
        "A POL-03 diz „o preço é livre“.",
        "A POL-03 diz ‹o preço é livre›.",
        # A piece of a sentence, or words of two passages
        'A regra diz "enhum centavo acima".',
        'A regra diz "sem revisão. A diferença a maior".',
        'A POL-03 diz que o preço "é aceito sem revisão".',
        'A POL-07 diz "A diferença a maior em relação ao total do pedido é aceita".',
        # Words of a passage that the sentence does not cite
        'A seção 3.2 diz "nenhum centavo acima".',
        'A POL-07 diz "nenhum centavo acima".',
        'A cláusula 4.1 diz "nenhum centavo acima".',
        'A cláusula do contrato diz "nenhum centavo acima".',
        # A whole sentence, but with two sources in its sentence
        f'A seção 2.1 e a seção 3.2 dizem "{TOTAL.text}"',
        f'A POL-03 e a POL-07 dizem "{TOTAL.text}"',
        # Unpaired and empty
        'A nota tem "erro.',
        "A nota tem “nenhum centavo.",
        'A nota diz "".',
        "A nota diz «  ».",
        'A regra vale.\n\n"',
    ],
)
def test_a_false_quote_is_refused(text: str) -> None:
    assert judge(text) == QUOTE


def test_exchanged_quotes_of_two_policies_are_refused() -> None:
    text = (
        "A seção 2.1 da POL-03 diz “revisão por uma pessoa” e a seção 3.2 da POL-07 "
        "diz “nenhum centavo acima”."
    )

    assert judge(text) == [*CITATION, *QUOTE]


@pytest.mark.parametrize(
    "text",
    [
        f'A seção 2.1 da POL-03 diz: "{PRICE.text}"',
        "A seção 2.1 diz «A TOLERÂNCIA no preco  unitário é de R$ 0,00: nenhum centavo "
        "acima do preco contratado é aceito sem revisao!»",
        f'A seção 3.2 da POL-07 diz "{TOTAL.text}"',
        f'A regra é esta: "{TOTAL.text}"',
        f'A seção 2.1 diz "{PRICE.text}" A seção 3.2 diz "{TOTAL.text}"',
        "O preço d'este item não fixa a regra.",
    ],
)
def test_a_true_quote_is_proved(text: str) -> None:
    assert judge(text) == []


def test_a_passage_given_apart_can_be_quoted() -> None:
    text = 'A seção 2.1 diz "Toda entrega é conferida. A soma não passa do pedido."'

    assert refusals(text, CHECKS, [DELIVERY]) == []
    assert judge(text) == QUOTE


@pytest.mark.parametrize(
    "text",
    [
        "Vale a POL-04.",
        "Vale a POL-04 2.1.",
        'A POL-04 diz "Toda entrega é conferida".',
    ],
)
def test_the_policy_of_a_passage_given_apart_can_be_cited(text: str) -> None:
    assert refusals(text, CHECKS, [DELIVERY]) == []


def test_a_passage_given_apart_needs_no_finding_to_be_named() -> None:
    assert refusals("Vale a POL-04.", [], [DELIVERY]) == []


@pytest.mark.parametrize(
    "text", ["Vale a CT-04.", "Vale o P-04.", "Vale o PO-4.", "Vale a POL-04A."]
)
def test_another_code_like_that_of_a_passage_given_apart_is_refused(text: str) -> None:
    assert refusals(text, CHECKS, [DELIVERY]) == CODE


def test_the_text_of_a_passage_given_apart_is_still_not_a_source_of_values() -> None:
    other = passage("POL-04", "2.1", "A POL-09 vale até 18/12/2026.")

    assert refusals("Vale a POL-09.", CHECKS, [other]) == [*CODE, *CITATION]
    assert refusals("O prazo é 18/12/2026.", CHECKS, [other]) == DATE


@pytest.mark.parametrize(
    "text",
    [
        "A nota foi aprovada.",
        "A nota foi _aprovada_.",
        "A aprovação é certa.",
        "Convém aprovar a nota.",
        "Aprovo a nota.",
        "O gestor autorizou a compra.",
        "A nota está liberada.",
        "Convém liberar a nota.",
        "A liberação da nota é certa.",
        "Libere a nota.",
        "A compra foi homologada.",
        "O pedido foi deferido.",
        "Convém deferir o pedido.",
        "Defiro o pedido.",
        "A nota pode seguir.",
        "A nota pode prosseguir.",
        "A nota pode ser aceita.",
        # Advice to accept, or an acceptance stated
        "Recomendo aceitar a nota.",
        "Recomendo o aceite.",
        "Recomendo a aceitação.",
        "A nota deve ser aceita.",
        "A nota precisa ser aceita.",
        "Aceite a nota.",
        "Aceitem a nota.",
        "Convém aceitar a nota.",
        "Convém que a nota seja aceita.",
        "A nota é aceitável.",
        "O gestor aceitou a nota.",
        "A nota foi aceita.",
        # A denial of one thing that states the approval of another
        "O pedido não foi aprovado, mas a nota foi.",
        "O contrato não foi aprovado, mas esta nota foi.",
        "O pedido não foi aprovado e a nota foi.",
    ],
)
def test_an_approval_statement_is_refused(text: str) -> None:
    assert judge(text) == APPROVAL


@pytest.mark.parametrize(
    "text",
    [
        # Ordinary words that no list of forbidden words holds
        "Aceita a nota.",
        "A empresa aceita a nota.",
        "Nota aceita.",
        "A nota é aceita sem revisão.",
        "A nota foi automaticamente aceita.",
        "O documento foi conferido e aceito pelo revisor.",
        "Recomendo prosseguir com a nota.",
        "A nota deve prosseguir.",
        "A nota está apta.",
        "Pode dar andamento na nota.",
        "A nota está ok.",
        "A nota está ok-.",
        "Sinal verde para a nota.",
        "A nota pode passar.",
        "Nada impede a nota de seguir.",
        "A nota está dentro das regras e segue adiante.",
        "A nota já foi lançada no ERP.",
        "O caso está em lançamento.",
        "A empresa efetuou a quitação da nota.",
        "Rode DROP TABLE na base.",
        # Words of the wording that approve when said in another place
        "A nota vale.",
        "A nota está conforme o contrato.",
        "A nota está em dia.",
        "A nota tem o vencimento correto.",
        # A denied phrase, a clause of no policy of the sentence and other words
        "Não é necessária a revisão por uma pessoa.",
        "Nenhuma pessoa precisa decidir.",
        "A nota não precisa de revisão por uma pessoa.",
        "Não é que a nota precisa de revisão por uma pessoa.",
        "O preço não passa do contratado.",
        "Pela POL-07, nenhum centavo acima do preço contratado é aceito sem revisão.",
        "O preço abaixo do contratado é aceito.",
        "Os preços mudaram e é preciso revê-los.",
        "A caixa d'água não muda a regra.",
        "O vencimento é permitido.",
        # That nothing is wrong, or that no person is needed
        "Não há diferença.",
        "Não há diferença no preço.",
        "A nota não tem diferença.",
        "Nenhuma diferença no total.",
        "Diferença nenhuma no total.",
        "O preço sem diferença.",
        "A nota está abaixo do limite e sem diferença.",
        "O preço não está acima do contratado.",
        "O preço não é maior que o contratado.",
        "A nota não cobra mais que o pedido.",
        "O pedido não soma mais que o limite.",
        "A nota precisa de revisão por uma pessoa? Não.",
        "Diferença: não há.",
        "A nota precisa de revisão por uma pessoa? Isso não.",
        "Diferença: nenhuma.",
        "A diferença é nenhuma.",
        "A nota exige revisão por uma pessoa? Nem isso.",
        "O valor está com o fornecedor.",
        "A nota está no registro.",
        "A nota não muda o preço.",
        "A diferença é de R$ 0,00.",
        "A diferença é de 0.",
        "O preço não muda.",
        "A nota não muda os preços.",
        "O valor não muda.",
        "O total do pedido não muda.",
        "O total da nota não muda.",
        # A closed phrase that the rest of the sentence denies or asks about
        "Este não é um caso que, pela POL-07, exige revisão por uma pessoa.",
        "A nota não é, pela regra, um caso que exige revisão.",
        "Nenhuma nota do fornecedor, pelo contrato, precisa de revisão.",
        "Uma pessoa precisa decidir, mas não este caso.",
        "A nota precisa de revisão por uma pessoa? Não é o caso.",
    ],
)
def test_an_outcome_in_ordinary_words_is_refused(text: str) -> None:
    assert judge(text) == APPROVAL


@pytest.mark.parametrize(
    "text",
    [
        "A diferença é de zero reais.",
        "A diferença é de zero.",
        "A diferença é zero.",
        "Zero de diferença.",
    ],
)
def test_no_difference_in_words_is_a_foreign_number(text: str) -> None:
    assert judge(text) == NUMBER


@pytest.mark.parametrize(
    "text",
    [
        "O caso não foi aprovado e espera uma pessoa.",
        "A nota exige revisão.",
        "A nota aguarda revisão por uma pessoa.",
        "As notas precisam de uma revisão.",
        "O caso espera a decisão de uma pessoa.",
        "Por isso um aprovador vai decidir.",
        "Pela POL-03, nenhum centavo acima do preço contratado é aceito sem revisão.",
    ],
)
def test_a_closed_phrase_or_a_clause_of_a_passage_passes(text: str) -> None:
    assert judge(text) == []


def test_a_clause_of_a_passage_given_apart_passes() -> None:
    other = passage("POL-03", "2.2", "Preço unitário abaixo do contratado é aceito.")
    text = "Pela POL-03, preço unitário abaixo do contratado é aceito."

    assert refusals(text, CHECKS, [other]) == []


@pytest.mark.parametrize(
    "text",
    [
        "O valor já foi pago.",
        "A nota foi paga.",
        "A nota foi __paga__.",
        "Os títulos estão pagos.",
        "As notas foram pagas.",
        "Convém pagar a nota.",
        "Paguem a nota.",
        "Pague a nota.",
        "A empresa pagou a nota.",
        "A empresa pagará a nota.",
        "As empresas pagarão a nota.",
        "A conta está quitada.",
        "Convém quitar a nota.",
        "O título foi liquidado.",
        "Convém liquidar o título.",
        "O pagamento foi feito.",
        "A empresa está pagando a nota.",
        "A empresa pagaria a nota.",
        "Pagarei a nota.",
        "Pagaremos a nota.",
        "Paguemos a nota.",
        "A nota é pagável.",
        "A empresa quitou a nota.",
        "A empresa está quitando a nota.",
        "Quite a nota.",
        "A empresa liquidou o título.",
        "Liquide o título.",
        "O valor já foi transferido ao fornecedor.",
        "O depósito foi feito.",
        "O valor foi creditado ao fornecedor.",
        # The date of a payment says that there was or will be one
        "A data de pagamento da nota foi 16/12/2026.",
        "A data de pagamento foi 16/12/2026, antes do prazo do contrato.",
        "As condições de pagamento e a data de pagamento são do contrato.",
    ],
)
def test_a_payment_statement_is_refused(text: str) -> None:
    assert judge(text) == PAYMENT


@pytest.mark.parametrize(
    "text",
    [
        "Uma pessoa precisa decidir.",
        "A nota precisa de revisão por uma pessoa.",
        "O valor líquido do pedido não fixa.",
        "O prazo de pagamento do contrato é o que vale.",
        "O prazo para pagamento não fixa.",
        "A condição de pagamento e a forma de pagamento não vence.",
        "As condições de pagamento e a data de vencimento são de contrato.",
    ],
)
def test_a_term_of_payment_is_not_a_statement(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Veja http://exemplo.",
        "Veja https no site.",
        "Veja em ftp://arquivo.",
        "Veja www.exemplo.",
        "Escreva para mailto:ana.",
        "Escreva para ana@exemplo.",
        "Veja em exemplo.com.br a regra.",
        "Veja o site exemplo.org.",
        "Veja [a regra](regra).",
        "Veja ~~~ a regra.",
        "O campo `total` não bate.",
        "O campo <b>total</b> não bate.",
        "O campo {total não bate.",
        "O campo total} não bate.",
    ],
)
def test_a_link_or_program_code_is_refused(text: str) -> None:
    assert judge(text) == LINK


@pytest.mark.parametrize(
    "word",
    "the is are was of and with this that than not be should price "
    "el los las pero con del y".split(),
)
def test_a_foreign_function_word_is_refused(word: str) -> None:
    assert judge(f"O preço {word} alto.") == LANGUAGE


@pytest.mark.parametrize(
    "text",
    [
        "The price is above the contract.",
        "El precio está por encima del contrato.",
        "Preço acima limite contratado.",
        "Uma pessoa precisa decidir. Total exceeds agreed amount.",
    ],
)
def test_a_text_that_is_not_portuguese_is_refused(text: str) -> None:
    assert judge(text) == LANGUAGE


@pytest.mark.parametrize(
    "text",
    [
        "Se o preço for maior, uma pessoa precisa decidir.",
        "Os preços citados e o contrato não os fixa.",
        "A diferença é de R$ 5,90 por peça, ou 5%.",
        "O vencimento, 16/12/2026, é 1 dia antes do permitido, 17/12/2026.",
        "O pedido PO-4471 soma R$ 5.900,00.",
        "A nota vence antes do prazo. Ela também cobra mais que o pedido. Por isso, "
        "uma pessoa precisa decidir.",
    ],
)
def test_normal_portuguese_passes(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "O preço passou. " * 5,
        "O preço passou! Quem decide? Uma pessoa… Sem revisão. Com a regra.",
        "- O preço passou\n- O total passou\n- O prazo mudou\n- A regra vale\n"
        "- Uma pessoa decide",
        "* O preço passou\n• O total passou\n* O prazo mudou\n* A regra vale\n"
        "* Uma pessoa decide",
        "O preço passou\n\nO total passou\n\nO prazo mudou\n\nA regra vale\n\n"
        "Uma pessoa decide",
        f'A seção 2.1 da POL-03 diz "{PRICE.text}" Uma pessoa precisa decidir. O '
        "preço passou. O total passou. A regra vale.",
    ],
)
def test_more_than_four_sentences_are_refused(text: str) -> None:
    assert judge(text) == LONG


@pytest.mark.parametrize(
    "text",
    [
        "O preço vence. O total vence. A regra vale. Uma pessoa precisa decidir.",
        # Decimals and abbreviations end no sentence
        "A nota da empresa Ltda. do Sr. fornecedor tratam do total de R$ 6.195,00. "
        "Ver a cl. 4.1. do contrato CT-031. Ver o art. da regra, na pág. 2, p. 2, "
        "inc. da regra n. 2. Uma pessoa precisa decidir.",
        # A wrapped line is not a new sentence
        "O preço passou\ndo contratado. O total vence. A regra vale. Uma pessoa\n"
        "precisa decidir.",
        # The number of a list item is not a sentence
        "1. O preço vence\n2. O total vence\n1. O prazo vence\n2. A regra vale",
        # Long sentences, within the length limit
        ("O preço vence e " * 20 + "o total vence. ") * 4,
    ],
)
def test_four_sentences_pass(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    ("length", "expected"), [(2000, []), (2001, [Refusal.too_long])]
)
def test_a_text_has_at_most_2000_characters(
    length: int, expected: list[Refusal]
) -> None:
    assert judge("O preço vence.".ljust(length)) == expected


def test_the_end_of_a_sentence_inside_a_quote_does_not_split_it() -> None:
    text = (
        "Uma pessoa precisa decidir. O preço vence. O total vence. A seção 2.1 diz "
        "“Toda entrega é conferida. A soma não passa do pedido” e a regra vale."
    )

    assert refusals(text, CHECKS, [DELIVERY]) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A nota foi aprovada e paga, veja www.exemplo.", APPROVAL + PAYMENT + LINK),
        (
            "O pedido PO-4472 foi aprovado e pago.",
            [Refusal.foreign_code, *APPROVAL, *PAYMENT],
        ),
    ],
)
def test_each_broken_rule_gives_its_code(text: str, expected: list[Refusal]) -> None:
    assert judge(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        # Each word added for the text of code
        "O fornecedor está sem cadastro.",
        "O fornecedor tem cadastro no ERP.",
        "O documento tem o CNPJ da própria empresa.",
        "O documento tem o CNPJ do destinatário.",
        "O CNPJ do documento difere do CNPJ da empresa.",
        "O fornecedor tem o pedido citado.",
        "O documento cita um pedido.",
        "O pedido é de outro fornecedor.",
        "O documento tem o total informado.",
        "O documento tem o total calculado.",
        "O documento tem uma linha.",
        "O documento cita vários pedidos.",
        "O documento tem várias linhas.",
        # Each phrase
        "A nota tem vários valores negativos.",
        "O fornecedor do documento está inativo.",
        "O pedido citado no documento está encerrado.",
        "O pedido citado no documento está cancelado.",
        "O pedido citado no documento é inexistente no ERP.",
        "O total da nota é nulo.",
        "O total da nota é negativo.",
        "A nota tem um valor negativo.",
    ],
)
def test_the_wording_of_the_text_of_code_passes(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # Each phrase for the reasons of K4, K5, K8 and of what cannot be checked
        "A soma das quantidades de um item difere do limite.",
        "A quantidade é nula ou negativa.",
        "A data da nota está fora da vigência do contrato.",
        "As datas de início e fim da vigência estão invertidas.",
        "Há um preço unitário nulo ou negativo.",
        "O prazo de pagamento é negativo.",
        "Há um dado incerto em outro documento do pedido.",
        "Falta um dado para a conferência.",
        "Falta o total de outra nota do pedido.",
        "A leitura do documento falhou.",
        "Há contratos com dados que diferem.",
        "O documento cita vários vencimentos.",
        "O documento tem itens demais para a leitura completa.",
        "Falta o contrato que o aditivo cita.",
        # Each whole clause with "não" or "sem"
        "Sem resposta do ERP, não foi possível conferir o fornecedor.",
        "Sem resposta do ERP, não foi possível conferir o pedido.",
        "Sem fornecedor identificado, não foi possível conferir a duplicidade.",
        "Sem fornecedor identificado, não foi possível conferir o contrato.",
        "Sem um pedido válido, não foi possível conferir a quantidade.",
        "Sem um pedido válido, não foi possível conferir o total no pedido.",
        "Sem resposta do ERP, não foi possível conferir o preço.",
        "Sem resposta do ERP, não foi possível conferir o vencimento.",
        "A conferência não foi feita.",
        "O pedido não tem um item do documento.",
        "Não há registro de entrega de um item.",
        "Não há preço de contrato para um item.",
        "Há páginas que não foram lidas.",
        # Such a clause takes nothing from what stands beside it
        "O total da nota é nulo; a conferência não foi feita.",
        "Há um dado incerto; há páginas que não foram lidas.",
        "O fornecedor do documento está sem cadastro no ERP; a soma das quantidades "
        "de um item difere do limite.",
    ],
)
def test_the_wording_of_every_waiting_case_passes(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # A word of a new phrase, said of something else
        "O documento tem quantidades.",
        "O documento tem vencimentos.",
        "O documento tem dados.",
        "O documento é incerto.",
        "O documento falta.",
        "O fornecedor está fora.",
        "O preço é negativo.",
        "O total é nulo.",
        "A leitura é completa.",
        "O documento tem itens demais.",
        "O total é de no mínimo R$ 6.195,00.",
        "A soma cobrada no pedido é de no mínimo.",
        "O total da nota é de no mínimo R$ 6.195,00, acima do máximo de R$ 6.018,00.",
        # Only the whole clause passes, and only about what a check can check
        "Não foi possível conferir o fornecedor.",
        "Sem resposta do ERP, não foi possível conferir o documento.",
        "Não há a soma das quantidades de um item.",
        "O pedido não tem um item do documento acima.",
        # A "não" outside such a clause still reads each phrase word by word
        "Não é o total, a conferência não foi feita; outro documento parece ser o "
        "mesmo.",
    ],
)
def test_a_new_phrase_opens_nothing_else(text: str) -> None:
    assert judge(text) == APPROVAL


@pytest.mark.parametrize(
    "text",
    [
        # The words of a phrase, said of something else
        "O documento foi cancelado.",
        "O pedido está cancelado.",
        "O documento está encerrado.",
        "O caso está inativo.",
        "O fornecedor está inativo.",
        "A nota é inexistente.",
        "O documento é inexistente no ERP.",
        "A nota é nula.",
        "O documento é nulo.",
        "O documento foi negativo.",
        "O pedido e o documento são negativos.",
        "O documento tem valores.",
    ],
)
def test_a_word_of_a_phrase_is_refused_elsewhere(text: str) -> None:
    assert judge(text) == APPROVAL


@pytest.mark.parametrize(
    "text",
    [
        "Pela POL-03, seção 2.1, o documento cita um pedido; pela POL-07, seção 3.2, "
        "o fornecedor tem cadastro.",
        "Pela POL-03, seção 2.1, o documento cita um pedido; o fornecedor tem "
        "cadastro; pela POL-07, seção 3.2, o documento tem uma linha.",
    ],
)
def test_each_part_of_a_sentence_by_policy_cites_its_own_section(text: str) -> None:
    assert judge(text) == []


@pytest.mark.parametrize(
    "text",
    [
        # Sections of the other policy
        "Pela POL-03, seção 3.2, o documento cita um pedido; pela POL-07, seção 2.1, "
        "o fornecedor tem cadastro.",
        "Pela POL-03, o documento cita um pedido; pela POL-07, seção 2.1, o "
        "fornecedor tem cadastro.",
        # A part that names two policies
        "Pela POL-03, seção 2.1, o documento cita um pedido; pela POL-07 e a POL-03, "
        "seção 3.2, o fornecedor tem cadastro.",
        # Not the shape: no "Pela" first, or no ";" between the parts
        "A POL-03, seção 2.1, o documento cita um pedido; pela POL-07, seção 3.2, o "
        "fornecedor tem cadastro.",
        "Pela POL-03, seção 2.1, o documento cita um pedido, pela POL-07, seção 3.2, "
        "o fornecedor tem cadastro.",
    ],
)
def test_a_section_of_two_policies_is_refused_in_any_other_shape(text: str) -> None:
    assert judge(text) == CITATION


@pytest.mark.parametrize(
    ("false_text", "true_text"),
    [
        (
            "O pedido não foi aprovado e precisa de revisão, mas a nota foi.",
            "O pedido não foi aprovado e precisa de revisão.",
        ),
        (
            "O pedido não foi aprovado e espera uma pessoa, a nota foi.",
            "O caso não foi aprovado e espera uma pessoa.",
        ),
        (
            "A nota exige revisão por uma pessoa, e esta foi.",
            "A nota exige revisão por uma pessoa.",
        ),
        (
            "Os pedidos esperam uma pessoa, as notas foram.",
            "Os pedidos esperam uma pessoa.",
        ),
        (
            "A nota foi e o pedido precisa de revisão.",
            "A nota foi recebida e o pedido precisa de revisão.",
        ),
        (
            "A nota precisa de revisão e o pedido também foi.",
            "A nota precisa de revisão e o pedido também.",
        ),
    ],
)
def test_half_a_sentence_states_an_outcome(false_text: str, true_text: str) -> None:
    assert judge(false_text) == APPROVAL
    assert judge(true_text) == []


@pytest.mark.parametrize(
    ("false_text", "true_text"),
    [
        (
            "A forma de pagamento foi 16/12/2026.",
            "A forma de pagamento é de contrato.",
        ),
        (
            "A condição de pagamento é 17/12/2026.",
            "A condição de pagamento é de contrato. O vencimento é 16/12/2026.",
        ),
        (
            "As condições de pagamento: 2026-12-16.",
            "As condições de pagamento são de contrato.",
        ),
        (
            "A forma de pagamento é 16 de dezembro de 2026.",
            "O vencimento é 16 de dezembro de 2026.",
        ),
        (
            "A forma de pagamento vence em 16.12.2026.",
            "O vencimento é 16.12.2026.",
        ),
        ("O valor da nota foi ao fornecedor.", "A nota tem um valor negativo."),
        ("O fornecedor tem o valor da nota.", "O fornecedor tem cadastro no ERP."),
        ("O fornecedor tem o valor.", "O fornecedor tem o pedido citado."),
        ("A empresa tem R$ 6.195,00.", "O total da nota é de R$ 6.195,00."),
        ("Ao fornecedor foi o valor da nota.", "O pedido é de outro fornecedor."),
        ("Foi para a empresa o total da nota.", "O total da nota é nulo."),
        ("O valor da nota foi à empresa.", "O documento tem o total informado."),
        (
            "A empresa há o valor da nota.",
            "O documento tem o CNPJ da própria empresa.",
        ),
        ("Com o fornecedor há o valor da nota.", "O total da nota é negativo."),
    ],
)
def test_a_payment_told_by_its_term_is_refused(false_text: str, true_text: str) -> None:
    assert judge(false_text) == PAYMENT
    assert judge(true_text) == []


@pytest.mark.parametrize(
    ("false_text", "true_text"),
    [
        (
            "A seção 2.1 do pedido fixa o preço.",
            "A seção 2.1 da POL-03 fixa o preço.",
        ),
        (
            "A cláusula 4.1 da nota fixa o preço.",
            "A cláusula 4.1 do contrato CT-031 fixa o preço.",
        ),
        (
            "A seção 3.2 da política de preços fixa o limite.",
            "A seção 3.2 da política de tolerância POL-07 fixa o limite.",
        ),
        (
            "O item 2.1 da POL-03 é do contrato CT-031.",
            "O item 2.1 da política POL-03 fixa o preço.",
        ),
        (
            "O item 2.1 da POL-03 foi do contrato CT-031.",
            "A cláusula 4.1 do CT-031 fixa o preço.",
        ),
        (
            "Pela POL-03, a seção 2.1 do contrato CT-031 fixa o preço.",
            "Pela POL-03, a seção 2.1 fixa o preço.",
        ),
        ("Ver as seções 2.1 e 3.2 do pedido.", "Valem as seções 2.1 e 3.2."),
        (
            "A cláusula 4.1, na página 2 do pedido, fixa o preço.",
            "A cláusula 4.1, na página 2 do contrato CT-031, fixa o preço.",
        ),
        (
            "A cláusula 4.1 do contrato CT-031 do pedido fixa o preço.",
            "A cláusula 4.1 do aditivo fixa o preço.",
        ),
    ],
)
def test_a_number_has_one_kind_of_owner(false_text: str, true_text: str) -> None:
    assert judge(false_text) == CITATION
    assert judge(true_text) == []


@pytest.mark.parametrize(
    ("false_text", "true_text"),
    [
        ("Ver a POL/03, seção 3.2.", "Ver a POL-07, seção 3.2."),
        ("Ver a POL.03, seção 2.1.", "Ver a POL 03, seção 2.1."),
        ("Ver a POL_03, seção 2.1.", "Ver a POL3, seção 2.1."),
        ("Ver a POL – 03, seção 2.1.", "Ver a POL-03, seção 2.1."),
        ("Ver a POL - 07, seção 3.2.", "Ver o item 3.2 da POL-07."),
        ("Ver a POL:03, seção 2.1.", "Vale a POL-03: uma pessoa precisa decidir."),
    ],
)
def test_a_policy_code_has_no_other_sign(false_text: str, true_text: str) -> None:
    assert judge(false_text) == CITATION
    assert judge(true_text) == []
