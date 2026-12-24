import { useEffect, useState } from "react";
import "./App.css";

// Empty when the web app and the API share an address, as they do in Docker and Kubernetes.
const API = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001";

const AGENTS = [
  { stage: "interpreting", name: "Design Interpreter", work: "Reads the pages, text, colors and images" },
  { stage: "planning", name: "Architecture Planner", work: "Splits the design into routes and components" },
  { stage: "generating", name: "Code Generator", work: "Writes the Next.js code" },
  { stage: "validating", name: "Validator", work: "Type-checks and builds the site, and repairs errors" },
  { stage: "deploying", name: "Deployer", work: "Publishes the site" },
];
const STAGES = [...AGENTS.map((a) => a.stage), "completed"];

async function request(path, options) {
  const res = await fetch(`${API}${path}`, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return body;
}

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function result(stage, d) {
  if (stage === "interpreting" && d.pages != null) return `${plural(d.pages, "page")}, ${plural(d.assets, "image")}`;
  if (stage === "planning" && d.routes) return `${plural(d.routes.length, "route")}, ${plural(d.components.length, "component")}`;
  if (stage === "generating" && d.files) return plural(d.files.length, "file");
  if (stage === "validating" && d.text_coverage != null) {
    const parts = [plural(d.fix_attempts, "repair"), `${percent(d.text_coverage)} of the design's text found`];
    if (d.test_coverage != null) parts.push(`${percent(d.test_coverage)} of the code tested`);
    if (d.visual_match != null) parts.push(`looks ${percent(d.visual_match)} like the design`);
    return parts.join(", ");
  }
  return null;
}

function percent(share) {
  return `${Math.round(share * 100)}%`;
}

// How long a stage took, from the time that the next one began.
function duration(history, stage) {
  const i = history.findIndex((h) => h.stage === stage);
  if (i < 0 || !history[i + 1]) return "";
  const seconds = Math.round((new Date(history[i + 1].started_at) - new Date(history[i].started_at)) / 1000);
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}

const CHECKS = { conformance: "Matches the plan", types: "Types", lint: "Lint", tests: "Tests", build: "Production build" };

function Checks({ checks }) {
  return (
    <ul className="checks">
      {Object.entries(checks).map(([name, passed]) => (
        <li key={name} className={passed ? "done" : "failed"}>{CHECKS[name] ?? name}: {passed ? "passed" : "failed"}</li>
      ))}
    </ul>
  );
}

function Progress({ pipeline }) {
  const failed = pipeline.stage === "failed";
  const now = STAGES.indexOf(pipeline.stage);
  // A failed pipeline stopped at the first agent that has no result.
  const failedAt = failed ? AGENTS.findIndex((a) => !result(a.stage, pipeline.details)) : -1;
  const rejected = failed && pipeline.details.text_coverage != null;
  const stopped = rejected ? 3 : failedAt;

  return (
    <ol className="agents" aria-live="polite">
      {AGENTS.map((agent, i) => {
        const state = failed
          ? i < stopped ? "done" : i === stopped ? "failed" : "waiting"
          : i < now ? "done" : i === now ? "active" : "waiting";
        return (
          <li key={agent.stage} className={state}>
            <span className="dot" aria-hidden="true" />
            <div>
              <strong>{agent.name}</strong>
              <span className="state">{state} {duration(pipeline.history ?? [], agent.stage)}</span>
              <p>{(state === "done" && result(agent.stage, pipeline.details)) || agent.work}</p>
              {agent.stage === "validating" && pipeline.details.checks && <Checks checks={pipeline.details.checks} />}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function Files({ files }) {
  const paths = Object.keys(files);
  const [open, setOpen] = useState(paths.includes("app/page.tsx") ? "app/page.tsx" : paths[0]);
  if (!paths.length) return null;
  return (
    <section className="card">
      <label htmlFor="file">Generated code</label>
      <select id="file" value={open} onChange={(e) => setOpen(e.target.value)}>
        {paths.map((p) => <option key={p}>{p}</option>)}
      </select>
      <pre>{files[open]}</pre>
    </section>
  );
}

function StartForm({ onStart }) {
  const [source, setSource] = useState("url");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [json, setJson] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    const body = { project_name: name.trim() || "Untitled", description: description.trim() || null };
    if (source === "url") {
      body.figma_url = url.trim();
    } else {
      try {
        body.figma_json = JSON.parse(json);
      } catch {
        setError("That is not valid JSON. Copy the whole export from Figma and try again.");
        return;
      }
    }
    setBusy(true);
    try {
      onStart(await request("/pipelines", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      }));
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <div className="tabs" role="group" aria-label="Design source">
        <button type="button" aria-pressed={source === "url"} onClick={() => setSource("url")}>Figma link</button>
        <button type="button" aria-pressed={source === "json"} onClick={() => setSource("json")}>Figma JSON</button>
      </div>
      {source === "url" ? (
        <>
          <label htmlFor="url">Link to the Figma file</label>
          <input id="url" type="url" required value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.figma.com/design/..." />
        </>
      ) : (
        <>
          <label htmlFor="json">Design JSON, from a Figma export plugin or the REST API</label>
          <textarea id="json" required rows={8} value={json} onChange={(e) => setJson(e.target.value)} placeholder='{"document": {...}}' />
        </>
      )}
      <label htmlFor="name">Project name</label>
      <input id="name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="Same as in Figma" />
      <label htmlFor="notes">Notes for the agents (optional)</label>
      <input id="notes" maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Landing page for a coffee shop" />
      {error && <p className="error" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? "Starting..." : "Build my site"}</button>
    </form>
  );
}

export default function App() {
  const [theme, setTheme] = useState("dark");
  const [pipeline, setPipeline] = useState(null);
  const [files, setFiles] = useState(null);
  const [offline, setOffline] = useState(false);

  const id = pipeline?.id;
  const finished = ["completed", "failed"].includes(pipeline?.stage);

  useEffect(() => {
    if (!id || finished) return;
    let stopped = false;
    let timer;
    let socket;

    const update = (state) => {
      if (stopped) return;
      setPipeline(state);
      setOffline(false);
    };
    // Some networks block WebSockets, so ask again now and then while there is none.
    const ask = async () => {
      try {
        update(await request(`/pipelines/${id}`));
      } catch {
        if (!stopped) setOffline(true);
      }
      if (!stopped) timer = setTimeout(connect, 2000);
    };
    const connect = () => {
      const url = new URL(`${API}/pipelines/${id}/live`, window.location.href);
      url.protocol = url.protocol.replace("http", "ws");
      socket = new WebSocket(url);
      socket.onmessage = (event) => update(JSON.parse(event.data));
      socket.onclose = () => !stopped && ask();
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket.close();
    };
  }, [id, finished]);

  useEffect(() => {
    if (!id || !finished) return;
    request(`/pipelines/${id}/files`).then(setFiles).catch(() => setFiles({}));
  }, [id, finished]);

  const reset = () => {
    setPipeline(null);
    setFiles(null);
    setOffline(false);
  };
  const details = pipeline?.details ?? {};

  return (
    <div className="app" data-theme={theme}>
      <main>
        <header>
          <h1>Figma2Deploy</h1>
          <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "Light" : "Dark"} mode</button>
        </header>

        {!pipeline && <StartForm onStart={setPipeline} />}

        {pipeline && (
          <section className="card">
            <h2>{pipeline.name}</h2>
            <Progress pipeline={pipeline} />
            {offline && <p className="error" role="status">Lost contact with the server. Still trying.</p>}
          </section>
        )}

        {pipeline?.stage === "completed" && (
          <section className="card result">
            <h2>{details.url ? "Your site is live" : "Your site is ready"}</h2>
            {details.url
              ? <a className="live" href={details.url} target="_blank" rel="noreferrer">{details.url}</a>
              : <p>The code passed every check. No Vercel token is set on the server, so it was not published.</p>}
            {details.github_url && <p><a href={details.github_url} target="_blank" rel="noreferrer">View on GitHub</a></p>}
          </section>
        )}

        {pipeline?.stage === "failed" && (
          <section className="card error" role="alert">
            <p>{details.error}</p>
            {details.errors?.length > 0 && <pre>{details.errors.join("\n\n")}</pre>}
          </section>
        )}

        {finished && (
          <div className="actions">
            {files && Object.keys(files).length > 0 && <a className="button" href={`${API}/pipelines/${id}/download`}>Download code</a>}
            <button onClick={reset}>Start over</button>
          </div>
        )}
        {files && <Files files={files} />}
      </main>
    </div>
  );
}
