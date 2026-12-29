"""The closed wording of an explanation: normalised words and whole phrases."""

import re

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
# The outcome, and words that could approve elsewhere, only as a whole phrase
PHRASES = re.compile(
    r"\b(?:(?:precisam? d[ea]|exigem?|aguardam?|esperam?) (?:uma |a )?revisao(?: por uma pessoa)?|"
    r"uma? (?:pessoa|aprovador) (?:precisa|deve|vai) decidir|(?:esperam?|aguardam?) (?:a decisao de )?uma pessoa|"
    r"pass(?:a|am|ou|aram) d[oa]s? (?=contratado|maximo|total|preco|pedido|contrato)|"
    r"(?<!\w )conforme (?=[ao] )|vencimento correto e(?= [0-9])|em primeiro lugar|"
    r"(?:no|[0-9]+) dia|(?:antes|depois) do permitido|(?:regra|o que) vale|"
    r"fornecedor do documento esta inativo|total da nota e (?:nulo|negativo)|valor negativo|valores negativos|"
    r"pedido citado no documento (?:esta (?:encerrado|cancelado)|e inexistente no erp)|"
    r"(?<!\w )valem? (?=[ao]s? ))\b"
)
# With WORDS, what may follow a number: words of PHRASES, and "dizem" before a quote
PHRASE_WORDS = frozenset(
    "aguarda aguardam aprovador conforme correto decidir decisao deve dia dizem "
    "espera esperam exige exigem passa passam passaram passou permitido pessoa "
    "precisa precisam revisao vai vale valem".split()
)
