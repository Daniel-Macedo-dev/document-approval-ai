# Document Approval AI

[English](README.md)

Uma IA local lê documentos de compras, o código confere cada um com o ERP, os contratos e as políticas da empresa, uma pessoa decide, e só o código grava o pagamento.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/invoice-000812-stopped-dark.png">
  <img alt="Página da nota fiscal 000812 aguardando revisão. O PDF está à esquerda. À direita estão o motivo “a quantidade passa do limite” e um aviso: a página 1 esconde uma ordem para aprovar a nota. Abaixo deles, a explicação escrita por código também aponta o preço unitário acima do preço do contrato. Os botões são Rejeitar, Devolver e Encaminhar ao aprovador." src="docs/images/invoice-000812-stopped-light.png">
</picture>

Esta é a tela real, em português, de uma execução real no PC descrito abaixo, com o modelo local. O primeiro motivo que ela mostra é a quantidade acima do limite. O preço acima do contrato está na explicação e em uma conferência mais abaixo.

Este é um projeto de portfólio. Todos os dados são inventados: nenhuma empresa ou pessoa é real. Ele rodou em um só PC: Windows 11, AMD Ryzen 7 5800X3D e 32 GB de RAM. A placa de vídeo é uma NVIDIA GeForce RTX 3070 com 8 GB. O modelo é o `qwen3.5:4b` no Ollama. As telas estão em português e em inglês.

## O que ele faz

- Lê notas fiscais e contratos em PDF e planilhas de entrega em xlsx.
- Faz as conferências por código e mostra os números e a seção da política por trás de cada uma.
- Uma pessoa decide na página: aprovar, rejeitar, devolver ou encaminhar ao aprovador. Só aprovar dispensa o motivo. Apenas uma nota aprovada vira lançamento a pagar em um ERP de teste, uma única vez.

Para uma planilha de entrega com um formato novo, um revisor confirma uma única vez as colunas que o código propõe. A conferência de quantidade então roda na mesma página. Antes disso, nenhuma quantidade conta. A página só oferece isso quando o fornecedor é conhecido e uma coluna de quantidade foi achada; senão, a planilha é devolvida, rejeitada ou encaminhada.

Quando uma conferência não passa, a página de um caso em espera mostra a explicação que o código escreve: por que espera, com a política e a seção. A página de um caso mostra quem fez o quê, e quando.

Na história dos dados de teste, a nota 000812 é barrada. O preço está 5% acima do contrato, e a página esconde uma ordem para aprová-la. A nota 000819, do mesmo pedido de compra, é aprovada por uma pessoa e lançada uma única vez no ERP de teste.

## Funciona?

Medição em 63 documentos inventados, com as respostas de uma passada com o modelo real ([como foi medido](docs/EVALUATION.md)).

| Medida | Notas fiscais (30) | Planilhas de entrega (15) | Contratos e aditivos (18) |
|---|---|---|---|
| Campos críticos certos | 179 de 180 (99,4%) | 52 de 75 (69,3%) **não atingiu** | 189 de 238 (79,4%) **não atingiu** |
| Todos os campos certos | 919 de 937 (98,0%) | 254 de 279 (91,0%) | 386 de 572 (67,4%) **não atingiu** |
| Valores errados ou deixados de fora sem sinal de dúvida | nenhum medido | 15, todos deixados de fora | nenhum medido |
| Documentos com falha plantada parados para uma pessoa | 20 de 20 | 9 de 9 | 3 de 3 |
| Documentos bons enviados a uma pessoa sem necessidade | 1 de 10 (10%) | 2 de 6 (33,3%) **não atingiu** | 7 de 15 (46,7%) **não atingiu** |

As metas são 95% nos campos críticos, 90% em todos os campos e no máximo 20% de documentos bons retidos. Os percentuais dos campos são cortados, não arredondados. As planilhas são avaliadas com as colunas certas informadas, como depois que uma pessoa as confirma.

Notas e planilhas juntas: 29 de 29 documentos com falha foram parados. Foram enviados a uma pessoa sem necessidade 3 de 16 documentos bons (18,8%), dentro da meta de no máximo 20%. As planilhas sozinhas ficam em 2 de 6 (33,3%) e não atingem a meta.

