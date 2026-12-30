# Tools

"Not stated" means that the licence has not been recorded here. Check it before relying on it.

## In use

| Tool | Version | Licence | What for |
|---|---|---|---|
| [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template) | main branch, after tag 0.12.0 | MIT | starting point of the project |
| Python | 3.14 | not stated | backend language |
| FastAPI | 0.169.0 | MIT | API, and serving the web application |
| SQLModel | 0.0.53 | MIT | database models and queries |
| Pydantic | 2.14.4 | not stated | data validation |
| pydantic-settings | 2.16.4 | not stated | settings from the environment |
| Alembic | 1.20.1 | MIT | database migrations |
| psycopg | 3.3.11 | not stated | PostgreSQL driver |
| PyJWT | 2.15.1 | MIT | login tokens |
| pwdlib | 0.4.2 | MIT | password hashing |
| PostgreSQL | 18, image `pgvector/pgvector:1.0.0-pg18` | not stated | database; its vector extension is used for search by meaning |
| PostgreSQL-Audit | 0.18.0 | BSD-2 | change record kept by database triggers |
| React | 19.3.1 | not stated | web application |
| TypeScript | 6.0.3 | not stated | web application language |
| Vite | 8.3.8 | not stated | web build |
| Tailwind CSS | 4.3.5 | not stated | styles |
| shadcn/ui | components copied into the repository | not stated | interface components |
| `cn` | 0.5.2 | not stated | join the class names of the text area component; other components use the project's own `cn` in `frontend/src/lib/utils.ts` |
| Lucide | 1.81.0 | not stated | icons |
| TanStack Query | 5.108.4 | not stated | data fetching |
| TanStack Router | 1.170.46 | not stated | pages and routes |
| TanStack Table | 9.3.1 | not stated | tables |
| React Hook Form | 7.92.0 | not stated | forms |
| Zod | 4.6.7 | not stated | form validation |
| openapi-ts | 0.97.3 | MIT | generated API client |
| uv | 0.14.0 | MIT or Apache-2.0 | Python packages |
| bun | 1.5.0 | MIT | web packages |
| Docker Compose | not pinned | not stated | services and checks |
| GitHub Actions | `actions/checkout` 7.0.1 | not stated | continuous integration |
| ruff | 0.17.6 | not stated | Python lint and format |
| mypy | 2.4.1 | not stated | Python type check |
| ty | 0.0.112 | not stated | Python type check |
| Biome | 2.6.9 | not stated | web lint and format |
| pytest | 9.2.0 | MIT | backend tests |
| coverage | 7.17.5 | not stated | test coverage |
| Playwright | 1.65.1 | Apache-2.0 | browser tests |
| Gitleaks | 8.30.1 | MIT | secret scan |
| pgvector for Python | 0.5.1 | MIT | search by meaning |
| `langchain-ollama` | 1.2.0 | MIT | connection to local models |
| Ollama | 0.40.26 | MIT | run models locally |
| `embeddinggemma` | not stated | Gemma Terms of Use | policy search; used, not shipped with the repository; read the terms again before hosting it for others |
| EmbedPDF (`@embedpdf/viewer-react`) | 3.10.0 | Apache-2.0 | show documents and mark a value on the page; chosen over react-pdf because toolbar, zoom and scroll come with it, the mark stays within 2 px and it loads nothing from another origin |
| MCP SDK | 2.4.1 | MIT | ERP server, its bearer keys, and calls made by code |
| MCP Inspector | 2.21.0 | MIT, moving to Apache-2.0 | check the ERP server from the command line (`--cli`) |
| LangGraph | 1.3.6 | MIT | flow of a case; it also draws the diagram of [FLOW.md](FLOW.md) |
| langgraph-checkpoint-postgres | 3.3.0 | MIT | saved state of the flow |
| Procrastinate | 3.12.0 | MIT | job queue inside PostgreSQL |
| `langchain-core` | 1.9.7 | not stated | messages of the model calls, and the cache that holds the recorded answers |
| `qwen3.5:4b` | 4b | Apache-2.0 | local language model; used, not shipped with the repository |
| pypdfium2 | 5.16.1 | BSD and Apache | PDF reader |
| openpyxl | 3.1.5 | MIT | spreadsheets |
| RapidFuzz | 4.0.1 | MIT | match the column titles of a sheet without AI |
| Inspect AI | 0.3.298 | MIT | evaluation |
| Hypothesis | 6.179.0 | MPL-2.0 | property tests of the checks |
| pytest-split | 0.11.0 | not stated | backend tests in two parts |
| BrazilFiscalReport | 1.6.0 | LGPL-3.0 | test documents |
| WeasyPrint | 70.0 | BSD | test documents |
| Faker | 40.83.0 | MIT | fictitious test data |
| axe (`@axe-core/playwright`) | 4.14.1 | MPL-2.0 | accessibility tests |
| i18next | 27.2.17 | MIT | translated interface |
| react-i18next | 18.0.5 | MIT | translated interface |
| i18next-cli | 1.100.0 | MIT | find missing texts |
| react-dropzone | 20.2.3 | MIT | file upload |
| shadcn CLI | 4.24.1 | MIT | add and compare interface components; not a dependency |
| Mermaid | not stated | not stated | diagrams in the documentation, drawn by GitHub |
| MADR | not stated | not stated | format of the [decision records](decisions) |

