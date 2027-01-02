import React, { useCallback, useEffect, useId, useRef } from 'react';
import Editor from 'react-simple-code-editor';
import Prism from 'prismjs/components/prism-core';
import 'prismjs/components/prism-clike';
import 'prismjs/components/prism-javascript';
import 'prismjs/components/prism-typescript';
import 'prismjs/components/prism-python';
import './CodeEditor.css';

export default function CodeEditor({ value, onChange, language, invalid = false }) {
  const inputId = useId();
  const container = useRef(null);
  // The editor forwards ARIA props to its wrapper rather than its textarea.
  useEffect(() => {
    const input = container.current.querySelector('textarea');
    input.setAttribute('aria-invalid', String(invalid));
    input.setAttribute('aria-label', 'Code to analyze');
  }, [invalid]);

  const highlight = useCallback((source) => {
    const grammar = Prism.languages[language];
    return grammar
      ? Prism.highlight(source, grammar, language)
      : Prism.util.encode(source);
  }, [language]);

  return (
    <div ref={container} className={`code-editor${invalid ? ' code-editor-invalid' : ''}`}>
      <label className="code-editor-label" htmlFor={inputId}>Code to analyze</label>
      <Editor
        value={value}
        onValueChange={onChange}
        highlight={highlight}
        padding={16}
        tabSize={language === 'python' ? 4 : 2}
        ignoreTabKey
        textareaId={inputId}
        placeholder="Paste your source code here..."
        className="code-editor-content"
        textareaClassName={`code-editor-input transition-interactive${invalid ? ' input-error' : ''}`}
      />
    </div>
  );
}