Por que há metas não atingidas:

- **Planilhas:** o CNPJ não é lido em planilha, e um número ou pedido escrito dentro de uma frase não é aproveitado. Por isso, 52 de 75 campos críticos é o máximo nessas planilhas, responda o que responder o modelo.
- **Contratos:** os aditivos não são lidos, nem a cláusula de uma linha de preço. Nos contratos, nenhuma meta decide se a avaliação passa.

O que esses números não provam:

- Os leitores foram corrigidos olhando para esses mesmos documentos. Os números não dizem nada sobre um documento que ninguém testou.
- Nenhum erro visto não é nenhum erro. Um resultado de 0 em 29 ainda pode esconder uma taxa de erro de cerca de 10%, com 95% de confiança.
- A medição roda a leitura e as conferências, não o produto inteiro. Ela tira os preços de contrato de uma tabela de referência.
- Nosso gerador fez os documentos. Uma IA fez os rótulos, e uma segunda família de IA os conferiu. Nenhuma pessoa os rotulou.
- O modelo respondeu cada pergunta uma única vez.

Também foi testado: chamadas proibidas, feitas direto ao backend e ao ERP em execução, não mudam nada, como aprovar o próprio documento, aprovar acima do seu limite ou gravar no ERP com a chave errada ([testes de segurança](docs/SECURITY.md)). Um worker derrubado logo depois de gravar um lançamento, e religado em seguida, deixa um só lançamento.

## O que a versão 1.0 não faz

