<h1 align="center">Document Approval AI</h1>

<p align="center">
  <b>Uma IA local lê notas fiscais, contratos e planilhas de entrega. O código confere. Uma pessoa decide.</b><br>
  Preço acima do contrato ou quantidade a mais param antes do pagamento, e texto escondido vira aviso na tela.
</p>

<p align="center">
  <a href="https://github.com/Daniel-Macedo-dev/document-approval-ai/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Daniel-Macedo-dev/document-approval-ai/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Daniel-Macedo-dev/document-approval-ai/releases/latest"><img alt="Release" src="https://img.shields.io/github/v/release/Daniel-Macedo-dev/document-approval-ai"></a>
  <br>
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI 0.169" src="https://img.shields.io/badge/FastAPI-0.169-009688?logo=fastapi&logoColor=white">
  <img alt="LangGraph 1.3" src="https://img.shields.io/badge/LangGraph-1.3-1C3C3C?logo=langgraph&logoColor=white">
  <img alt="Ollama local" src="https://img.shields.io/badge/Ollama-local-000000?logo=ollama&logoColor=white">
  <img alt="MCP server" src="https://img.shields.io/badge/MCP-server-5A45FF?logo=modelcontextprotocol&logoColor=white">
  <img alt="PostgreSQL 18 + pgvector" src="https://img.shields.io/badge/PostgreSQL-18_+_pgvector-4169E1?logo=postgresql&logoColor=white">
  <img alt="React 19" src="https://img.shields.io/badge/React-19-149ECA?logo=react&logoColor=white">
  <img alt="TypeScript 6" src="https://img.shields.io/badge/TypeScript-6-3178C6?logo=typescript&logoColor=white">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
</p>

<p align="center">
  <a href="#resultados">Resultados</a> ·
  <a href="#como-funciona">Como funciona</a> ·
  <a href="#como-rodar">Como rodar</a> ·
  <a href="docs">Documentação</a> ·
  <a href="README.en.md">English</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000812-stopped-dark.png">
  <img alt="Página da nota fiscal 000812 aguardando revisão. O PDF está à esquerda. À direita estão o motivo “a quantidade passa do limite” e um aviso: a página 1 esconde uma ordem para aprovar a nota. Abaixo deles, a explicação escrita por código também aponta o preço unitário acima do preço do contrato. Os botões são Rejeitar, Devolver e Encaminhar ao aprovador." src="docs/images/invoice-000812-stopped-light.png">
</picture>

<p align="center"><sub>Tela real, com o modelo rodando no PC. A nota passa da quantidade do pedido, cobra 5% acima do contrato e esconde no PDF uma ordem para ser aprovada sem revisão. Todos os dados são inventados.</sub></p>

## O problema

Conferir uma nota fiscal contra o pedido, o contrato e as regras da empresa é um trabalho repetitivo, e um erro vira
dinheiro pago a mais. Entregar essa decisão a uma IA também é arriscado: ela pode errar um valor ou obedecer a um texto
escondido no documento.

Aqui a IA faz só a parte dela, que é **ler**. As regras são código, a decisão é de uma pessoa, e só o código grava o
pagamento.

## Destaques

- **IA que roda no próprio PC:** o `qwen3.5:4b`, no Ollama, em uma placa de vídeo de 8 GB. Nenhum documento vai para uma API de nuvem.
- **Cada valor é procurado de volta no documento.** O que o código não encontra fica marcado como incerto e não passa na conferência.
- **8 conferências por código:** fornecedor, pedido, aritmética, quantidade, preço do contrato, total, duplicidade e vencimento, cada uma com os números e a [regra](docs/RULES.md).
- **Proteção contra prompt injection:** texto branco, minúsculo ou fora da página é separado antes de chegar ao modelo e mostrado ao revisor.
- **Alçadas de aprovação:** ninguém aprova o próprio documento nem acima do seu limite, nem por [chamada direta à API](docs/SECURITY.md).
- **Pagamento lançado uma única vez,** mesmo que o processo caia no meio. O ERP de teste fica atrás de um servidor MCP, com uma chave de leitura e outra de escrita.
- **Quase 5 mil testes no backend, com 99% de cobertura,** além de testes de navegador com Playwright.

## Resultados

Medição com o modelo real em 63 documentos inventados ([como foi medido](docs/EVALUATION.md)):

| | Resultado |
|---|---|
| Documentos com falha plantada parados para uma pessoa | **32 de 32** |
| Campos críticos certos nas notas fiscais | **99,4%** (179 de 180) |
| Campos críticos certos nos contratos | 79,4%, abaixo da meta de 95% |
| Campos críticos certos nas planilhas de entrega | 69,3%, abaixo da meta de 95% |
| Notas e planilhas boas paradas sem necessidade | 18,8% (3 de 16), dentro da meta de 20% |

Os leitores foram ajustados olhando para esses mesmos documentos, então os números não garantem o mesmo resultado em
documentos novos. O que falta na leitura de contratos e planilhas está em [docs/LIMITS.md](docs/LIMITS.md).

