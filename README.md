# Figma2Deploy

Paste a Figma link, get a live website.

Figma2Deploy is a multi-agent system. Five agents, connected by Kafka, turn a design into a Next.js site: they read it, plan it, write it, check it and publish it.

![A pipeline after all five agents have finished](docs/pipeline.png)

## How it works

```mermaid
flowchart LR
    UI[Web app] --> API
    API -- figma_ingest --> A1[1. Design<br/>Interpreter]
    A1 -- design_spec --> A2[2. Architecture<br/>Planner]
    A2 -- architecture_plan --> A3[3. Code<br/>Generator]
    A3 -- code_generated --> A4[4. Validator]
    A4 -- validation_result --> A5[5. Deployer]
    A5 -- deploy_events --> API
    A4 -. repairs .-> A4
```

| Agent | What it does |
|---|---|
| **Design Interpreter** | Reads pages, layout, colors, fonts and text from the Figma API and exports images. An LLM adds what each page and section is for. |
| **Architecture Planner** | Splits the design into routes and React components. |
| **Code Generator** | Writes a Next.js, TypeScript and Tailwind CSS project, file by file. |
| **Validator** | Compares the code with the plan, then runs `tsc` and `next build`. Errors go back to the LLM to be repaired, up to three times. |
| **Deployer** | Publishes the site to Vercel, and optionally the code to a private GitHub repository. |

### Design decisions

- **Facts are read, not guessed.** A parser takes colors, sizes and text straight from the design. The LLM is only asked for judgment.
- **Nothing is invented.** Every component in the plan must point to real Figma nodes, and every page gets exactly one route. What the LLM makes up is dropped before any code is written.
- **Only code that builds is published.** A site that still fails after its repairs is reported, not deployed.
- **Agents fail alone.** Each one is its own process and consumer group. If it crashes, Kafka delivers the message again and it continues from the last file it wrote. Errors go to a `dead_letter` topic and show up in the web app.
- **Events on Kafka, files on a shared volume.** Messages stay small, however large the design is.
- **Generated code is not trusted.** Imports are limited to a short list, and builds run without access to any API key.

## Run it

You need a [Figma token](https://www.figma.com/developers/api#access-tokens) and a key for [Gemini](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys). Both have a free tier. Add a [Vercel token](https://vercel.com/account/tokens) to publish sites; without one you can download the code.

```bash
git clone https://github.com/AbrahamMekonnen/Figma2Deploy.git
cd Figma2Deploy
cp .env.example .env    # then add your keys
```

**With Docker: Kafka and every agent in its own container**

```bash
docker compose up --build
```

**Without Docker: all agents in one process, no Kafka.** Needs Python 3.11+ and Node 20.9+, on macOS, Linux or WSL.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
(cd toolchain && npm ci --ignore-scripts)
python -m api.local
```

**The web app**, in a second terminal:

```bash
cd frontend
npm install
npm run dev             # http://localhost:5173
```

### Preparing a design

- Put each page in its own top-level frame. Hidden frames are skipped, and the first eight are used.
- Auto layout gives the best results, because it says how things should move on smaller screens.
- Name your layers. The agents read the names.

## API

| | |
|---|---|
| `POST /pipelines` | Start. Send `figma_url` or `figma_json`, and optionally `project_name` and `description`. |
| `GET /pipelines/{id}` | Current stage and results so far |
| `GET /pipelines/{id}/files` | The generated code |
| `GET /pipelines/{id}/download` | The whole project as a zip |

## Tests

```bash
pip install -r requirements-dev.txt
pytest                                  # everything
pytest -m "not build and not kafka"     # the fast ones
```

The tests use prepared LLM answers, so they need no keys. One of them breaks two files on purpose and expects the Validator to repair them, with a real type check and production build. Another runs the pipeline with real Kafka clients against a mock broker.

## Project layout

```
agents/      the five agents, one folder each
shared/      message contracts, Kafka bus, LLM client, storage
api/         FastAPI app and pipeline status
frontend/    React web app
toolchain/   the package versions that generated sites use
tests/
```

## Limits and next steps

- A desktop and a mobile frame of the same page become two pages. They should be merged into one responsive page.
- The result is checked for correct code and matching text, not yet for how it looks. Next is comparing screenshots with the Figma frames.
- The API has no sign-in or rate limits yet, so run it locally or behind something that does.
- Planned: Kubernetes manifests, tracing across agents, and ESLint in the Validator.
