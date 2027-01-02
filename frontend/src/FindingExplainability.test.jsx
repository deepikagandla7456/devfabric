import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import FindingExplainability from './FindingExplainability';
import ResultsPanel from './ResultsPanel';

const sampleExplanation = {
  rule_id: 'python.bare-except',
  category: 'reliability',
  summary: 'A bare except clause catches BaseException subclasses.',
  reasoning: 'Bare except intercepts SystemExit and KeyboardInterrupt.',
  impact: 'Interrupts and bugs can be silently swallowed.',
  remediation: 'Catch a specific exception class such as ValueError.',
  confidence: 0.98,
  evidence: {
    line: 3,
    start_line: 2,
    end_line: 4,
    snippet: '  2 |     risky()\n> 3 | except:\n  4 |     pass',
    highlighted_line: 'except:',
    matched_pattern: 'except:',
  },
  references: ['https://peps.python.org/pep-0008/#programming-recommendations'],
};

test('renders collapsed toggle by default', () => {
  const html = renderToStaticMarkup(
    <FindingExplainability explanation={sampleExplanation} />
  );
  expect(html).toContain('Why was this flagged?');
  expect(html).toContain('aria-expanded="false"');
  expect(html).not.toContain('Bare except intercepts SystemExit');
});

test('renders full reasoning, evidence, confidence, and references when expanded', () => {
  const html = renderToStaticMarkup(
    <FindingExplainability explanation={sampleExplanation} defaultExpanded />
  );
  expect(html).toContain('Hide reasoning');
  expect(html).toContain('python.bare-except');
  expect(html).toContain('reliability');
  expect(html).toContain('Confidence: 98%');
  expect(html).toContain('Bare except intercepts SystemExit');
  expect(html).toContain('Interrupts and bugs can be silently swallowed.');
  expect(html).toContain('&gt; 3 | except:');
  expect(html).toContain('Catch a specific exception class');
  expect(html).toContain('https://peps.python.org/pep-0008/');
});

test('returns empty markup when explanation is absent', () => {
  const html = renderToStaticMarkup(<FindingExplainability explanation={null} />);
  expect(html).toBe('');
});

test('ResultsPanel renders explainability toggle for debug findings with explanation', () => {
  const html = renderToStaticMarkup(
    <ResultsPanel
      resultType="debug"
      response={{
        count: 1,
        details: [
          {
            severity: 'warning',
            line: 3,
            message: 'Bare except clause.',
            suggestion: 'Catch Exception.',
            explanation: sampleExplanation,
          },
        ],
      }}
    />
  );
  expect(html).toContain('Bare except clause.');
  expect(html).toContain('Why was this flagged?');
});
