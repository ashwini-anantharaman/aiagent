import { useCallback, useEffect, useState } from "react";

const LAYERS = [
  { n: 1, title: "Deterministic", desc: "Diff parse + grep/AST", module: "detect_renames.py" },
  { n: "2a", title: "Contract surface", desc: "Path/role pre-filter", module: "contract_surface.py" },
  { n: "2b", title: "Semantic LLM", desc: "Confidence threshold", module: "detect_semantic.py" },
  { n: 3, title: "Patch + validate", desc: "Diff, temp apply, rollback", module: "patch.py" },
];

const ASCII = `╔══════════════════════════╗
║  DRIFT::DETECTOR  v0.1  ║
╚══════════════════════════╝`;

function confClass(c) {
  if (c >= 0.75) return "high";
  if (c >= 0.5) return "mid";
  return "low";
}

function verdictBadge(v) {
  if (!v) return "";
  const lower = v.toLowerCase();
  if (lower.includes("include")) return "verdict-include";
  if (lower.includes("scope")) return "verdict-scope";
  return "verdict-exclude";
}

function downloadText(content, filename, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function reportJsonExport(report) {
  const { summary, markdown, ...payload } = report;
  return JSON.stringify(payload, null, 2);
}

function ReportDownloads({ report }) {
  if (!report) return null;
  const md = report.markdown || "# Drift report\n\n_No markdown generated._\n";
  return (
    <div className="report-downloads">
      <div className="report-downloads-label">// Layer 4 — export report</div>
      <div className="report-downloads-actions">
        <button
          type="button"
          className="btn-ghost"
          onClick={() => downloadText(reportJsonExport(report), "drift_report.json", "application/json")}
        >
          ↓ drift_report.json
        </button>
        <button
          type="button"
          className="btn-ghost"
          onClick={() => downloadText(md, "drift_report.md", "text/markdown")}
        >
          ↓ drift_report.md
        </button>
      </div>
    </div>
  );
}

function Pipeline({ activeLayer = null }) {
  return (
    <div className="pipeline-wrap">
      <div className="pipeline-label">// detection pipeline</div>
      <div className="pipeline">
        {LAYERS.map((l) => (
          <div key={l.n} className={`layer${activeLayer === l.n ? " active" : ""}`}>
            <div className="layer-id">Layer {l.n}</div>
            <div className="title">{l.title}</div>
            <div className="desc">{l.desc}</div>
            <div className="module">{l.module}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function DiffView({ text }) {
  if (!text) return <div className="empty-state">// no patch generated</div>;
  return (
    <div className="diff-viewer">
      {text.split("\n").map((line, i) => {
        let cls = "ln";
        if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@")) cls += " hdr";
        else if (line.startsWith("+")) cls += " add";
        else if (line.startsWith("-")) cls += " del";
        return (
          <span key={i} className={cls}>
            {line || " "}
          </span>
        );
      })}
    </div>
  );
}

function Terminal({ lines }) {
  if (!lines?.length) return null;
  return (
    <div className="terminal">
      {lines.map((l, i) => (
        <div key={i} className={`line ${l.type || ""}`}>
          <span style={{ color: "var(--cyan-dim)", marginRight: 8 }}>{">"}</span>
          {l.text}
        </div>
      ))}
    </div>
  );
}

function Hud({ health }) {
  return (
    <header className="hud">
      <div className="hud-brand">
        <pre className="ascii">{ASCII}</pre>
        <h1>Cross-Repo Dependency Drift</h1>
        <p className="tagline">API contract drift between backend ↔ frontend repos</p>
      </div>
      <div className="hud-telemetry">
        <div className={`tele-chip ${health?.ok ? "online" : "offline"}`}>
          <span className="dot" />
          API {health?.ok ? "ONLINE" : "OFFLINE"}
        </div>
        <div className={`tele-chip ${health?.openai_configured ? "online" : ""}`}>
          <span className="dot" />
          LLM {health?.openai_configured ? "READY" : "CACHE ONLY"}
        </div>
        <div className="tele-chip">
          <span className="dot" style={{ background: "var(--cyan)" }} />
          THRESH 0.75
        </div>
      </div>
    </header>
  );
}

function ReportView({ report }) {
  if (!report) return null;
  const s = report.summary || {};

  return (
    <>
      <div className="metrics">
        <div className="metric">
          <div className="val">{s.field_changes ?? 0}</div>
          <div className="lbl">Field changes</div>
        </div>
        <div className="metric">
          <div className={`val ${s.frontend_breakages > 0 ? "alert" : ""}`}>{s.frontend_breakages ?? 0}</div>
          <div className="lbl">Frontend hits</div>
        </div>
        <div className="metric">
          <div className={`val ${s.semantic_flags > 0 ? "alert" : ""}`}>{s.semantic_flags ?? 0}</div>
          <div className="lbl">Semantic flags</div>
        </div>
        <div className="metric">
          <div className={`val ${s.validation_passed ? "ok" : s.validation_passed === false ? "alert" : ""}`}>
            {s.validation_passed == null ? "—" : s.validation_passed ? "PASS" : "FAIL"}
          </div>
          <div className="lbl">Validation</div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head">
          <span className="title">Layer 1 — Renames</span>
          <span className="meta">{report.rename_detections?.length ?? 0} detections</span>
        </div>
        <div className="panel-body">
          {report.rename_detections?.length ? (
            report.rename_detections.map((d, i) => (
              <div key={i} className="detection">
                <div className="detection-head">
                  <code style={{ color: "var(--cyan)" }}>
                    {d.change.old_name} → {d.change.new_name || "∅"}
                  </code>
                  <span style={{ color: "var(--muted)", marginLeft: "auto" }}>{d.change.file_path}</span>
                </div>
                {d.consumers?.length > 0 && (
                  <div className="detection-body">
                    {d.consumers.map((c, j) => (
                      <div key={j} className="consumer-row">
                        <span className="loc">
                          {c.file_path}:{c.line_number}
                        </span>
                        <span className="code">{c.line_text?.trim()}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))
          ) : (
            <div className="empty-state">// no renames detected</div>
          )}
        </div>
      </div>

      {report.metadata?.surface_summary?.length > 0 && (
        <div className="panel">
          <div className="panel-head">
            <span className="title">Layer 2a — Contract surface</span>
            <span className="meta">
              eligible={String(report.metadata.llm_eligible ?? "—")} · filtered=
              {report.metadata.prefilter_removed ?? 0}
            </span>
          </div>
          <div className="panel-body" style={{ padding: 0 }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th>Verdict</th>
                  <th>Role</th>
                </tr>
              </thead>
              <tbody>
                {report.metadata.surface_summary.map((row, i) => (
                  <tr key={i}>
                    <td>
                      <code>{row.path}</code>
                    </td>
                    <td>
                      <span className={`badge ${verdictBadge(row.verdict)}`}>{row.verdict}</span>
                    </td>
                    <td style={{ color: "var(--muted)" }}>{row.role}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="panel">
        <div className="panel-head">
          <span className="title">Layer 2b — Semantic drift</span>
          <span className="meta">{report.semantic_drifts?.length ?? 0} flags</span>
        </div>
        <div className="panel-body">
          {report.metadata?.skipped_reason && (
            <div className="error-box" style={{ marginBottom: "0.75rem" }}>
              {report.metadata.skipped_reason}
            </div>
          )}
          {report.semantic_drifts?.length ? (
            report.semantic_drifts.map((d, i) => (
              <div key={i} className="detection">
                <div className="detection-head">
                  <span className={`badge ${d.auto_act ? "auto" : "review"}`}>
                    {d.auto_act ? "auto-act" : "review"}
                  </span>
                  <strong style={{ marginLeft: 6 }}>{d.change_type}</strong>
                  <span style={{ color: "var(--muted)", marginLeft: "auto" }}>
                    conf {(d.confidence ?? 0).toFixed(2)}
                  </span>
                </div>
                <div className="detection-body">
                  {d.description}
                  {d.affected_fields?.length > 0 && (
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
                      fields: {d.affected_fields.join(", ")}
                    </div>
                  )}
                  <div className="conf-bar">
                    <div className={`fill ${confClass(d.confidence ?? 0)}`} style={{ width: `${(d.confidence ?? 0) * 100}%` }} />
                  </div>
                </div>
              </div>
            ))
          ) : (
            <div className="empty-state">// no semantic flags</div>
          )}
        </div>
      </div>

      <div className="panel">
        <div className="panel-head">
          <span className="title">Layer 3 — Patch</span>
          {report.patch?.validation && (
            <span className={`badge ${report.patch.validation.passed ? "ok" : "fail"}`}>
              {report.patch.validation.passed ? "validated" : "rollback"}
            </span>
          )}
        </div>
        <div className="panel-body">
          <DiffView text={report.patch?.combined_diff} />
          {report.patch?.validation && (
            <p style={{ marginTop: "0.75rem", fontFamily: "var(--mono)", fontSize: "0.72rem", color: "var(--muted)" }}>
              applied={String(report.patch.applied)} · temp_dir={report.patch.temp_dir ?? "null"}
            </p>
          )}
        </div>
      </div>

      <ReportDownloads report={report} />
    </>
  );
}

function ScanTab({ onLayerChange }) {
  const [presets, setPresets] = useState({});
  const [form, setForm] = useState({
    backend: "fixtures/backend",
    frontend: "fixtures/frontend",
    rev_range: "HEAD~1..HEAD",
    semantic: false,
    semantic_cache: "fixtures/semantic_cache.json",
    patch: true,
    run_validate: true,
    confidence_threshold: 0.75,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);
  const [terminal, setTerminal] = useState([]);

  useEffect(() => {
    fetch("/api/presets")
      .then((r) => r.json())
      .then(setPresets)
      .catch(() => {});
  }, []);

  const log = (text, type = "") => {
    setTerminal((t) => [...t, { text, type }]);
  };

  const applyPreset = (key) => {
    const p = presets[key];
    if (!p) return;
    setForm((f) => ({
      ...f,
      backend: p.backend,
      frontend: p.frontend,
      semantic_cache: p.semantic_cache || f.semantic_cache,
      patch: true,
      semantic: key === "demo",
    }));
    log(`preset loaded: ${p.label || key}`, "ok");
  };

  const runScan = useCallback(async () => {
    setLoading(true);
    setError("");
    setReport(null);
    setTerminal([]);
    onLayerChange?.(1);

    log(`init scan backend=${form.backend}`);
    log(`init scan frontend=${form.frontend}`);
    log(`rev_range=${form.rev_range}`);

    const steps = [
      { layer: 1, msg: "Layer 1: parsing git diff + grep consumers…", delay: 400 },
      { layer: "2a", msg: "Layer 2a: contract-surface pre-filter…", delay: 300 },
      { layer: "2b", msg: "Layer 2b: semantic analysis…", delay: 500 },
      { layer: 3, msg: "Layer 3: building patch + validation…", delay: 400 },
    ];

    let stepIdx = 0;
    const advance = () => {
      if (stepIdx < steps.length) {
        const s = steps[stepIdx++];
        onLayerChange?.(s.layer);
        log(s.msg, "active");
        setTimeout(advance, s.delay);
      }
    };
    advance();

    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          semantic: form.semantic || !!form.semantic_cache,
          semantic_cache: form.semantic_cache || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || res.statusText);
      setReport(data);
      onLayerChange?.(null);
      const s = data.summary || {};
      log(
        `complete: ${s.field_changes ?? 0} changes, ${s.frontend_breakages ?? 0} hits, ${s.semantic_flags ?? 0} flags`,
        "ok"
      );
    } catch (e) {
      setError(e.message);
      log(`error: ${e.message}`, "err");
      onLayerChange?.(null);
    } finally {
      setLoading(false);
    }
  }, [form, onLayerChange]);

  return (
    <div className="split">
      <div>
        <div className="panel">
          <div className="panel-head">
            <span className="title">Scan config</span>
            <span className="meta">POST /api/scan</span>
          </div>
          <div className="panel-body">
            <div className="preset-row">
              {Object.entries(presets).map(([k, p]) => (
                <button key={k} type="button" className="btn-ghost" onClick={() => applyPreset(k)}>
                  {p.label || k}
                </button>
              ))}
            </div>
            <div className="form-grid">
              <div className="field">
                <label>Backend path</label>
                <div className="input-wrap">
                  <span className="prefix">~/</span>
                  <input value={form.backend} onChange={(e) => setForm({ ...form, backend: e.target.value })} />
                </div>
              </div>
              <div className="field">
                <label>Frontend path</label>
                <div className="input-wrap">
                  <span className="prefix">~/</span>
                  <input value={form.frontend} onChange={(e) => setForm({ ...form, frontend: e.target.value })} />
                </div>
              </div>
              <div className="field">
                <label>Git rev range</label>
                <div className="input-wrap">
                  <span className="prefix">git</span>
                  <input value={form.rev_range} onChange={(e) => setForm({ ...form, rev_range: e.target.value })} />
                </div>
              </div>
              <div className="toggles">
                <label className="toggle">
                  <input type="checkbox" checked={form.patch} onChange={(e) => setForm({ ...form, patch: e.target.checked })} />
                  Build patch (Layer 3)
                </label>
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={form.run_validate}
                    onChange={(e) => setForm({ ...form, run_validate: e.target.checked })}
                  />
                  Validate in temp copy
                </label>
                <label className="toggle">
                  <input type="checkbox" checked={form.semantic} onChange={(e) => setForm({ ...form, semantic: e.target.checked })} />
                  Semantic LLM (live)
                </label>
              </div>
              <div className="field">
                <label>Semantic cache</label>
                <div className="input-wrap">
                  <span className="prefix">cache</span>
                  <input
                    value={form.semantic_cache}
                    onChange={(e) => setForm({ ...form, semantic_cache: e.target.value })}
                  />
                </div>
              </div>
              <button type="button" className="btn-primary" disabled={loading} onClick={runScan}>
                {loading ? "▸ Scanning…" : "▸ Run detector"}
              </button>
              {error && <div className="error-box">{error}</div>}
            </div>
          </div>
        </div>
      </div>

      <div>
        <Terminal lines={terminal} />
        {report ? (
          <ReportView report={report} />
        ) : (
          <div className="empty-state">
            {loading ? "// pipeline running…" : "// configure repos and run scan"}
          </div>
        )}
      </div>
    </div>
  );
}

function DemoTab() {
  const [beats, setBeats] = useState([]);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch("/api/demo/beats")
      .then((r) => r.json())
      .then((d) => setBeats(d.beats || []))
      .catch(() => {});
  }, []);

  const runDemoScan = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          backend: "fixtures/backend",
          frontend: "fixtures/frontend",
          patch: true,
          run_validate: true,
          semantic_cache: "fixtures/semantic_cache.json",
        }),
      });
      setReport(await res.json());
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <div className="panel">
        <div className="panel-head">
          <span className="title">5-beat demo</span>
          <button type="button" className="btn-ghost" onClick={runDemoScan} disabled={loading}>
            {loading ? "running…" : "▸ run fixtures"}
          </button>
        </div>
        <div className="panel-body">
          <div className="beat-grid">
            {beats.map((b) => (
              <div key={b.id} className="beat-card">
                <div className="beat-head">
                  <span className="beat-num">0{b.id}</span>
                  <h3>{b.title}</h3>
                </div>
                <div className="beat-body">
                  <p style={{ margin: "0 0 0.5rem", color: "var(--muted)" }}>{b.body}</p>
                  {b.rendered && (
                    <div style={{ fontFamily: "var(--mono)", fontSize: "0.72rem" }}>
                      rendered: <code style={{ color: "var(--red)" }}>{b.rendered}</code>
                    </div>
                  )}
                  {b.fixed_rendered && (
                    <div style={{ fontFamily: "var(--mono)", fontSize: "0.72rem", marginTop: 4 }}>
                      fixed: <code style={{ color: "var(--green)" }}>{b.fixed_rendered}</code>
                    </div>
                  )}
                  {b.git && <pre className="code-block">{b.git}</pre>}
                  {b.highlight && <pre className="code-block">const id = {b.highlight};</pre>}
                  {b.code && b.id === 1 && <pre className="code-block">{b.code}</pre>}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
      {report && <ReportView report={report} />}
    </>
  );
}

function EvalTab() {
  const [data, setData] = useState(null);

  useEffect(() => {
    fetch("/api/eval/summary")
      .then((r) => r.json())
      .then(setData)
      .catch(() => {});
  }, []);

  if (!data) return <div className="empty-state">// loading eval data…</div>;

  const em = data.expanded_manual;

  return (
    <div className="panel">
      <div className="panel-head">
        <span className="title">Eval summary</span>
        <span className="meta">honest metrics · FINDINGS.md</span>
      </div>
      <div className="panel-body">
        {em && (
          <>
            <div className="metrics" style={{ marginBottom: "1.25rem" }}>
              <div className="metric">
                <div className="val alert">{(em.fp_rate * 100).toFixed(0)}%</div>
                <div className="lbl">FP rate (n=56)</div>
              </div>
              <div className="metric">
                <div className="val ok">{(em.auto_act_precision * 100).toFixed(0)}%</div>
                <div className="lbl">Auto-act precision</div>
              </div>
            </div>
            <div style={{ marginBottom: "1.25rem" }}>
              <div className="eval-bar-row">
                <span className="label">false positive</span>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${em.fp_rate * 100}%`, background: "var(--red)" }} />
                </div>
                <span className="num" style={{ color: "var(--red)" }}>
                  {(em.fp_rate * 100).toFixed(0)}%
                </span>
              </div>
              <div className="eval-bar-row">
                <span className="label">auto-act prec</span>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${em.auto_act_precision * 100}%` }} />
                </div>
                <span className="num">{(em.auto_act_precision * 100).toFixed(0)}%</span>
              </div>
            </div>
          </>
        )}
        <table className="data-table">
          <thead>
            <tr>
              <th>Dataset</th>
              <th>Commits</th>
              <th>LLM calls</th>
              <th>Pre-filtered</th>
              <th>Flags</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(data)
              .filter(([k]) => k !== "expanded_manual")
              .map(([k, v]) => (
                <tr key={k}>
                  <td style={{ color: "var(--cyan)" }}>{k}</td>
                  <td>{v.candidates_run ?? "—"}</td>
                  <td>{v.llm_calls_made ?? "—"}</td>
                  <td>{v.prefilter_skipped_llm ?? "—"}</td>
                  <td>{v.total_semantic_flags ?? "—"}</td>
                </tr>
              ))}
          </tbody>
        </table>
        <p style={{ fontFamily: "var(--mono)", fontSize: "0.68rem", color: "var(--muted)", marginTop: "1rem" }}>
          // small samples unstable — expanded n=56 FP ~48%, auto-act ~71%
        </p>
      </div>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("scan");
  const [activeLayer, setActiveLayer] = useState(null);
  const [health, setHealth] = useState(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth({ ok: false }));
  }, []);

  return (
    <div className="app">
      <Hud health={health} />
      <Pipeline activeLayer={activeLayer} />
      <div className="tabs">
        {[
          ["scan", "Scan"],
          ["demo", "Demo"],
          ["eval", "Eval"],
        ].map(([id, label]) => (
          <button key={id} type="button" className={tab === id ? "active" : ""} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "scan" && <ScanTab onLayerChange={setActiveLayer} />}
      {tab === "demo" && <DemoTab />}
      {tab === "eval" && <EvalTab />}
    </div>
  );
}
