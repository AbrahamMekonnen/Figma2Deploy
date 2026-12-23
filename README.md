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
| **Architecture Planner** | Splits the design into routes and React components, and finds the navigation, the forms and the content that should come from an API. |
| **Code Generator** | Writes a Next.js, TypeScript and Tailwind CSS project, file by file. |
| **Validator** | Compares the code with the plan, then runs the type check, ESLint, tests and a production build. Errors go back to the LLM to be repaired, up to seven times. Takes screenshots and compares them with the Figma frames. |
| **Deployer** | Pushes the code to a private GitHub repository and publishes the site on Vercel. |

### What a generated site has

- Responsive, accessible pages in TypeScript and Tailwind CSS
- **Working forms.** Each has an API route that checks the input and passes it on to a webhook of yours. Until you set one, visitors are told that the form is not connected. Sign-in forms are only drawn.
- **Content from your API** where the design shows changing data, with the design's own content until you connect it
- **Its own tests**: every page shows the texts of the design and meets basic accessibility rules, and every form sends what was typed
- Pages for errors and unknown addresses

### Design decisions

- **Facts are read, not guessed.** A parser takes colors, sizes and text straight from the design. The LLM is only asked for judgment.
- **Nothing is invented.** Every component in the plan must point to real Figma nodes, and every page gets exactly one route. What the LLM makes up is dropped before any code is written.
- **Only code that builds is published.** A site that still fails after its repairs is reported, not deployed.
- **Agents fail alone.** Each one is its own process and consumer group. If it crashes, Kafka delivers the message again and it continues from the last file it wrote. Errors go to a `dead_letter` topic and show up in the web app.
- **Events on Kafka, files on a shared volume.** Messages stay small, however large the design is.
- **Generated code is not trusted.** Imports are limited to a short list, and builds and tests run without access to any API key. On Kubernetes, the Validator cannot reach the database or anything else it does not need.
- **One design, one trace.** The trace id travels in the Kafka message headers, so Datadog shows the whole journey through all five agents.

## Run it

You need a [Figma token](https://www.figma.com/developers/api#access-tokens) and a key for [Gemini](https://aistudio.google.com/apikey) or [Groq](https://console.groq.com/keys). Both have a free tier. Add a [Vercel token](https://vercel.com/account/tokens) to publish sites; without one you can download the code.

```bash
git clone https://github.com/AbrahamMekonnen/Figma2Deploy.git
cd Figma2Deploy
cp .env.example .env    # then add your keys
```

**With Docker: everything, each agent in its own container**

```bash
docker compose up --build    # http://localhost:8080
```

**Without Docker: all agents in one process, no Kafka or PostgreSQL.** Needs Python 3.11+ and Node 20.9+, on macOS, Linux or WSL.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
(cd toolchain && npm ci --ignore-scripts)
python -m api.local
```

For the visual comparison, also run `pip install -r requirements-visual.txt && playwright install chromium`.

Then the web app, in a second terminal:

```bash
cd frontend
npm install
npm run dev             # http://localhost:5173
```

**On Kubernetes**

The cluster needs storage that several pods can write to (ReadWriteMany). Minikube has it by default.

```bash
eval $(minikube docker-env)    # or push the images to your registry
docker build -t figma2deploy --target app .
docker build -t figma2deploy-validator --target validator .
docker build -t figma2deploy-web frontend

cp k8s/base/secrets.env.example k8s/base/secrets.env    # then add your keys
kubectl apply -k k8s/base
kubectl -n figma2deploy port-forward service/web 8080:80
```

To handle more designs at once, give an agent more copies, up to three: `kubectl -n figma2deploy scale deployment/validator --replicas=3`. Kafka shares the work between them.

**With Datadog**

Traces, metrics, a dashboard and four alerts. Off unless `DD_AGENT_HOST` is set.

- Docker: set `DD_AGENT_HOST=datadog` and `DD_API_KEY` in `.env`, then `docker compose --profile datadog up`
- Kubernetes: copy `k8s/datadog/datadog.env.example` to `datadog.env`, add your key, then `kubectl apply -k k8s/datadog`
- Dashboard and alerts: `DD_API_KEY=... DD_APP_KEY=... python observability/apply.py`

### Preparing a design

- Put each page in its own top-level frame. Hidden frames are skipped, and the first eight are used.
- Auto layout gives the best results, because it says how things should move on smaller screens.
- Name your layers. The agents read the names.

## API

| | |
|---|---|
| `POST /pipelines` | Start. Send `figma_url` or `figma_json`, and optionally `project_name` and `description`. |
| `GET /pipelines/{id}` | Current stage, results so far, and when each stage began |
| `WS /pipelines/{id}/live` | The same, sent on every change |
| `GET /pipelines/{id}/files` | The generated code |
| `GET /pipelines/{id}/download` | The whole project as a zip |

## Tests

```bash
pip install -r requirements-dev.txt
pytest                                  # everything
pytest -m "not build and not kafka"     # the fast ones
```

The tests use prepared LLM answers, so they need no keys. Where they can, they use the real thing: a full toolchain run that must repair five broken files, a temporary PostgreSQL server, Kafka clients against a mock broker, and Chrome for screenshots. Tests whose tool is not installed are skipped.

## Project layout

```
agents/      the five agents, one folder each
shared/      message contracts, Kafka bus, LLM client, storage
api/         FastAPI app and pipeline status
frontend/    React web app
toolchain/   the package versions that generated sites use
k8s/         Kubernetes manifests, with and without Datadog
observability/   Datadog dashboard and alerts
tests/
```

## Limits

- A desktop and a mobile frame of the same page become two pages. They should be merged into one responsive page.
- The visual comparison is a rough score. It is shown, but does not block a site.
- The API has no sign-in or rate limits yet, so run it locally or behind something that has.
