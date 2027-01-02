import '@testing-library/jest-dom';
import { fireEvent, render, screen } from '@testing-library/react';
import ThemeToggle from './ThemeToggle';

describe('ThemeToggle', () => {
  beforeEach(() => {
    window.localStorage.clear();
    delete document.documentElement.dataset.theme;
    window.matchMedia = jest.fn().mockReturnValue({ matches: false });
  });

  test('toggles the theme and persists the selection', () => {
    render(<ThemeToggle />);

    fireEvent.click(screen.getByRole('button', { name: /switch to light theme/i }));

    expect(document.documentElement.dataset.theme).toBe('light');
    expect(window.localStorage.getItem('devfabric-theme')).toBe('light');
    expect(screen.getByRole('button', { name: /switch to dark theme/i })).toBeInTheDocument();
  });
});
