import { useState, useRef } from "react";

const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:8001";

const themes = {
  dark: {
    bg: "#0f0f0f", card: "#1a1a1a", border: "#2a2a2a",
    text: "#f0f0f0", muted: "#888", accent: "#6366f1",
    accentHover: "#4f46e5", success: "#22c55e", error: "#ef4444",
  },
  light: {
    bg: "#f5f5f5", card: "#ffffff", border: "#e0e0e0",
    text: "#111111", muted: "#666", accent: "#6366f1",
    accentHover: "#4f46e5", success: "#16a34a", error: "#dc2626",
  },
};

function buildPreviewHtml(reactCode) {
  const cleanCode = reactCode
    .replace(/^import\s+.*from\s+['"].*['"];?\n?/gm, '')
    .replace(/^export\s+default\s+App;?\n?/gm, '');

  return `<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <script src="https://unpkg.com/react@18/umd/react.production.min.js"></script>
    <script src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>
    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <style>* { margin:0; padding:0; box-sizing:border-box; }</style>
  </head>
  <body>
    <div id="root"></div>
    <script type="text/babel">
const { useState, useEffect, useRef } = React;
${cleanCode}
const root = ReactDOM.createRoot(document.getElementById('root'));
root.render(React.createElement(App));
    </script>
  </body>
</html>`;
}

export default function App() {
  const [theme, setTheme] = useState("dark");
  const t = themes[theme];

  const [jsonInput, setJsonInput] = useState("");
  const [fileName, setFileName] = useState("Untitled");
  const [step, setStep] = useState("idle");
  const [interpretation, setInterpretation] = useState("");
  const [generatedCode, setGeneratedCode] = useState("");
  const [previewHtml, setPreviewHtml] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [deployUrl, setDeployUrl] = useState("");

  const interpretRef = useRef(null);
  const codeRef = useRef(null);

  const reset = () => {
    setStep("idle");
    setInterpretation("");
    setGeneratedCode("");
    setPreviewHtml("");
    setError("");
    setJsonInput("");
    setCopied(false);
    setDeployUrl("");
  };

  const handleInterpret = async () => {
    if (!jsonInput.trim()) {
      setError("Please paste your Figma JSON first.");
      return;
    }
    let parsed;
    try {
      parsed = JSON.parse(jsonInput);
    } catch {
      setError("Invalid JSON — make sure you copied it correctly from Figma.");
      return;
    }

    setStep("interpreting");
    setError("");
    setInterpretation("");

    try {
      const res = await fetch(`${API}/interpret`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ figma_data: parsed, file_name: fileName }),
      });

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        setInterpretation(prev => {
          const updated = prev + decoder.decode(value);
          setTimeout(() => interpretRef.current?.scrollTo(0, interpretRef.current.scrollHeight), 0);
          return updated;
        });
      }
      setStep("interpreted");
    } catch (e) {
      setError("Interpretation failed: " + e.message);
      setStep("idle");
    }
  };

  const handleGenerate = async () => {
    let parsed;
    try {
      parsed = JSON.parse(jsonInput);
    } catch {
      setError("Invalid JSON.");
      return;
    }

    setStep("generating");
    setError("");
    setGeneratedCode("");

    try {
      const res = await fetch(`${API}/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ figma_data: parsed, file_name: fileName }),
      });

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let fullCode = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = decoder.decode(value);
        fullCode += chunk;
        setGeneratedCode(prev => {
          const updated = prev + chunk;
          setTimeout(() => codeRef.current?.scrollTo(0, codeRef.current.scrollHeight), 0);
          return updated;
        });
      }

      setPreviewHtml(buildPreviewHtml(fullCode));
      setStep("preview");
    } catch (e) {
      setError("Code generation failed: " + e.message);
      setStep("interpreted");
    }
  };

  const handleDeploy = async () => {
    setStep("deploying");
    setError("");

    try {
      const res = await fetch(`${API}/deploy`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: generatedCode, file_name: fileName }),
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Deploy failed");

      setDeployUrl(data.url);
      setStep("done");
    } catch (e) {
      setError("Deploy failed: " + e.message);
      setStep("preview");
    }
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(generatedCode);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const s = {
    app: { minHeight: "100vh", background: t.bg, color: t.text, fontFamily: "'Inter', sans-serif", padding: "32px 16px" },
    container: { maxWidth: 900, margin: "0 auto" },
    header: { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 40 },
    logo: { fontSize: 22, fontWeight: 700, color: t.accent },
    themeBtn: { background: "none", border: `1px solid ${t.border}`, color: t.muted, padding: "6px 14px", borderRadius: 8, cursor: "pointer", fontSize: 13 },
    card: { background: t.card, border: `1px solid ${t.border}`, borderRadius: 16, padding: 28, marginBottom: 20 },
    label: { fontSize: 13, color: t.muted, marginBottom: 8, display: "block" },
    input: { width: "100%", background: t.bg, border: `1px solid ${t.border}`, borderRadius: 10, padding: "10px 14px", color: t.text, fontSize: 14, outline: "none", boxSizing: "border-box" },
    textarea: { width: "100%", background: t.bg, border: `1px solid ${t.border}`, borderRadius: 10, padding: "12px 14px", color: t.text, fontSize: 12, fontFamily: "monospace", outline: "none", boxSizing: "border-box", resize: "vertical", minHeight: 160 },
    btn: { background: t.accent, color: "#fff", border: "none", borderRadius: 10, padding: "12px 24px", fontSize: 15, fontWeight: 600, cursor: "pointer", width: "100%" },
    btnOutline: { background: "none", color: t.text, border: `1px solid ${t.border}`, borderRadius: 10, padding: "10px 20px", fontSize: 14, fontWeight: 500, cursor: "pointer" },
    btnSuccess: { background: t.success, color: "#fff", border: "none", borderRadius: 10, padding: "12px 24px", fontSize: 15, fontWeight: 600, cursor: "pointer", flex: 1 },
    streamBox: { background: t.bg, border: `1px solid ${t.border}`, borderRadius: 10, padding: 16, fontSize: 13, lineHeight: 1.7, whiteSpace: "pre-wrap", maxHeight: 240, overflowY: "auto", fontFamily: "monospace" },
    error: { background: "#2a0a0a", border: `1px solid ${t.error}`, borderRadius: 10, padding: "12px 16px", color: t.error, fontSize: 13, marginBottom: 16 },
    stepRow: { display: "flex", gap: 8, marginBottom: 28 },
    stepDot: (active, done) => ({ flex: 1, height: 4, borderRadius: 2, background: done ? t.success : active ? t.accent : t.border, transition: "background 0.3s" }),
    iframe: { width: "100%", height: 500, border: "none", borderRadius: 10, background: "#fff" },
    previewHeader: { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 },
    deployBanner: { background: t.card, border: `1px solid ${t.border}`, borderRadius: 16, padding: 24, marginBottom: 20, display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 },
    deployBannerText: { fontSize: 15, fontWeight: 500, color: t.text },
    deployBannerSub: { fontSize: 13, color: t.muted, marginTop: 4 },
    successCard: { background: "#0a1f0a", border: `1px solid ${t.success}`, borderRadius: 16, padding: 28, textAlign: "center", marginBottom: 20 },
    deployLink: { color: t.success, fontSize: 18, fontWeight: 700, wordBreak: "break-all" },
  };

  const stepsDone = {
    interpret: ["interpreted", "generating", "preview", "deploying", "done"].includes(step),
    generate: ["preview", "deploying", "done"].includes(step),
    deploy: step === "done",
  };

  return (
    <div style={s.app}>
      <div style={s.container}>

        <div style={s.header}>
          <span style={s.logo}>⚡ Figma2Deploy</span>
          <button style={s.themeBtn} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            {theme === "dark" ? "☀️ Light" : "🌙 Dark"}
          </button>
        </div>

        <div style={s.stepRow}>
          <div style={s.stepDot(step === "interpreting", stepsDone.interpret)} />
          <div style={s.stepDot(step === "generating", stepsDone.generate)} />
          <div style={s.stepDot(["preview", "deploying"].includes(step), stepsDone.deploy)} />
        </div>

        {error && <div style={s.error}>⚠️ {error}</div>}

        {/* Input section - hide after preview */}
        {!["preview", "deploying", "done"].includes(step) && (
          <>
            <div style={s.card}>
              <label style={s.label}>Project name</label>
              <input
                style={s.input}
                value={fileName}
                onChange={e => setFileName(e.target.value)}
                placeholder="My Figma Project"
                disabled={["interpreting", "generating"].includes(step)}
              />
            </div>
            <div style={s.card}>
              <label style={s.label}>
                Paste Figma JSON — export via Figma Plugin → <strong>JSON Export</strong> → copy all
              </label>
              <textarea
                style={s.textarea}
                value={jsonInput}
                onChange={e => setJsonInput(e.target.value)}
                placeholder='{"document": {"id": "0:0", "name": "Document", ...}}'
                disabled={["interpreting", "generating"].includes(step)}
                rows={8}
              />
            </div>
          </>
        )}

        {step === "idle" && (
          <button style={s.btn} onClick={handleInterpret}>Analyze Design →</button>
        )}

        {["interpreting", "interpreted", "generating"].includes(step) && (
          <div style={s.card}>
            <label style={s.label}>
              {step === "interpreting" ? "⏳ Agent 1 — Reading your design..." : "✅ Agent 1 — Interpretation"}
            </label>
            <div style={s.streamBox} ref={interpretRef}>{interpretation}</div>
          </div>
        )}

        {step === "interpreted" && (
          <button style={s.btn} onClick={handleGenerate}>Generate React Code →</button>
        )}

        {step === "generating" && (
          <div style={s.card}>
            <label style={s.label}>⏳ Agent 2 — Writing React code...</label>
            <div style={s.streamBox} ref={codeRef}>{generatedCode}</div>
          </div>
        )}

        {/* Preview + deploy prompt */}
        {["preview", "deploying"].includes(step) && (
          <>
            <div style={s.card}>
              <div style={s.previewHeader}>
                <label style={{ ...s.label, marginBottom: 0 }}>🎨 Live Preview</label>
                <div style={{ display: "flex", gap: 10 }}>
                  <button style={s.btnOutline} onClick={handleCopy}>
                    {copied ? "✅ Copied!" : "📋 Copy Code"}
                  </button>
                  <button style={s.btnOutline} onClick={reset}>↩ Start Over</button>
                </div>
              </div>
              <iframe
                style={s.iframe}
                srcDoc={previewHtml}
                sandbox="allow-scripts"
                title="Preview"
              />
            </div>

            <div style={s.deployBanner}>
              <div>
                <div style={s.deployBannerText}>🚀 Ready to go live?</div>
                <div style={s.deployBannerSub}>Deploy your site instantly to Vercel for a shareable URL.</div>
              </div>
              <div style={{ display: "flex", gap: 10 }}>
                <button
                  style={{ ...s.btnOutline, opacity: step === "deploying" ? 0.5 : 1 }}
                  onClick={reset}
                  disabled={step === "deploying"}
                >
                  No thanks
                </button>
                <button
                  style={{ ...s.btnSuccess, opacity: step === "deploying" ? 0.6 : 1, cursor: step === "deploying" ? "not-allowed" : "pointer" }}
                  onClick={handleDeploy}
                  disabled={step === "deploying"}
                >
                  {step === "deploying" ? "Deploying..." : "Deploy to Vercel →"}
                </button>
              </div>
            </div>

            <div style={s.card}>
              <label style={s.label}>Generated React Code</label>
              <div style={s.streamBox} ref={codeRef}>{generatedCode}</div>
            </div>
          </>
        )}

        {/* Success */}
        {step === "done" && (
          <>
            <div style={s.card}>
              <div style={s.previewHeader}>
                <label style={{ ...s.label, marginBottom: 0 }}>🎨 Live Preview</label>
                <div style={{ display: "flex", gap: 10 }}>
                  <button style={s.btnOutline} onClick={handleCopy}>
                    {copied ? "✅ Copied!" : "📋 Copy Code"}
                  </button>
                </div>
              </div>
              <iframe
                style={s.iframe}
                srcDoc={previewHtml}
                sandbox="allow-scripts"
                title="Preview"
              />
            </div>

            <div style={s.successCard}>
              <div style={{ fontSize: 40, marginBottom: 12 }}>🎉</div>
              <div style={{ fontSize: 20, fontWeight: 700, marginBottom: 8, color: t.success }}>Your site is live!</div>
              <a href={deployUrl} target="_blank" rel="noreferrer" style={s.deployLink}>{deployUrl}</a>
              <div style={{ marginTop: 20 }}>
                <button style={{ ...s.btn, width: "auto", padding: "10px 28px" }} onClick={reset}>
                  Start Over
                </button>
              </div>
            </div>
          </>
        )}

      </div>
    </div>
  );
}