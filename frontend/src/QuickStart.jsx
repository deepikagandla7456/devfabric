import React, { useEffect, useRef, useState } from 'react';
import './QuickStart.css';

const STORAGE_KEY = 'devfabric.quick-start.dismissed';
const STEPS = [
  { title: 'Explain Code', description: 'Paste a snippet and choose Explain Code to explore its structure and logic.' },
  { title: 'Generate Tests', description: 'Create test templates for your code, including useful edge cases.' },
  { title: 'Find Bugs', description: 'Scan a snippet for potential bugs and review the suggested fixes.' },
];

function shouldShowQuickStart() {
  try {
    return localStorage.getItem(STORAGE_KEY) !== 'true';
  } catch {
    return true;
  }
}

export default function QuickStart() {
  const [open, setOpen] = useState(shouldShowQuickStart);
  const [step, setStep] = useState(0);
  const dialog = useRef(null);
  const heading = useRef(null);
  const trigger = useRef(null);

  useEffect(() => {
    const element = dialog.current;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  useEffect(() => {
    if (open) heading.current?.focus();
  }, [open, step]);

  const dismiss = () => {
    try {
      localStorage.setItem(STORAGE_KEY, 'true');
    } catch {
      // The walkthrough still works when browser storage is unavailable.
    }
    setOpen(false);
    dialog.current?.close();
    trigger.current?.focus();
  };

  const reopen = () => {
    setStep(0);
    setOpen(true);
  };

  return (
    <>
      <button ref={trigger} type="button" className="quick-start-trigger transition-interactive" onClick={reopen}>
        Quick Start
      </button>
      <dialog
        ref={dialog}
        className="quick-start-dialog"
        aria-labelledby="quick-start-title"
        aria-describedby="quick-start-description"
        onCancel={(event) => { event.preventDefault(); dismiss(); }}
      >
        <p className="quick-start-progress">Quick Start · Step {step + 1} of {STEPS.length}</p>
        <h2 id="quick-start-title" ref={heading} tabIndex={-1}>{STEPS[step].title}</h2>
        <p id="quick-start-description">{STEPS[step].description}</p>
        <div className="quick-start-actions">
          <button className="transition-interactive" type="button" onClick={dismiss}>Skip</button>
          <div>
            {step > 0 && <button className="transition-interactive" type="button" onClick={() => setStep(step - 1)}>Back</button>}
            <button
              type="button"
              className="quick-start-next transition-interactive"
              onClick={() => step === STEPS.length - 1 ? dismiss() : setStep(step + 1)}
            >
              {step === STEPS.length - 1 ? 'Finish' : 'Next'}
            </button>
          </div>
        </div>
      </dialog>
    </>
  );
}