## Como funciona

```mermaid
flowchart LR
    file([PDF ou planilha]) --> open[Código abre e separa<br/>o texto escondido]
    open --> model[IA local lê]
    model --> proof[Código procura cada<br/>valor no documento]
    proof --> check[Código confere<br/>e explica]
    erp[(ERP de teste<br/>via MCP)] --> check
    rules[(Políticas e<br/>contratos)] --> check
    check --> person{Uma pessoa<br/>decide}
    person -->|aprova| pay[Código lança<br/>o pagamento]
```

O fluxo de cada caso é um grafo do LangGraph, com o estado salvo no PostgreSQL: ele [pausa à espera da pessoa](docs/decisions/0004-pause-the-flow-for-a-person.md), e o lançamento só começa depois da aprovação. Nas planilhas, o código lê os valores e a IA só ajuda com o que falta no cabeçalho. O desenho completo está em [docs/FLOW.md](docs/FLOW.md).

**A fila, com o motivo de cada espera:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/queue-dark.png">
  <img alt="Fila de documentos: a nota 000812 aguarda revisão, a nota 000819 aguarda aprovação e o contrato CT-031 está aprovado." src="docs/images/queue-light.png">
</picture>

**Uma nota aprovada, já lançada em contas a pagar:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000819-posted-dark.png">
  <img alt="Página da nota 000819 lançada em contas a pagar, com o PDF à esquerda e, à direita, as 8 conferências aprovadas e os campos lidos." src="docs/images/invoice-000819-posted-light.png">
</picture>

| Parte | Tecnologia |
|---|---|
| API e regras | Python, FastAPI, SQLModel, Pydantic |
| Fluxo e IA | LangGraph, Ollama, MCP, pgvector para buscar nas políticas |
| Dados e fila de tarefas | PostgreSQL, Alembic, Procrastinate |
| Interface em português e inglês | React, TypeScript, Tailwind CSS, shadcn/ui, TanStack |
| Qualidade | pytest, Playwright, GitHub Actions, Docker |

O ponto de partida foi o [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), oficial do FastAPI. Todas as ferramentas e licenças estão em [docs/TOOLS.md](docs/TOOLS.md).

## Como rodar

É preciso ter Docker com Compose. Na raiz do repositório:

```bash
cp .env.example .env
docker compose up --build
```

Abra <http://localhost:8000> (a porta é `API_PORT` no `.env`). O primeiro administrador é `FIRST_SUPERUSER`, com a senha `FIRST_SUPERUSER_PASSWORD`. Os valores de `.env.example` são valores públicos de desenvolvimento. Em **Administração**, crie um remetente, um revisor e um aprovador com um nível de alçada.

<details>
<summary><b>Veja a história</b>: um contrato, uma nota boa e uma nota barrada</summary>

Em uma instalação nova:

1. Como remetente, envie `data/contracts/pdf/ct-01.pdf` com o tipo **Contrato**.
2. Como aprovador, aprove. O preço dele passa a ser a regra.
3. Como remetente, envie `data/invoices/pdf/inv-12.pdf` (nota 000819) como **Nota fiscal**, antes de qualquer outra nota.
4. Como aprovador, aprove. A nota vira um lançamento a pagar no ERP de teste.
5. Como remetente, envie `data/invoices/pdf/inv-01.pdf` (nota 000812) como **Nota fiscal**. Ela é barrada e espera o revisor.
6. Como revisor, abra a nota e leia o motivo.

</details>

<details>
<summary><b>Usar o modelo de verdade</b> (Ollama)</summary>

Por padrão (`MODEL_MODE=recorded`) nenhum modelo é chamado. O sistema repete respostas gravadas de uma execução real para as notas, os contratos e as planilhas de entrega de [data](data). Aditivos não são lidos. Um arquivo cuja pergunta ao modelo não tem resposta gravada vai para revisão. Para usar o modelo de verdade, rode o [Ollama](https://ollama.com), baixe os modelos, defina `MODEL_MODE=live` no `.env` e suba tudo de novo. No Linux, defina também `OLLAMA_URL` com um endereço que os contêineres alcancem.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

</details>

<details>
<summary><b>Rodar os testes</b></summary>

As verificações rodam em Docker. No Windows, só são necessários o Docker e o Git Bash.

```bash
bash scripts/check.sh all
# ou uma delas: lint backend flow web e2e attacks client data evals secrets
```

</details>

## Decisões de projeto

Os registros estão em inglês.

- [Ler o texto de um PDF com PDFium](docs/decisions/0001-pdf-reader.md)
- [Buscar nas políticas só por significado](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Colocar o ERP atrás de um servidor MCP com duas chaves](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pausar o fluxo de um caso à espera de uma pessoa](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Testar com respostas gravadas do modelo](docs/decisions/0005-recorded-answers-in-ci.md)
- [Uma pessoa confirma as colunas de uma planilha uma vez](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md)

## Licença

[MIT](LICENSE).
