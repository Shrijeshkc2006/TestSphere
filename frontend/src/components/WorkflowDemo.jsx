import { useState, useEffect } from "react";
import {
  Play,
  Pause,
  ScanLine,
  ListChecks,
  MousePointer2,
  FileCheck2,
  Check,
  Globe2,
} from "lucide-react";

const stages = [
  {
    title: "Connect",
    icon: ScanLine,
    text: "Choose a URL or upload your application.",
    log: "navigate   /checkout",
    target: "main.checkout",
  },
  {
    title: "Plan",
    icon: ListChecks,
    text: "Review the actions and assertions proposed for your requirement.",
    log: "plan       verify checkout",
    target: "role=button",
  },
  {
    title: "Execute",
    icon: MousePointer2,
    text: "Playwright locates the control and performs the approved action.",
    log: "click      Place order",
    target: "button.place-order",
  },
  {
    title: "Verify",
    icon: FileCheck2,
    text: "Inspect the assertion, step log and captured evidence.",
    log: "assert     Order confirmed",
    target: "role=status",
  },
];
export default function WorkflowDemo() {
  const [step, setStep] = useState(0),
    [playing, setPlaying] = useState(false);
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      if (step === 3) setPlaying(false);
      else setStep(step + 1);
    }, 1700);
    return () => clearTimeout(timer);
  }, [playing, step]);
  return (
    <div className="demo-layout">
      <div className="demo-steps">
        {stages.map(({ title, text, icon: Icon }, i) => (
          <button
            key={title}
            aria-pressed={i === step}
            onClick={() => {
              setStep(i);
              setPlaying(false);
            }}
          >
            <Icon size={20} />
            <span>
              <strong>{title}</strong>
              <small>{text}</small>
            </span>
          </button>
        ))}
      </div>
      <div className="demo-device">
        <div className="device-title">
          <span>
            <Globe2 size={15} /> checkout.example
          </span>
          <b>SIMULATION</b>
        </div>
        <div className="sample-browser">
          <small>EXAMPLE STOREFRONT</small>
          <h3>{step === 3 ? "Order confirmed" : "Review order"}</h3>
          <div className="sample-line">
            <span>Developer notebook</span>
            <strong>$24.00</strong>
          </div>
          <div className={"sample-action phase-" + step}>
            {step === 3 ? (
              <>
                <Check size={16} /> Confirmation received
              </>
            ) : (
              "Place order"
            )}
          </div>
          <code>{stages[step].target}</code>
        </div>
        <div className="demo-console">
          <span>PLAYWRIGHT / TRACE</span>
          {stages.slice(0, step + 1).map((s) => (
            <div key={s.title}>› {s.log}</div>
          ))}
        </div>
        <button
          className="play-demo"
          onClick={() => {
            if (!playing && step === 3) setStep(0);
            setPlaying(!playing);
          }}
        >
          {playing ? <Pause size={15} /> : <Play size={15} />}{" "}
          {playing
            ? "Pause simulation"
            : step === 3
              ? "Replay simulation"
              : "Play simulation"}
        </button>
      </div>
    </div>
  );
}
