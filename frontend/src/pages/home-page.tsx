import { motion, useReducedMotion } from "motion/react";
import { ArrowDown, ArrowRight, ArrowUpRight, AudioLines, BookOpenText, Eye, Image as ImageIcon, Menu, Network, ShieldCheck, Sparkles, X, Zap } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import { Link } from "react-router";

import { Brand } from "@/components/brand";
import type { DragState } from "@/components/landing/scene";
import { StatusIndicator } from "@/components/status-indicator";
import { Button } from "@/components/ui/button";

import "@/landing.css";

function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);
  return matches;
}

function Reveal({ children, className = "", delay = 0 }: { children: ReactNode; className?: string; delay?: number }) {
  const reducedMotion = useReducedMotion();
  return (
    <motion.div
      className={className}
      initial={reducedMotion ? false : { opacity: 0, y: 24 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.12 }}
      transition={{ duration: reducedMotion ? 0 : 0.7, delay: reducedMotion ? 0 : delay, ease: [0.22, 0.7, 0.22, 1] }}
    >
      {children}
    </motion.div>
  );
}

function smoothstep(start: number, end: number, value: number) {
  const t = Math.max(0, Math.min(1, (value - start) / Math.max(1, end - start)));
  return t * t * (3 - 2 * t);
}

const capabilities = [
  { number: "01", title: "Adaptive routing", body: "Select an execution path based on request policy, provider health, and available models.", image: "/media/neural-routing-hub.webp", alt: "Abstract illustration of connected routing paths" },
  { number: "02", title: "Grounded context", body: "Retrieve relevant document passages and keep source references attached to the answer.", image: "/media/crystal-inference-engine.webp", alt: "Abstract crystalline inference engine" },
  { number: "03", title: "Visible execution", body: "Inspect plans, trace events, model choices, and reported usage from each run.", image: "/media/inference-observatory.webp", alt: "Abstract observability interface" },
];

const modalities = [
  { icon: Network, tag: "01 / REASON", title: "Text & reasoning", body: "Send a question and let the planner choose the path for it." },
  { icon: ImageIcon, tag: "02 / SEE", title: "Image understanding", body: "Attach an image for visual analysis alongside your prompt." },
  { icon: AudioLines, tag: "03 / HEAR", title: "Audio input", body: "Transcribe speech and continue through the inference route." },
  { icon: BookOpenText, tag: "04 / GROUND", title: "Knowledge search", body: "Bring your uploaded documents into a cited response." },
];

const NeuralScene = lazy(() => import("@/components/landing/scene").then((module) => ({ default: module.NeuralScene })));

function StaticNeuralPoster() {
  return <div className="landing-model-layer" aria-hidden="true"><picture className="landing-model-poster"><source media="(max-width: 760px)" srcSet="/media/neural-core-poster-mobile.webp" /><img src="/media/neural-core-poster.webp" alt="" width="900" height="900" /></picture></div>;
}

