import { useState } from "react";
import { ArrowRight, Check, Globe, MousePointer2, RotateCcw } from "lucide-react";

const steps = [
  { label: "Open checkout", command: "await page.goto('/checkout')" },
  { label: "Place order", command: "await page.getByRole('button', { name: 'Place order' }).click()" },
  { label: "Verify confirmation", command: "await expect(page.getByRole('status')).toHaveText('Order confirmed')" },
];

export default function BrowserSimulation() {
  const [completed, setCompleted] = useState(0);
  const current = steps[completed];

  return (
    <div className="browser-simulation">
      <div className="sim-browser">
        <div className="sim-address"><Globe size={14} /> {completed ? "store.example/checkout" : "store.example"}</div>
        <div className="sim-viewport">
          <p>Example storefront</p>
          <h3>{completed < 1 ? "Shopping cart" : completed === 1 ? "Checkout" : "Order confirmed"}</h3>
          {completed < 2 ? (
            <>
              <div className="sim-product"><span>Studio notebook</span><strong>$24.00</strong></div>
              <button type="button" className="sim-target" onClick={() => setCompleted(completed + 1)}>
                {completed ? "Place order" : "Open checkout"} <MousePointer2 size={14} />
              </button>
            </>
          ) : <p className="sim-confirmation"><Check size={16} /> Confirmation received</p>}
        </div>
      </div>
      <div className="sim-notes">
        <ol aria-label="Example test steps">
          {steps.map(({ label }, index) => (
            <li key={label} aria-current={index === completed ? "step" : undefined}>
              {index < completed ? <Check size={15} /> : <span>{index + 1}</span>}{label}
            </li>
          ))}
        </ol>
        <div className="sim-command" aria-live="polite">
          {current ? <code>{current.command}</code> : <span>3 of 3 example steps passed</span>}
        </div>
        <div className="sim-actions">
          {current && <button type="button" className="btn btn-secondary" onClick={() => setCompleted(completed + 1)}>
            {current.label} <ArrowRight size={14} />
          </button>}
          {completed > 0 && <button type="button" className="btn btn-ghost" onClick={() => setCompleted(0)}>
            <RotateCcw size={14} /> Reset
          </button>}
        </div>
      </div>
    </div>
  );
}
