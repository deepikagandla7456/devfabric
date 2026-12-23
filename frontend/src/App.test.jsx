import '@testing-library/jest-dom';
import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import App from './App';

describe('Editor character and line count indicator', () => {
  test('displays live line and character counts and warns near or over limit', () => {
    render(<App />);

    const codeInput = screen.getByLabelText(/Code to analyze/i);
    const initialLines = codeInput.value.split(/\r?\n/).length;
    const initialChars = codeInput.value.length;

    expect(
      screen.getByText(`${initialLines} lines · ${initialChars} / 50,000 characters`)
    ).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: '' } });
    expect(screen.getByText('0 lines · 0 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'print("hi")' } });
    expect(screen.getByText('1 line · 11 / 50,000 characters')).toBeInTheDocument();

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(45000) } });
    expect(screen.getByText('1 line · 45,000 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Approaching 50,000 character limit');

    fireEvent.change(codeInput, { target: { value: 'a'.repeat(50001) } });
    expect(screen.getByText('1 line · 50,001 / 50,000 characters')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Exceeds 50,000 character limit');
    expect(codeInput).toHaveClass('input-error');
  });
});
