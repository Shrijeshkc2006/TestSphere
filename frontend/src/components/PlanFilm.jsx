import { useEffect, useRef, useState } from "react";
import {
  Braces,
  ChevronRight,
  ListOrdered,
  MessageSquare,
  Pause,
  Play,
} from "lucide-react";
import "./plan-film.css";

const exampleFrames = [
  {
    label: "Requirement",
    icon: MessageSquare,
    caption: "Read the requested journey",
    lines: [
      "Open the checkout page.",
      "Place the order.",
      "Check that a confirmation appears.",
    ],
  },
  {
    label: "Test plan",
    icon: ListOrdered,
    caption: "Break the journey into browser actions",
    lines: [
      "Navigate to /checkout",
      "Click the “Place order” button",
      "Assert that “Order confirmed” is visible",
    ],
  },
  {
    label: "Script",
    icon: Braces,
    caption: "Express each check in Playwright",
    lines: [
      "await page.goto('/checkout');",
      "await page.getByRole('button',",
      "  { name: 'Place order' }).click();",
      "await expect(page.getByText(",
      "  'Order confirmed')).toBeVisible();",
    ],
  },
];

export default function PlanFilm({ hero = false, plan, steps }) {
  const frames = plan
    ? [
        {
          ...exampleFrames[0],
          caption: "Submitted requirement",
          lines: [plan.requirements || "No requirement supplied"],
        },
        {
          ...exampleFrames[1],
          caption: "Current plan steps",
          lines: steps.map((step) => step.title + " · " + step.action_type),
        },
      ]
    : exampleFrames;
  const root = useRef(null);
  const [scene, setScene] = useState(plan ? 1 : 0);
  const [playing, setPlaying] = useState(
    () => !plan && !matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) =>
      setVisible(entry.isIntersecting),
    );
    observer.observe(root.current);
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const stop = () => {
      if (motion.matches) setPlaying(false);
    };
    motion.addEventListener("change", stop);
    return () => {
      observer.disconnect();
      motion.removeEventListener("change", stop);
    };
  }, []);
  useEffect(() => {
    if (!visible || !playing) return;
    const timer = setTimeout(
      () => setScene((i) => (i + 1) % frames.length),
      4300,
    );
    return () => clearTimeout(timer);
  }, [playing, visible, scene, frames.length]);
  const frame = frames[scene];
  function select(i) {
    setScene(i);
    setPlaying(false);
  }
  return (
    <section
      ref={root}
      className={"plan-film " + (hero ? "hero-tour tour" : "editor-film")}
      aria-label={
        plan
          ? "Your plan walkthrough"
          : "Example requirement to Playwright walkthrough"
      }
    >
      {hero && (
        <div className="tour-prompt">
          <MessageSquare size={15} /> Verify a checkout journey
        </div>
      )}
      <div className="film-panes">
        {hero && (
          <div className="tour-prose">
            <strong>What should checkout do?</strong>
            <p>
              A customer can place an order and see a confirmation. Check this
              journey from the browser.
            </p>
            <p>Inspect the steps and script before approving the test.</p>
          </div>
        )}
        <div className="film-screen">
          <header>
            <span className="film-dot" />
            {plan ? "Plan walkthrough" : "Checkout walkthrough"}{" "}
            <small>{plan ? "YOUR PLAN" : "EXAMPLE"}</small>
          </header>
          <div className="film-tabs">
            {frames.map(({ label, icon: Icon }, i) => (
              <button
                key={label}
                aria-pressed={i === scene}
                onClick={() => select(i)}
              >
                <Icon size={14} />
                {label}
              </button>
            ))}
          </div>
          <div className="film-clock" aria-hidden="true">
            {frames.map((item, i) => (
              <i key={item.label} data-complete={i < scene}>
                {i === scene && playing && visible && <b key={scene} />}
              </i>
            ))}
          </div>
          <div className={"film-frame frame-" + scene} key={scene}>
            <span>{frame.caption}</span>
            {frame.lines.map((line, i) => (
              <div
                className="film-line"
                key={i}
                style={{ "--delay": i * 110 + "ms" }}
              >
                <small>
                  {scene === 1 ? (
                    <i className="film-node" />
                  ) : scene === 2 ? (
                    String(i + 1).padStart(2, "0")
                  ) : (
                    "›"
                  )}
                </small>
                <code>
                  {scene === 2
                    ? line
                        .split(/('[^']*'|\bawait\b|\bexpect\b)/g)
                        .map((part, j) => (
                          <span
                            className={
                              part.startsWith("'")
                                ? "syntax-string"
                                : part === "await" || part === "expect"
                                  ? "syntax-key"
                                  : undefined
                            }
                            key={j}
                          >
                            {part}
                          </span>
                        ))
                    : line}
                </code>
              </div>
            ))}
          </div>
          <div className="film-controls">
            <span>
              {scene + 1} / {frames.length}
            </span>
            <button
              aria-label={playing ? "Pause walkthrough" : "Play walkthrough"}
              onClick={() => setPlaying(!playing)}
            >
              {playing ? <Pause size={14} /> : <Play size={14} />}
            </button>
            <button
              aria-label="Next scene"
              onClick={() => select((scene + 1) % frames.length)}
            >
              <ChevronRight size={16} />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
