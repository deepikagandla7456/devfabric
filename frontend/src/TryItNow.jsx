import React from 'react';
import './TryItNow.css';

export default function TryItNow() {
  return (
    <section className="try-cta" aria-labelledby="try-cta-title">
      <div className="try-cta-content">
        <p className="try-cta-eyebrow">Get started</p>
        <h2 id="try-cta-title">Put your code to work</h2>
        <p className="try-cta-description">
          Explore your code, find potential bugs, and generate test templates in DevFabric.
        </p>
        <ul className="try-cta-trust" aria-label="Getting started information">
          <li>No signup required</li>
          <li>Local analysis available</li>
        </ul>
      </div>
      <a className="try-cta-button transition-interactive interactive-link" href="#operations">Try it now <span aria-hidden="true">→</span></a>
    </section>
  );
}
