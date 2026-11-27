import React, { useState } from 'react';
import './App.css';

function App() {
  const [code, setCode] = useState("");
  const [query, setQuery] = useState("");
  const [response, setResponse] = useState(null);
  const [loading, setLoading] = useState(false);

  const handleAnalyze = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/ai/explain", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, query, context: "Demo project" })
      });
      const data = await res.json();
      setResponse(data);
    } catch (err) {
      console.error("Error:", err);
    }
    setLoading(false);
  };

  return (
    <div className="app">
      <header>
        <h1>DevFabric AI Platform</h1>
        <p>AI Developer Experience</p>
      </header>

      <main className="container">
        <section className="code-input">
          <h2>Code to Analyze</h2>
          <textarea
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="Paste your code here..."
            rows={10}
          />
        </section>

        <section className="query-input">
          <h2>What would you like AI to do?</h2>
          <select
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            defaultValue="explain"
          >
            <option value="explain">Explain this code</option>
            <option value="generate-tests">Generate test cases</option>
            <option value="debug">Find bugs</option>
          </select>
        </section>

        <button onClick={handleAnalyze} disabled={loading}>
          {loading ? "Analyzing..." : "Run AI"}
        </button>
      </main>

      {response && (
        <section className="response">
          <h2>AI Analysis</h2>
          <pre>{response.analysis}</pre>
          {response.suggestions.length > 0 && (
            <ul>
              {response.suggestions.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

export default App;