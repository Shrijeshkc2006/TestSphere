import { useEffect, useRef } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Orbit,
  ArrowUpRight,
  ArrowRight,
  Aperture,
  ScanLine,
  GitPullRequest,
  Layers3,
} from "lucide-react";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { HeroEnergy } from "../components/effects/hero/HeroEnergy";
import { PrimaryCTA } from "../components/effects/PrimaryCTA";
import WorkflowDemo from "../components/WorkflowDemo";
import PlanFilm from "../components/PlanFilm";
import "./landing.css";

gsap.registerPlugin(ScrollTrigger);
function Brand() {
  return (
    <Link to="/" className="ts-brand">
      <Orbit size={27} /> TestSphere
    </Link>
  );
}
export default function LandingPage() {
  const navigate = useNavigate(),
    root = useRef(null);
  useEffect(() => {
    const media = gsap.matchMedia();
    media.add("(prefers-reduced-motion: no-preference)", () => {
      root.current.querySelectorAll("[data-reveal]").forEach((el) =>
        gsap.from(el, {
          y: 24,
          duration: 0.7,
          ease: "power2.out",
          scrollTrigger: { trigger: el, start: "top 95%", once: true },
        }),
      );
    });
    return () => media.revert();
  }, []);
  return (
    <main ref={root} className="launch">
      <header className="site-bar">
        <div className="launch-width">
          <Brand />
          <nav aria-label="Product navigation">
            <a href="#workflow">Workflow</a>
            <a href="#capabilities">Capabilities</a>
          </nav>
          <div>
            <Link to="/login">Sign in</Link>
            <Link className="nav-cta" to="/register">
              Get started <ArrowUpRight size={14} />
            </Link>
          </div>
        </div>
      </header>
      <section id="top" className="hero launch-hero">
        <HeroEnergy />
        <div className="hero-copy launch-width">
          <h1>
            Describe a journey.
            <br />
            Test it in a browser.
          </h1>
          <p>
            Turn plain-English requirements into editable test plans and
            Playwright scripts. Review each step, run the test, and inspect the
            evidence.
          </p>
          <div className="hero-actions">
            <PrimaryCTA onClick={() => navigate("/register")}>
              Create workspace
            </PrimaryCTA>
            <a href="#workflow">
              See it work <ArrowRight size={16} />
            </a>
          </div>
        </div>
        <div className="hero-scene launch-width">
          <PlanFilm hero />
        </div>
      </section>
      <section className="workflow launch-width" id="workflow" data-reveal>
        <div className="section-kicker">
          <ScanLine size={15} /> Interactive walkthrough
        </div>
        <h2>Inside a test run.</h2>
        <p>
          Follow a sample checkout from the first page visit to the final
          assertion.
        </p>
        <WorkflowDemo />
      </section>
      <section className="capabilities" id="capabilities">
        <div className="launch-width" data-reveal>
          <div className="section-kicker">
            <Aperture size={15} /> Capabilities
          </div>
          <h2>From intent to evidence.</h2>
          <div className="cap-grid">
            {[
              [
                Layers3,
                "Editable test plans",
                "Turn a requirement into ordered browser actions. Inspect selectors, adjust assertions and approve the plan before execution.",
              ],
              [
                GitPullRequest,
                "Locator recovery",
                "Inspect proposed selector repairs, their confidence and validation results when an element changes.",
              ],
              [
                ScanLine,
                "Run evidence",
                "Follow step outcomes as they arrive. Open failure details and download the screenshots, traces and reports captured for a run.",
              ],
            ].map(([Icon, title, body]) => (
              <article key={title}>
                <Icon />
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>
      <footer className="site-footer">
        <div className="footer-statement">
          Your next release,
          <br />
          <em>tested in the browser.</em>
        </div>
        <div className="launch-width footer-main">
          <div className="footer-brand">
            <Brand />
            <p>
              Browser testing for the people who build and maintain web
              applications.
            </p>
          </div>
          <div className="footer-links">
            <div>
              <small>PRODUCT</small>
              <a href="#top">Overview</a>
              <a href="#workflow">How it works</a>
              <a href="#capabilities">Capabilities</a>
            </div>
            <div>
              <small>WORKSPACE</small>
              <Link to="/register">Create workspace</Link>
              <Link to="/login">Sign in</Link>
            </div>
          </div>
        </div>
        <div className="launch-width footer-bottom">
          <span>© 2026 TestSphere</span>
          <a href="#top">Back to top ↑</a>
        </div>
      </footer>
    </main>
  );
}
