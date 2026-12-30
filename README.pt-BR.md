# Document Approval AI

[English](README.md)

Uma IA local lê documentos de compras, o código confere cada um com o ERP, os contratos e as políticas da empresa, uma pessoa decide, e só o código grava o pagamento.

<!-- VÍDEO: colocar aqui o vídeo de demonstração, ou o link dele -->

Este é um projeto de portfólio. Todos os dados são inventados: nenhuma empresa ou pessoa é real. Ele rodou em um PC com Windows e uma placa de vídeo de 8 GB, com o modelo `qwen3.5:4b` no Ollama. As telas estão em português e em inglês.

## O que ele faz

- Lê notas fiscais e contratos em PDF e planilhas de entrega em xlsx.
- Faz as conferências por código e mostra os números e a seção da política por trás de cada uma.
- Grava o lançamento a pagar em um ERP de teste só depois que uma pessoa aprova a nota, e uma única vez.

Na história dos dados de teste, a nota 000812 é barrada: o preço está acima do contrato, e a página esconde uma ordem para aprová-la. A nota 000819, do mesmo pedido de compra, é aprovada por uma pessoa e lançada uma única vez no ERP de teste.

## Funciona?

Medição nas 30 notas inventadas do conjunto de teste ([como foi feita](docs/EVALUATION.md)):

| Medida | Resultado |
|---|---|
| Campos críticos lidos corretamente | 179 de 180 (99,4%) |
| Todos os campos lidos corretamente | 919 de 937 (98,0%) |
| Valores errados sem nenhum sinal de dúvida | nenhum medido |
| Notas com falha plantada que passaram em todas as conferências | 0 de 20 |
| Notas boas retidas para uma pessoa sem necessidade | 1 de 10 |

<!-- ÚLTIMA MEDIÇÃO: colocar aqui os números da última medição -->

O que esses números não provam:

- O leitor foi corrigido depois de errar nessas mesmas 30 notas. Eles não dizem nada sobre uma nota que ninguém testou.
- Zero em 20 ainda pode esconder uma taxa de erro de cerca de 14%, com 95% de confiança.
- Contratos e planilhas de entrega não foram medidos.
- A medição roda a leitura e as conferências, não o produto inteiro, e usa preços de contrato de uma tabela de referência.
- Os documentos foram feitos por IA e conferidos por código e por uma segunda família de IA. Nenhuma pessoa os rotulou.

Também foi testado: chamadas proibidas, feitas direto ao backend e ao ERP em execução, não mudam nada, como aprovar o próprio documento, aprovar acima do seu limite ou gravar no ERP com a chave errada ([testes de segurança](docs/SECURITY.md)). Um worker derrubado logo depois de gravar um lançamento, e religado em seguida, deixa um só lançamento.

## O que a versão 1.0 não faz

- Não lê aditivos. Se um for enviado, vai para revisão com as conferências marcadas como não feitas.
- O preço lido de um contrato tem a página, mas não a cláusula.
- O código escolhe as colunas de uma planilha de entrega. Nenhuma pessoa as confirma, e nenhuma conferência pede isso, então uma planilha lida pela coluna errada pode chegar ao aprovador. A página não mostra a planilha ao lado dos valores. Colunas erradas não podem ser corrigidas: a planilha é devolvida.
- Um segundo número de pedido em um lugar incomum da planilha pode passar despercebido.
- Uma planilha de entrega com muitos milhares de linhas é lida rápido, mas as conferências que vêm depois, as dela e as de todos os documentos seguintes, ficam lentas.
- A página só tem o botão de aprovar. Rejeitar, devolver, encaminhar um caso ao aprovador e ler o histórico são feitos pela API.
- A página mostra um motivo curto para a espera de um caso. Ela não mostra a explicação mais longa que o código escreve. Existe uma versão escrita pelo modelo, que está desligada.
- Não há página de métricas: a rota dela responde que não foi construída.
- Quando o modelo deixa de fora o conteúdo de uma página inteira de uma nota com várias páginas, nada na tela avisa, e um subtotal pode ficar no lugar do total.
- Em um contrato com formato diferente dos contratos de teste, o modelo pode trazer o número de um contrato antigo, ou o CNPJ da outra parte, e a tela pode mostrá-lo como certo. Uma frase que muda todos os preços de uma vez, como um desconto geral, não é percebida. Quem aprova compara com a página ao lado dos campos.
- O texto escondido é detectado quando é branco, muito pequeno ou está fora da página, não quando é escondido de outras formas. Não há OCR.
- Nenhuma tela faz busca nas políticas.
- Não foi testado com um conjunto de documentos feitos para atacá-lo, nem avaliado com documentos nunca vistos.

