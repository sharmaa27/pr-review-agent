import React, { useEffect, useRef } from "react";
import "./landing.css";

export default function Landing() {
  const heroRef = useRef(null);

  useEffect(() => {
    // parallax on the hero mountain
    const hero = heroRef.current;
    const onScroll = () => {
      const y = window.scrollY;
      if (hero && y < window.innerHeight) {
        hero.style.transform = `translateY(${y * 0.18}px) scale(1.02)`;
      }
    };
    window.addEventListener("scroll", onScroll, { passive: true });

    // reveal-on-scroll
    const io = new IntersectionObserver(
      (entries) => {
        entries.forEach((e) => {
          if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
        });
      },
      { threshold: 0.15 }
    );
    const els = document.querySelectorAll(".reveal");
    els.forEach((el, i) => { el.style.transitionDelay = `${(i % 4) * 0.08}s`; io.observe(el); });

    return () => { window.removeEventListener("scroll", onScroll); io.disconnect(); };
  }, []);

  return (
    <div className="landing">
      <nav>
        <div className="brand">
          <span className="mark">◭</span>
          <span>TRESMARES<small>PR&nbsp;REVIEW&nbsp;AGENT</small></span>
        </div>
        <div className="links">
          <a href="#about">About</a>
          <a href="#pipeline">Pipeline</a>
          <a href="#benchmarks">Benchmarks</a>
          <a href="#contact">Contact</a>
        </div>
        <div className="nav-right">
          <div className="lang">EN</div>
          <a className="portal" href="#">GitHub&nbsp;&nbsp;↗</a>
        </div>
      </nav>

      <header>
        <div className="hero-img" ref={heroRef}>
          <svg viewBox="0 0 1000 800" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="#f3f2ef" /><stop offset="1" stopColor="#e7e6e2" />
              </linearGradient>
              <linearGradient id="m1" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="#cfceca" /><stop offset="1" stopColor="#a9a8a3" />
              </linearGradient>
              <linearGradient id="m2" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="#b9b8b3" /><stop offset="1" stopColor="#8f8e89" />
              </linearGradient>
              <linearGradient id="m3" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stopColor="#807f7a" /><stop offset="1" stopColor="#5f5e5a" />
              </linearGradient>
              <filter id="grain">
                <feTurbulence type="fractalNoise" baseFrequency="0.75" numOctaves="2" stitchTiles="stitch" />
                <feColorMatrix type="saturate" values="0" />
                <feComponentTransfer><feFuncA type="linear" slope="0.6" /></feComponentTransfer>
                <feComposite operator="in" in2="SourceGraphic" />
              </filter>
            </defs>
            <rect width="1000" height="800" fill="url(#sky)" />
            <path d="M0 560 L250 380 L430 470 L620 300 L1000 520 L1000 800 L0 800 Z" fill="url(#m1)" />
            <path d="M0 640 L320 470 L560 560 L760 430 L1000 600 L1000 800 L0 800 Z" fill="url(#m2)" />
            <path d="M300 800 L640 500 L780 590 L1000 470 L1000 800 Z" fill="url(#m3)" />
            <rect width="1000" height="800" filter="url(#grain)" opacity="0.5" />
          </svg>
        </div>
        <div className="hero-fade" />
        <span className="dot" />

        <div className="hero-inner">
          <h1>
            <span className="w"><span>Review</span></span>
            <span className="w"><span>to</span></span>
            <span className="w"><span>ship</span></span>
          </h1>
        </div>

        <div className="sub">
          Autonomous, context-aware pull-request review for high-velocity Python teams.
          <a className="cta" href="#pipeline">See the pipeline →</a>
        </div>
        <div className="scroll">Scroll</div>
      </header>

      <section id="about">
        <div className="eyebrow reveal">What it does</div>
        <div className="lead reveal">
          Every pull request, reviewed in seconds.{" "}
          <span className="g">The agent reads the diff, retrieves the surrounding code, critiques its own findings, and posts inline comments with severity and confidence.</span>
        </div>
        <div className="stats">
          <div className="stat reveal"><div className="n">&lt;60s</div><div className="l">Median review time</div></div>
          <div className="stat reveal"><div className="n">5</div><div className="l">Stage LangGraph pipeline</div></div>
          <div className="stat reveal"><div className="n">$0</div><div className="l">Cost on Groq free tier</div></div>
          <div className="stat reveal"><div className="n">100%</div><div className="l">Self-hosted, one command</div></div>
        </div>
      </section>

      <section id="pipeline">
        <div className="eyebrow reveal">How it works</div>
        <div className="lead reveal">A graph, not a prompt.</div>
        <div className="feat">
          <div className="cell reveal"><div className="num">01</div><h3>Ingest &amp; queue</h3><p>Signed webhook lands, a Postgres SKIP LOCKED queue enqueues the job, and the API returns 200 in milliseconds.</p></div>
          <div className="cell reveal"><div className="num">02</div><h3>Retrieve context</h3><p>The repo is chunked by function with tree-sitter and embedded into pgvector, so review is grounded in real code.</p></div>
          <div className="cell reveal"><div className="num">03</div><h3>Analyze</h3><p>An LLM reviews only the added lines against retrieved context and drafts comments with a severity level.</p></div>
          <div className="cell reveal"><div className="num">04</div><h3>Self-critique</h3><p>A second pass re-scores each draft and drops low-confidence noise before anything reaches the developer.</p></div>
          <div className="cell reveal"><div className="num">05</div><h3>Post inline</h3><p>Surviving comments post as a single GitHub review, tracked for acceptance rate and cost per run.</p></div>
          <div className="cell reveal"><div className="num">06</div><h3>Measure</h3><p>A benchmark harness scores the agent against real human review comments — precision, recall, F1.</p></div>
        </div>
      </section>

      <section id="benchmarks">
        <div className="eyebrow reveal">Proof</div>
        <div className="lead reveal">
          Measured, not claimed.{" "}
          <span className="g">Benchmarked on real merged open-source PRs with a fixed, documented matching rule — thresholds reported, limits stated.</span>
        </div>
      </section>

      <footer id="contact">
        <div className="big">Ship<br />with<br />confidence.</div>
        <div className="meta">
          PR Review Agent<br />
          FastAPI · LangGraph · pgvector · Groq<br />
          © 2026 — built by Vipul Sharma
        </div>
      </footer>
    </div>
  );
}
