import React, { useEffect, useRef, useState } from 'react';
import './MobileNavigation.css';

const LINKS = [
  { href: '#top', label: 'Home' },
  { href: '#operations', label: 'Choose operation' },
  { href: '#source-code', label: 'Source code' },
  { href: '#footer', label: 'Footer and resources' },
];

export default function MobileNavigation() {
  const [open, setOpen] = useState(false);
  const toggleRef = useRef(null);

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const desktop = window.matchMedia('(min-width: 768px)');
    const closeOnDesktop = () => {
      if (desktop.matches) setOpen(false);
    };
    desktop.addEventListener('change', closeOnDesktop);
    return () => desktop.removeEventListener('change', closeOnDesktop);
  }, []);

  const handleKeyDown = (event) => {
    if (event.key !== 'Escape' || !open) return;
    event.preventDefault();
    setOpen(false);
    toggleRef.current?.focus();
  };

  return (
    <div className="mobile-navigation" onKeyDown={handleKeyDown}>
      <div className="mobile-navigation-bar">
        <span>DevFabric</span>
        <button
          ref={toggleRef}
          type="button"
          className="mobile-navigation-toggle"
          aria-label={open ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={open}
          aria-controls="mobile-navigation-links"
          onClick={() => setOpen((current) => !current)}
        >
          <span className="hamburger-icon" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
          <span>Menu</span>
        </button>
      </div>
      <nav
        id="mobile-navigation-links"
        className={`mobile-navigation-links ${open ? 'is-open' : ''}`}
        aria-label="Mobile navigation"
        aria-hidden={!open}
      >
        <ul>
          {LINKS.map(({ href, label }) => (
            <li key={href}>
              <a href={href} tabIndex={open ? 0 : -1} onClick={() => setOpen(false)}>{label}</a>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}