## Como é construído

O modelo lê o que o código não consegue. O código confere e explica. Uma pessoa decide. Só o código paga.

```mermaid
flowchart TD
    file([PDF ou planilha]) --> open[Código abre o arquivo<br/>e separa o texto escondido]
    open -->|nota ou contrato: texto visível<br/>planilha: células só para o nome do fornecedor| model[Modelo local lê]
    open -->|planilha: todos os outros valores| proof
    model -->|valores| proof[Código procura cada valor<br/>no documento]
    proof --> check[Código confere e diz o motivo]
    erp[(ERP de teste, via MCP)] -->|chave de leitura| check
    rules[(Políticas e<br/>contratos aprovados)] --> check
    check --> person{Uma pessoa decide}
    person -->|aprova um contrato| rules
    person -->|aprova uma nota| pay[Código grava o lançamento]
    pay -->|chave de escrita, uma vez| erp
```

Um valor que o código não encontra no documento é marcado como incerto, e a conferência que precisa dele não passa. Todo caso espera por uma pessoa, mesmo o que passa em todas as conferências. O modelo nunca confere, decide nem paga. O fluxo de um caso, desenhado pelo LangGraph a partir do grafo real, está em [docs/FLOW.md](docs/FLOW.md).

Roda com FastAPI, React, PostgreSQL e LangGraph, com um ERP simulado acessado por MCP. O ponto de partida foi o [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), oficial do FastAPI, sob a licença MIT ([LICENSE](LICENSE)). As ferramentas, versões e licenças estão em [docs/TOOLS.md](docs/TOOLS.md).

## Decisões

Os registros estão em inglês.

- [Ler o texto de um PDF com PDFium](docs/decisions/0001-pdf-reader.md)
- [Buscar nas políticas só por significado](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Colocar o ERP atrás de um servidor MCP com duas chaves](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pausar o fluxo de um caso à espera de uma pessoa](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Testar com respostas gravadas do modelo](docs/decisions/0005-recorded-answers-in-ci.md)
- [Uma pessoa confirma as colunas de uma planilha uma vez](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md) (ainda não construído)

As regras das conferências estão em [docs/RULES.md](docs/RULES.md).

## Como rodar

É preciso ter Docker com Compose. Na raiz do repositório:

```bash
cp .env.example .env
docker compose up --build
```

Abra <http://localhost:8000> (a porta é `API_PORT` no `.env`). O primeiro administrador é `FIRST_SUPERUSER`, com a senha `FIRST_SUPERUSER_PASSWORD`. Os valores de `.env.example` são valores públicos de desenvolvimento. Em **Administração**, crie um remetente, um revisor e um aprovador com um nível de alçada.

**O modelo.** Por padrão (`MODEL_MODE=recorded`) nenhum modelo é chamado: o sistema repete respostas gravadas de uma execução real para as notas e os contratos de [data](data). Outros arquivos vão para revisão, assim como as planilhas de entrega, que não têm gravação. Para usar o modelo de verdade, rode o [Ollama](https://ollama.com), baixe os modelos, defina `MODEL_MODE=live` no `.env` e suba tudo de novo. No Linux, defina também `OLLAMA_URL` com um endereço que os contêineres alcancem.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

**Um caso que passa em todas as conferências.** Em uma instalação nova:

1. Como remetente, envie `data/contracts/pdf/ct-01.pdf` com o tipo **Contrato**.
2. Como aprovador, aprove. O preço dele passa a ser a regra.
3. Como remetente, envie `data/invoices/pdf/inv-12.pdf` (nota 000819) como **Nota fiscal**, antes de qualquer outra nota.
4. Como aprovador, aprove. A nota vira um lançamento a pagar no ERP de teste.

**As verificações** rodam em Docker. No Windows, só são necessários o Docker e o Git Bash.

```bash
bash scripts/check.sh all
# ou uma delas: lint backend flow web e2e attacks client data evals secrets
```
