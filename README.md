# MaintiDoc SAN

A maintenance assistant that answers technicians' questions from an equipment manual, shows the pages it used, reads photos of alarm panels, and prepares maintenance tickets that a person must approve.

It runs on your own machine with local models. Cloud services are optional. The interface is in French, and the equipment, alarms and tickets are fictional teaching material.

![Agent architecture](docs/diagrams/architecture-agentique-rag.png)

## What it does

- **Sourced answers.** Hybrid search (BM25, BGE-M3 and CLIP) over text, tables and figures, with page citations. It asks for details or declines when the evidence is too weak.
- **Three agents.** A LangGraph orchestrator coordinates a documentary agent, a verifier and a maintenance agent, within a fixed time and call budget.
- **Photos.** Local OCR and a vision model read alarm panels.
- **Tickets.** A local MCP server stores them. Nothing is created without human approval.
- **Accounts.** Individual logins with roles, equipment groups and server-side permission checks.
- **Voice, video and Telegram (optional).** Local voice messages, Gemini Live calls with an avatar, and a Telegram bot.

## Requirements

| Tool | Used for |
|---|---|
| [uv](https://docs.astral.sh/uv/) | Python 3.12 and all packages |
| [Docker](https://docs.docker.com/get-docker/) with Compose | Qdrant vector database, optional app container |
| [Ollama](https://ollama.com/download) | Local language and vision models |
| [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) | Local OCR when the app runs outside Docker |

Developed on an Apple Silicon Mac with 16 GB of RAM. Allow about 15 GB of free disk space for packages, models and the container image. On macOS:

```bash
brew install uv tesseract ollama
```

## Quick start

Run every command from the project root, with Docker and Ollama running.

**1. Get the code and install the packages**

```bash
git clone <repository-url> MaintiDoc_SAN
cd MaintiDoc_SAN
cp .env.example .env
uv sync --locked --all-extras
```

The project works with an unedited `.env`. Keep `--all-extras`: without it, uv removes the audio and fine-tuning packages.

**2. Download the models**

```bash
ollama pull qwen3:4b
ollama pull qwen3-vl:2b
mkdir -p data/container-model-cache
HF_HUB_CACHE="$PWD/data/container-model-cache" uv run --locked --all-extras maintidoc provision --phase2 --vision
uv run --locked --all-extras maintidoc provision-audio
```

This is the longest step. The app and the container share the search models in `data/container-model-cache`. The app never downloads a model by itself. The `provision` command also records your installed Ollama models in `config/generation-models.json`, so Git may show that file as modified.

**3. Start Qdrant and index the manual**

```bash
docker compose up -d --wait qdrant
uv run --locked --all-extras maintidoc ingest
```

**4. Create the administrator account**

```bash
uv run --locked --all-extras python -m maintidoc.identity bootstrap --email admin@example.com
```

Use your own address. The command asks for a name and a password.

**5. Start the application**

```bash
uv run --locked --all-extras streamlit run app.py
```

Open <http://127.0.0.1:8501> and sign in. Try « Que signifie le code AL-02 ? ». Role and account management is under **Administration**.

## Run the application in Docker

Complete steps 1 and 2 above first. Ollama stays on the host, and the container reaches it through `host.docker.internal`, which Docker Desktop provides.

```bash
docker compose --profile web build streamlit
docker compose --profile web up -d --wait streamlit
docker compose --profile web exec streamlit /app/.venv/bin/python -m maintidoc.cli ingest
docker compose --profile web exec streamlit /app/.venv/bin/python -m maintidoc.identity bootstrap --email admin@example.com
```

Open <http://127.0.0.1:18501>. The container has its own accounts, tickets and catalog in the `streamlit_data` volume, separate from the local `data/` folder. The [Dockerfile](Dockerfile) builds the image and [compose.yaml](compose.yaml) defines the services.

To use local voice messages in the container, download the audio models into its volume:

```bash
docker compose --profile web exec -e HF_HUB_OFFLINE=0 -e HF_HOME=/tmp/hf streamlit /app/.venv/bin/python -m maintidoc.cli provision-audio
```

| Action | Command |
|---|---|
| Follow the logs | `docker compose --profile web logs -f streamlit` |
| Stop, keep the data | `docker compose --profile web --profile telegram stop` |
| Remove the containers, keep the data | `docker compose --profile web --profile telegram down` |

Adding `-v` to `down` permanently deletes the accounts, tickets and vectors.

The project was deployed with the Kiri runtime. Its commands, backups and restoration are in the [deployment guide](docs/phase-07-deployment.md).

## Optional services

Add the values to `.env`, then restart the application. [.env.example](.env.example) describes every setting.

| Feature | Settings | Notes |
|---|---|---|
| Cloud answers | `GROQ_API_KEY`, `GEMINI_API_KEY` | Falls back to Ollama |
| Cloud OCR | `OCR_SPACE_API_KEY` | Only when the local reading is incomplete |
| Audio and video calls | `GEMINI_API_KEY`, `MAINTIDOC_LIVE_AUDIO_DEMO=1`, `MAINTIDOC_LIVE_CAMERA_DEMO=1`, `MAINTIDOC_GEMINI_LIVE_FREE_TIER=1` | Needs the personal demo settings below |
| Telegram bot | `TELEGRAM_BOT_TOKEN`, `MAINTIDOC_TELEGRAM_ENABLED=1` | [Telegram guide](docs/telegram-bot.md) |
| Email invitations | `EMAILJS_*` | [Security guide](docs/phase-05-security.md) |
| LangSmith traces | `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true` | Traces contain no questions, answers or photos |

**Personal demo settings.** Calls and invitations stay disabled until you create two private files from their examples:

```bash
cp config/invitation-settings.example.json config/invitation-settings.json
cp config/privacy-notice.example.md config/privacy-notice.md
```

Complete the notice. In the JSON file, enter your name, the administrator's email and account ID, then set `enabled` to `true`. This command prints the account ID:

```bash
uv run --locked --all-extras python -c "import sqlite3; print(sqlite3.connect('data/identity.sqlite3').execute(\"SELECT id, email FROM users WHERE role='admin'\").fetchall())"
```

In Docker, add the matching Compose files, set `base_url` to `http://127.0.0.1:18501`, and use the account ID from the container's own database:

```bash
docker compose -f compose.yaml -f config/phase7-invitations.compose.yaml -f config/phase7-gemini-live.compose.yaml --profile web up -d --wait streamlit
```

**Telegram bot.** Run one bot per token:

```bash
uv run --locked --all-extras python -m maintidoc.telegram_bot
```

**LangSmith Studio.** This shows the orchestrator and its three agents as a graph. It is a local demo that sends questions, answers and ticket drafts to LangSmith:

```bash
uv run --locked --all-extras python scripts/langsmith_studio.py
```

Then open <https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024>.

## Tests

```bash
uv run --locked --all-extras python -m pytest -q
```

The full suite takes several minutes. Complete step 2 first, because one test needs the OCR language files. Tests that need a real Qdrant server are skipped by default. To include them:

```bash
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run --locked --all-extras python -m pytest -q
```

To check that Qdrant, Ollama, the models and the catalog are ready:

```bash
uv run --locked --all-extras python scripts/check_phase7_ready.py
```

## Project structure

```text
app.py              Streamlit entry point
src/maintidoc/      Application code
  access_ui.py        login, roles and navigation
  ui.py               documentary assistant screen
  workflow.py         LangGraph orchestration, with agents.py
  retrieval.py        hybrid search, then answering.py and verification.py
  maintenance_server.py   MCP ticket service
  gemini_live.py      audio and video calls
  telegram_bot.py     Telegram adapter
config/             Corpus list, pinned model versions, Compose overrides, templates
prompts/            Model instructions and workflow policy
tests/              Automated tests
scripts/            Checks, benchmarks, report builders, LangSmith Studio
benchmarks/         Evaluation questions and test images
notebooks/          One French walkthrough per phase, plus LoRA and QLoRA fine-tuning
docs/               Guides, manual, diagrams and result reports
phases/             Specification of each project phase
Dockerfile          Application image
compose.yaml        Qdrant, application and Telegram services
data/               Created at run time and never committed
```

To use another manual, put the PDF inside the project, add it to [config/corpus.json](config/corpus.json), then run `maintidoc ingest` again.

## Documentation

- [Documentation index](docs/README.md) and [project overview](docs/project-overview.md)
- [Demonstration guide](docs/demo-guide.md)
- Phase guides: [storage](docs/phase-01-storage.md), [retrieval](docs/phase-02-retrieval.md), [workflow](docs/phase-03-workflow.md), [tickets and MCP](docs/phase-04-mcp.md), [security](docs/phase-05-security.md), [evaluation](docs/phase-06-evaluation.md), [deployment](docs/phase-07-deployment.md)
- [Fine-tuning notebooks](notebooks/06bis-fine-tuning/README.md)

## Troubleshooting

| Problem | What to do |
|---|---|
| `Search model … is not available locally` | Repeat the `maintidoc provision` command from step 2 |
| Qdrant connection refused | Run `docker compose up -d --wait qdrant` |
| Port already in use | Change `MAINTIDOC_STREAMLIT_PORT` or `MAINTIDOC_QDRANT_HTTP_PORT` in `.env`. For another Qdrant port, also export `MAINTIDOC_QDRANT_URL` |
| `No module named maintidoc` on macOS | iCloud can hide package files in a synced Desktop. Move the project out of the synced folder, then run `uv sync --locked --all-extras` again |
| Answers are slow or time out | Choose **Local Qwen - 180 secondes** in the processing budget menu |

## Limits

MaintiDoc is a teaching prototype and a documentary aid. It does not control equipment or confirm a diagnosis, and it does not replace authorized technicians or safety procedures. Keep it on localhost and use fictional data.

## Credits

The test photos `espresso.jpg` and `switch.jpg` (Shixart1985, CC BY 2.0) and `netapp.jpg` (Victorgrigas, CC BY-SA 3.0) come from Wikimedia Commons. Links and details are in [benchmarks/vision-cases.json](benchmarks/vision-cases.json).