## Planned

The code uses none of these yet. `langchain[mcp]` and the Langfuse SDK are already listed as dependencies. The versions are those noted when each tool was chosen.

| Tool | Version | Licence | What for |
|---|---|---|---|
| `langchain[mcp]` | 1.7.1 | MIT | model calls and tools (its MCP part is beta); today the code calls the ERP with the MCP SDK |
| Schemathesis | 4.36.5 | MIT | bad requests made from the API description |
| MSW | 3.0.13 | MIT | recorded answers on the public page |
| Langfuse (free cloud plan, SDK) | 5.3.0 | MIT | optional copy of traces |
| `@langfuse/cli` | 1.6.0 | MIT | read Langfuse data from the command line |
| Recharts | 3.11.3 | MIT | charts |

## Later

Only if the need appears.

| Tool | Version | Licence | What for |
|---|---|---|---|
| react-pdf | 11.1.0 | not stated | show documents, if EmbedPDF is not enough |
| Phoenix and its CLI | not stated | not stated | tracing, if a hosted Langfuse account is not wanted |
| Gemini (free plan) | not stated | not stated | another model, after the evaluation on held-out documents |
| `bge-m3` | not stated | not stated | policy search, if `embeddinggemma` is not good enough |
| HyperFrames | 0.10.79 | not stated | video captions, if ffmpeg captions are not good enough |
| PostgreSQL | 19 | not stated | upgrade, after its first correction release |
| Playwright video, with ffmpeg captions | ffmpeg 9.1 | not stated | release video |

## Rejected

| Tool | Why |
|---|---|
| Docling | tested as a PDF reader (2.159.2, MIT); pypdfium2 is used instead ([decision](decisions/0001-pdf-reader.md)) |
| pytest-recording | the recorded answers are a file version of LangChain's cache instead ([decision](decisions/0005-recorded-answers-in-ci.md)) |
| Playwright test agents | the step that repairs tests changes them until they pass |
| LangGraph Studio and CLI | need LangSmith and another server |
| mermaid-cli | GitHub already draws the diagrams |
| Remotion | has a licence of its own |
| TanStack CLI, Redocly CLI, Copier | the template already does their part |
| `langchain-postgres` | its search can keep the first question ([issue 337](https://github.com/langchain-ai/langchain-postgres/issues/337), open when read) |
| `langchain-mcp-adapters` | archived |
| Mantine, react-admin, shadcn-admin-kit, shadcn-admin | every screen from the template would be written again |
| TanStack Form | a second way to do forms |
| FastAPI Users | in maintenance mode |
| Keycloak | too heavy |
| pycasbin | too much for four roles |
| PyMuPDF | AGPL licence |
| Unstructured | not studied |
| pdfplumber | would be a third PDF reader |
| LiteLLM, Instructor | repeat what LangChain does |
| Celery | usually needs one more service |
| RAGFlow, LlamaIndex, Haystack | too heavy, or a second framework |
| ERPNext | the project uses a simulated ERP |
| zen-engine | would hide the rules |
| DeepEval, Ragas | built around AI judges |
| SQLAlchemy-Continuum | the change record would depend on the application |
| supa_audit | archived |
| Unstract, Dify, n8n, elDoc | complete platforms: they would do the work this project sets out to do |
| `granite4.1:8b` | too slow |
| `qwen3.5:9b` | not chosen |
| `qwen3:8b` | old |
| Groq | not needed |
| Self-hosted Langfuse | needs too much memory and disk for one development machine |
| Traefik, Adminer, Sentry, `emails` | came with the template and were removed |
| typos | the spelling check came with the template and was removed; not used for now |
| zizmor | not used for now; may be reconsidered after 1.0 |