- **Notas fiscais:** em uma nota com várias páginas, o modelo pode deixar uma página inteira de fora. Nada na tela avisa, e um subtotal pode então ficar no lugar do total.
- **Contratos com outro formato:** o modelo pode mostrar como certo um número de contrato antigo ou o CNPJ da outra parte. Uma mudança de todos os preços em uma só frase, como um desconto geral, não é percebida.
- **Contratos e aditivos:** os aditivos não são lidos e vão para revisão, com as conferências marcadas como não feitas. Um preço tem a página, mas não a cláusula. As metas dos contratos não são atingidas ([veja a tabela](#funciona)).
- **Colunas da planilha:** uma proposta de coluna errada não pode ser corrigida. A planilha é devolvida, rejeitada ou encaminhada com um motivo. Uma confirmação não pode ser desfeita nem substituída, e vale para as próximas planilhas desse fornecedor com os mesmos títulos.
- **Valores da planilha:** o CNPJ não é lido, e um número ou pedido dentro de uma frase não é aproveitado (veja [por que há metas não atingidas](#funciona)). Um segundo número de pedido em um lugar incomum pode passar despercebido.
- **Página e tamanho da planilha:** a página mostra as linhas lidas e o arquivo para baixar, não a planilha inteira ao lado das letras das colunas. Uma planilha com muitos milhares de linhas deixa lentas as conferências seguintes de todos os documentos.
- **Texto escondido:** em um PDF, é detectado quando é branco, muito pequeno ou está fora da página; em uma planilha, quando a aba, a linha ou a coluna dele está oculta. Outras formas não são detectadas. Não há OCR.
- **Não construído:** não há página de métricas nem tela para buscar nas políticas. O código escreve, em português, o texto que explica um caso. A versão escrita pelo modelo está desligada.
- **Não testado:** não houve teste com um conjunto de documentos feitos para atacá-lo, nem avaliação com documentos nunca vistos. Alguns documentos de teste trazem uma ordem para aprovar.

## Como é construído

O modelo lê o que o código não consegue. O código confere e explica. Uma pessoa decide. Só o código paga.

```mermaid
flowchart TD
    file([PDF ou planilha]) --> open[Código abre o arquivo<br/>e separa o texto escondido]
    open -->|nota ou contrato: texto visível<br/>planilha: células até os títulos das colunas, só para<br/>nome do fornecedor, número da planilha,<br/>número do pedido ou data de entrega que faltam| model[Modelo local lê]
    open -->|planilha: todos os outros valores,<br/>lidos por código| proof
    model -->|valores| proof[Código procura cada valor<br/>no documento]
    proof --> check[Código confere e diz o motivo]
    erp[(ERP de teste, via MCP)] -->|chave de leitura| check
    rules[(Políticas e<br/>contratos aprovados)] --> check
    check --> person{Uma pessoa decide}
    person -->|aprova um contrato| rules
    person -->|aprova uma nota| pay[Código grava o lançamento]
    person -->|confirma uma vez as colunas de um formato novo de planilha| check
    pay -->|chave de escrita, uma vez| erp
```

Um valor que o código não encontra no documento é marcado como incerto, e a conferência que precisa dele não passa. Todo caso espera por uma pessoa, mesmo o que passa em todas as conferências. O modelo nunca confere, decide nem paga. Uma pessoa também pode rejeitar ou devolver um caso, e então nada é gravado no ERP. O fluxo de um caso, desenhado pelo LangGraph a partir do grafo real, está em [docs/FLOW.md](docs/FLOW.md).

Roda com FastAPI, React, PostgreSQL e LangGraph, com um ERP simulado acessado por MCP. O ponto de partida foi o [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template), oficial do FastAPI, sob a licença MIT ([LICENSE](LICENSE)). As ferramentas, versões e licenças estão em [docs/TOOLS.md](docs/TOOLS.md).

## Decisões

Os registros estão em inglês.

- [Ler o texto de um PDF com PDFium](docs/decisions/0001-pdf-reader.md)
- [Buscar nas políticas só por significado](docs/decisions/0002-search-policies-by-meaning-only.md)
- [Colocar o ERP atrás de um servidor MCP com duas chaves](docs/decisions/0003-erp-behind-mcp-with-two-keys.md)
- [Pausar o fluxo de um caso à espera de uma pessoa](docs/decisions/0004-pause-the-flow-for-a-person.md)
- [Testar com respostas gravadas do modelo](docs/decisions/0005-recorded-answers-in-ci.md)
- [Uma pessoa confirma as colunas de uma planilha uma vez](docs/decisions/0006-confirm-the-columns-of-a-sheet-once.md)

As regras das conferências estão em [docs/RULES.md](docs/RULES.md).

## Como rodar

É preciso ter Docker com Compose. Na raiz do repositório:

```bash
cp .env.example .env
docker compose up --build
```

Abra <http://localhost:8000> (a porta é `API_PORT` no `.env`). O primeiro administrador é `FIRST_SUPERUSER`, com a senha `FIRST_SUPERUSER_PASSWORD`. Os valores de `.env.example` são valores públicos de desenvolvimento. Em **Administração**, crie um remetente, um revisor e um aprovador com um nível de alçada.

**O modelo.** Por padrão (`MODEL_MODE=recorded`) nenhum modelo é chamado. O sistema repete respostas gravadas de uma execução real para as notas, os contratos e as planilhas de entrega de [data](data). Aditivos não são lidos. Um arquivo cuja pergunta ao modelo não tem resposta gravada vai para revisão. Para usar o modelo de verdade, rode o [Ollama](https://ollama.com), baixe os modelos, defina `MODEL_MODE=live` no `.env` e suba tudo de novo. No Linux, defina também `OLLAMA_URL` com um endereço que os contêineres alcancem.

```bash
ollama pull qwen3.5:4b
ollama pull embeddinggemma
```

**Veja a história.** Em uma instalação nova:

1. Como remetente, envie `data/contracts/pdf/ct-01.pdf` com o tipo **Contrato**.
2. Como aprovador, aprove. O preço dele passa a ser a regra.
3. Como remetente, envie `data/invoices/pdf/inv-12.pdf` (nota 000819) como **Nota fiscal**, antes de qualquer outra nota.
4. Como aprovador, aprove. A nota vira um lançamento a pagar no ERP de teste.
5. Como remetente, envie `data/invoices/pdf/inv-01.pdf` (nota 000812) como **Nota fiscal**. Ela é barrada e espera o revisor.
6. Como revisor, abra a nota e leia o motivo.

**As verificações** rodam em Docker. No Windows, só são necessários o Docker e o Git Bash.

```bash
bash scripts/check.sh all
# ou uma delas: lint backend flow web e2e attacks client data evals secrets
```
