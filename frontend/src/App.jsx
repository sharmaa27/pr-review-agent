import React, { useEffect, useState, useCallback } from "react";
import { api } from "./api.js";

const money = (n) => (Number(n || 0) === 0 ? "Free tier" : `$${Number(n).toFixed(4)}`);
const pct = (n) => `${Math.round(Number(n || 0) * 100)}%`;
const rel = (d) => {
  const s = Math.max(0, (Date.now() - new Date(d).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};
const short = (sha) => (sha || "").slice(0, 7);

const I = {
  reviews: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2",
  comment: "M8 12h.01M12 12h.01M16 12h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z",
  cost: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8V6m0 12v-2",
  check: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z",
  cache: "M4 7v10c0 2 1.5 3 4 3h8c2.5 0 4-1 4-3V7M4 7c0-2 1.5-3 4-3h8c2.5 0 4 1 4 3M4 7c0 2 1.5 3 4 3h8c2.5 0 4-1 4-3",
};

const Icon = ({ d }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" width="20" height="20">
    <path d={d} />
  </svg>
);

function Stat({ label, value, sub, accent, icon }) {
  return (
    <div className="card">
      <div className="card-icon" style={{ background: `${accent}22`, color: accent }}>
        <Icon d={icon} />
      </div>
      <div className="card-value">{value}</div>
      <div className="card-label">{label}</div>
      {sub && <div className="card-sub">{sub}</div>}
    </div>
  );
}

function SeverityPill({ s }) {
  return <span className={`pill sev-${s}`}>{s}</span>;
}

export default function App() {
  const [stats, setStats] = useState(null);
  const [reviews, setReviews] = useState([]);
  const [selected, setSelected] = useState(null);
  const [comments, setComments] = useState([]);
  const [err, setErr] = useState(null);

  const load = useCallback(() => {
    Promise.all([api.stats(), api.reviews()])
      .then(([s, r]) => { setStats(s); setReviews(r); setErr(null); })
      .catch((e) => setErr(String(e)));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  function openReview(id) {
    setSelected(id);
    api.comments(id).then(setComments).catch((e) => setErr(String(e)));
  }

  return (
    <div className="wrap">
      <header className="topbar">
        <div className="brand">
          <div className="logo">◧</div>
          <div>
            <h1>PR Review Agent</h1>
            <p className="tagline">Autonomous code review · LangGraph · pgvector</p>
          </div>
        </div>
        <div className="live"><span className="dot" /> Live · auto-refresh 5s</div>
      </header>

      {err && <div className="error">{err}</div>}

      <div className="cards">
        <Stat label="Reviews run" value={stats ? stats.total_reviews : "—"}
          accent="#6ea8fe" icon={I.reviews} />
        <Stat label="Comments posted" value={stats ? stats.total_comments : "—"}
          accent="#a78bfa" icon={I.comment} />
        <Stat label="Avg cost / review" value={stats ? money(stats.avg_cost_per_review) : "—"}
          sub="Groq free tier" accent="#34d399" icon={I.cost} />
        <Stat label="Acceptance rate" value={stats ? pct(stats.acceptance_rate) : "—"}
          sub={stats ? `${stats.pending || 0} pending` : ""} accent="#fbbf24" icon={I.check} />
        <Stat label="Cache hit rate" value={stats ? pct(stats.cache_hit_rate) : "—"}
          sub="LLM response cache" accent="#f472b6" icon={I.cache} />
      </div>

      <div className="section-head">
        <h2>Recent reviews</h2>
        <span className="count">{reviews.length}</span>
      </div>

      {reviews.length === 0 ? (
        <div className="empty">
          <div className="empty-mark">◧</div>
          <h3>No reviews yet</h3>
          <p>Open a pull request on an installed repo and the agent's review will appear here.</p>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Repository</th><th>PR</th><th>Commit</th><th>Files</th>
                <th>Comments</th><th>Cost</th><th>Cache</th><th>When</th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((r) => (
                <tr key={r.id} className={`row ${selected === r.id ? "active" : ""}`}
                  onClick={() => openReview(r.id)}>
                  <td className="mono">{r.repo_full_name}</td>
                  <td><span className="prtag">#{r.pr_number}</span></td>
                  <td className="mono dim">{short(r.head_sha)}</td>
                  <td>{r.files_reviewed}</td>
                  <td><strong>{r.comments_posted}</strong></td>
                  <td>{money(r.est_cost_usd)}</td>
                  <td className="dim">{r.cache_hits}/{r.cache_hits + r.llm_calls}</td>
                  <td className="dim">{rel(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected && (
        <div className="drawer">
          <div className="section-head">
            <h2>Comments · review #{selected}</h2>
            <button className="close" onClick={() => setSelected(null)}>✕</button>
          </div>
          {comments.length === 0 && <p className="dim">No comments on this review.</p>}
          {comments.map((c, i) => (
            <div key={i} className={`comment sev-border-${c.severity}`}>
              <div className="comment-head">
                <span className="mono">{c.file_path}<span className="dim">:{c.line}</span></span>
                <div className="meta">
                  <SeverityPill s={c.severity} />
                  <span className={`outcome o-${c.outcome}`}>{c.outcome}</span>
                </div>
              </div>
              <div className="comment-body">{c.body}</div>
              <div className="confbar">
                <div className="confbar-fill" style={{ width: `${Math.round(c.confidence * 100)}%` }} />
                <span className="confbar-label">confidence {Number(c.confidence).toFixed(2)}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
