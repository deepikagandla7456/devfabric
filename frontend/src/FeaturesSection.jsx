import React, { useEffect, useRef } from 'react';
import './FeaturesSection.css';

const FEATURES = [
  {
    id: 'explain',
    title: 'Code Explanation',
    description: 'Explore code structure and get suggestions for improving readability.',
    icon: <><path d="m8 7-5 5 5 5M16 7l5 5-5 5M14 4l-4 16" /></>,
  },
  {
    id: 'debug',
    title: 'Bug Detection',
    description: 'Spot common pitfalls and review actionable debugging suggestions.',
    icon: <><path d="M8 9h8v7a4 4 0 0 1-8 0V9ZM9 9V7a3 3 0 0 1 6 0v2M5 10l3 2m-3 4h3m-2 5 3-3m10-8-3 2m3 4h-3m2 5-3-3M10 4 8 2m6 2 2-2" /></>,
  },
  {
    id: 'generate-tests',
    title: 'Test Generation',
    description: 'Create test starting points for the code paths and edge cases you want to cover.',
    icon: <><path d="M9 3h6m-5 0v7L5 19a1.5 1.5 0 0 0 1.3 2h11.4a1.5 1.5 0 0 0 1.3-2l-5-9V3M8 15h8" /></>,
  },
];

export default function FeaturesSection({ onSelect }) {
  const gridRef = useRef(null);

  useEffect(() => {
    const grid = gridRef.current;
    if (!grid || !('IntersectionObserver' in window) ||
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined;

    const cards = [...grid.querySelectorAll('.feature-card')];
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.15 });

    grid.dataset.reveal = 'ready';
    cards.forEach((card) => observer.observe(card));
    return () => {
      observer.disconnect();
      delete grid.dataset.reveal;
      cards.forEach((card) => card.classList.remove('is-visible'));
    };
  }, []);

  return (
    <section className="features-section" aria-labelledby="features-heading">
      <div className="features-heading">
        <h2 id="features-heading">Explore Features</h2>
        <p>Choose a tool to start working with your code.</p>
      </div>
      <ul className="features-grid" ref={gridRef}>
        {FEATURES.map((feature) => (
          <li className="feature-card" key={feature.id}>
            <button
              type="button"
              className="feature-action transition-interactive"
              onClick={() => onSelect(feature.id)}
              aria-label={`Open ${feature.title}`}
              aria-describedby={`feature-description-${feature.id}`}
            >
              <span className="feature-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                  {feature.icon}
                </svg>
              </span>
              <span className="feature-title">{feature.title}</span>
              <span className="feature-description" id={`feature-description-${feature.id}`}>{feature.description}</span>
              <span className="feature-link" aria-hidden="true">Open tool →</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