export function HomePage() {
  const mobile = useMediaQuery("(max-width: 760px)");
  const reducedMotion = useMediaQuery("(prefers-reduced-motion: reduce)");
  const drag = useRef<DragState>({ x: 0, y: 0, active: false, lastX: 0, lastY: 0 });
  const videoRef = useRef<HTMLVideoElement>(null);
  const dayRef = useRef<HTMLDivElement>(null);
  const violetRef = useRef<HTMLDivElement>(null);
  const nightRef = useRef<HTMLDivElement>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const y = window.scrollY;
      const height = window.innerHeight;
      const endTop = document.getElementById("get-started")?.offsetTop ?? 0;
      const violet = smoothstep(height * 0.15, height * 1.05, y);
      const night = smoothstep(endTop - height * 1.1, endTop - height * 0.1, y);
      if (dayRef.current) {
        dayRef.current.style.opacity = String(1 - violet);
        dayRef.current.style.transform = `scale(${1 + violet * 0.08}) translateY(${-y * 0.035}px)`;
      }
      if (violetRef.current) violetRef.current.style.opacity = String(violet * (1 - night));
      if (nightRef.current) nightRef.current.style.opacity = String(night);
      setScrolled(y > height * 0.5);
      const video = videoRef.current;
      if (video && !reducedMotion) {
        if (violet > 0.99 && !video.paused) video.pause();
        else if (violet < 0.98 && video.paused) void video.play().catch(() => undefined);
      }
    };
    const schedule = () => { if (!frame) frame = window.requestAnimationFrame(update); };
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [reducedMotion]);

  function beginDrag(event: PointerEvent<HTMLDivElement>) {
    if (reducedMotion) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    Object.assign(drag.current, { active: true, lastX: event.clientX, lastY: event.clientY });
  }
  function moveDrag(event: PointerEvent<HTMLDivElement>) {
    if (!drag.current.active) return;
    const dx = event.clientX - drag.current.lastX;
    const dy = event.clientY - drag.current.lastY;
    drag.current.x = Math.max(-1.1, Math.min(1.1, drag.current.x + dx * 0.006));
    drag.current.y = Math.max(-0.65, Math.min(0.65, drag.current.y + dy * 0.004));
    drag.current.lastX = event.clientX;
    drag.current.lastY = event.clientY;
  }
  function endDrag() { drag.current.active = false; }
  function rotateWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      drag.current.x = Math.max(-1.1, Math.min(1.1, drag.current.x + (event.key === "ArrowLeft" ? -0.18 : 0.18)));
    } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      drag.current.y = Math.max(-0.65, Math.min(0.65, drag.current.y + (event.key === "ArrowUp" ? -0.12 : 0.12)));
    }
  }
  function updatePointer(event: PointerEvent<HTMLElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty("--pointer-x", `${event.clientX - bounds.left}px`);
    event.currentTarget.style.setProperty("--pointer-y", `${event.clientY - bounds.top}px`);
  }

  return (
    <div className="landing-page">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <div className="landing-scene" aria-hidden="true">
        <div ref={dayRef} className="landing-day">
          {!reducedMotion && <video ref={videoRef} autoPlay muted loop playsInline preload="metadata" poster="/media/neural-signal-flow-poster.webp" src="/media/neural-signal-flow-muted.mp4" />}
        </div>
        <div ref={violetRef} className="landing-violet" />
        <div ref={nightRef} className="landing-night" />
        {reducedMotion ? <StaticNeuralPoster /> : <Suspense fallback={<StaticNeuralPoster />}><NeuralScene mobile={mobile} reducedMotion={reducedMotion} drag={drag} /></Suspense>}
      </div>

      <header className={`landing-nav ${scrolled ? "landing-nav-scrolled" : ""}`}>
        <Brand />
        <nav className={menuOpen ? "landing-nav-links is-open" : "landing-nav-links"} aria-label="Site navigation">
          <a href="#architecture" onClick={() => setMenuOpen(false)}>Architecture</a>
          <a href="#capabilities" onClick={() => setMenuOpen(false)}>Capabilities</a>
          <a href="#modalities" onClick={() => setMenuOpen(false)}>Modalities</a>
        </nav>
        <div className="landing-nav-actions">
          <Link className="landing-nav-console" to="/app">Console <ArrowUpRight size={15} /></Link>
          <Button asChild size="sm"><Link to="/signup">Get started <ArrowRight size={15} /></Link></Button>
        </div>
        <button className="landing-menu-button" type="button" aria-label={menuOpen ? "Close menu" : "Open menu"} aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>{menuOpen ? <X size={22} /> : <Menu size={22} />}</button>
      </header>

      <main id="main-content" className="landing-content">
        <section id="hero" className="landing-hero landing-section" onPointerMove={updatePointer} aria-labelledby="landing-title">
          <div className="landing-ripple" aria-hidden="true" />
          <div className="landing-hero-copy">
            <span className="landing-kicker"><span /> SELF-OPTIMIZING AI INFERENCE</span>
            <h1 id="landing-title">Intelligence, <em>in motion.</em></h1>
            <p>One adaptive path through models, tools, and knowledge. Every decision visible from request to response.</p>
            <div className="landing-hero-actions">
              <Button asChild size="lg"><Link to="/app">Explore the console <ArrowRight size={18} /></Link></Button>
              <a className="landing-text-link" href="#architecture">How it works <ArrowUpRight size={17} /></a>
            </div>
            <div className="landing-live"><StatusIndicator verbose /><span>Live service status</span></div>
          </div>
          <div className="landing-model-hitbox" role="button" tabIndex={0} aria-label="Rotate the 3D neural core with drag or arrow keys" onKeyDown={rotateWithKeyboard} onPointerDown={beginDrag} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}>
            <span className="landing-drag-hint">DRAG TO EXPLORE <span aria-hidden="true">↔</span></span>
          </div>
          <a className="landing-scroll-card" href="#architecture"><span>Scroll to<br />explore the system</span><ArrowDown size={23} /></a>
        </section>

        <section id="architecture" className="landing-architecture landing-section" aria-labelledby="architecture-title">
          <Reveal className="landing-section-intro"><span className="landing-kicker">01 / THE ARCHITECTURE</span><h2 id="architecture-title">A route for <em>every request.</em></h2><p>NeuroRoute composes a path around the request, its constraints, and the capabilities available now.</p></Reveal>
          <Reveal className="landing-route-panel">
            <div className="landing-route-top"><span className="landing-route-brand"><span className="landing-route-dot" /> NeuroRoute / execution path</span><StatusIndicator /></div>
            <div className="landing-route-body">
              <div className="landing-route-heading"><span className="landing-kicker">REQUEST FLOW</span><h3>One request. <em>Many possible paths.</em></h3><p>NeuroRoute reads the request, chooses the work it needs, and records what actually happened. Each live run has its own execution graph.</p></div>
              <div className="landing-route-map" aria-label="Illustrative routes for simple, knowledge, and multimodal requests">
                <div className="landing-route-entry"><span className="landing-route-icon"><Network size={21} /></span><small>START</small><strong>Your request</strong><p>Input and constraints</p></div>
                <div className="landing-route-junction"><span className="landing-route-pulse" /><small>ROUTE DECISION</small><strong>Choose the work</strong><p>Based on the request</p></div>
                <div className="landing-route-lanes"><div className="landing-route-lane"><span className="landing-route-icon"><Zap size={19} /></span><div><small>SIMPLE</small><strong>Fast text path</strong></div><ArrowRight size={18} /></div><div className="landing-route-lane"><span className="landing-route-icon"><BookOpenText size={19} /></span><div><small>KNOWLEDGE</small><strong>Retrieve and answer</strong></div><ArrowRight size={18} /></div><div className="landing-route-lane"><span className="landing-route-icon"><Eye size={19} /></span><div><small>MULTIMODAL</small><strong>Understand and answer</strong></div><ArrowRight size={18} /></div></div>
                <div className="landing-route-output"><span className="landing-route-icon"><Sparkles size={21} /></span><small>RECORDED RESULT</small><strong>Answer + trace</strong><p>Inspect every step</p></div>
              </div>
              <div className="landing-route-foot"><ShieldCheck size={17} /><span>Illustrative pathways. The actual route adapts to your request and available providers.</span></div>
            </div>
          </Reveal>
        </section>

        <section id="capabilities" className="landing-capabilities landing-section" aria-labelledby="capabilities-title">
          <Reveal className="landing-capabilities-heading"><div><span className="landing-kicker">02 / THE CAPABILITIES</span><h2 id="capabilities-title">The right pathway, <em>made visible.</em></h2></div><p>Routing, context, and observability work together. The interface shows measured results when a real request has produced them.</p></Reveal>
          <div className="landing-capability-grid">
            {capabilities.map((item, index) => <Reveal className="landing-capability-card" key={item.title} delay={index * 0.08}><div className="landing-capability-image"><img src={item.image} alt={item.alt} loading="lazy" /></div><div className="landing-capability-copy"><span className="landing-kicker">{item.number} / NEUROROUTE</span><h3>{item.title}</h3><p>{item.body}</p><ArrowUpRight size={20} aria-hidden="true" /></div></Reveal>)}
          </div>
          <Reveal className="landing-process-strip"><div><span>01</span><strong>Understand the request</strong><p>Read its input and policy.</p></div><div><span>02</span><strong>Build the route</strong><p>Select eligible execution steps.</p></div><div><span>03</span><strong>Record the outcome</strong><p>Keep the trace and measured usage.</p></div></Reveal>
        </section>

        <section id="modalities" className="landing-modalities landing-section" aria-labelledby="modalities-title">
          <Reveal className="landing-modalities-heading"><span className="landing-kicker">03 / MULTIMODAL INPUT</span><h2 id="modalities-title">Ask in the way <em>that fits.</em></h2><p>Text, images, audio, and your knowledge base enter through one orchestration layer.</p></Reveal>
          <div className="landing-modality-grid">
            {modalities.map(({ icon: Icon, tag, title, body }, index) => <Reveal className="landing-modality-card" key={tag} delay={index * 0.06}><div className="landing-modality-top"><span>{tag}</span><Icon size={22} strokeWidth={1.5} /></div><h3>{title}</h3><p>{body}</p><span className="landing-modality-rule" /></Reveal>)}
          </div>
          <Reveal className="landing-modality-foot"><Eye size={18} /><span>Understand images and speech, then inspect how each request was processed.</span></Reveal>
        </section>

        <section id="get-started" className="landing-end landing-section" aria-labelledby="get-started-title">
          <Reveal className="landing-cta-panel"><span className="landing-kicker">THE NEXT REQUEST STARTS HERE</span><h2 id="get-started-title">Find a better <em>way through.</em></h2><p>Bring your requests into a workspace that can plan the route and show what happened along the way.</p><div className="landing-cta-actions"><Button asChild size="lg"><Link to="/signup">Create your workspace <ArrowRight size={18} /></Link></Button><Button asChild variant="secondary" size="lg"><Link to="/login">Sign in</Link></Button></div></Reveal>
          <Reveal className="landing-closing-statement"><span className="landing-kicker">THE NEUROROUTE PRINCIPLE</span><p>Intelligence isn&apos;t thinking harder,<br /><em>it&apos;s knowing how hard to think.</em></p></Reveal>
          <footer className="landing-footer"><div className="landing-footer-top"><div><Brand /><p>Adaptive inference with a visible path.</p></div><nav aria-label="Footer navigation"><a href="#architecture">Architecture</a><a href="#capabilities">Capabilities</a><a href="#modalities">Modalities</a><Link to="/app">Console</Link></nav></div><div className="landing-footer-bottom"><span>© {new Date().getFullYear()} NeuroRoute</span><span>Neural core adapted from <a href="https://sketchfab.com/3d-models/alien-neuron-network-core-9b1af8411cf94819af3c60fef1ab6c36" target="_blank" rel="noreferrer">3dhdscan</a> under <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>.</span></div><div className="landing-wordmark" aria-hidden="true">NEUROROUTE</div></footer>
        </section>
      </main>
    </div>
  );
}
