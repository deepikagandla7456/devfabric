<div align="center">

# DevFabric

### Understand code. Find potential issues. Create test starting points.

An open-source developer experience platform for working with code more clearly.

[GitHub repository](https://github.com/deepikagandla7456/devfabric) ·
[Issues and ideas](https://github.com/deepikagandla7456/devfabric/issues) ·
[Contribute](CONTRIBUTING.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Backend: FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688.svg)](app.py)
[![Frontend: React](https://img.shields.io/badge/Frontend-React%2018-61dafb.svg)](frontend/)

</div>

> DevFabric provides code-analysis suggestions and test snippets, not guaranteed-correct answers. Review results before relying on them.

> **Program update:** DevFabric has been selected for [Social Winter of Code (SWoC)](https://www.swoc.in/). 

---

## About DevFabric

DevFabric brings code explanation, potential bug detection, and test generation into one web application. The project has a React frontend and a Python/FastAPI backend, with Rust CLI and server scaffolding for future development.

The built-in analyzer uses local code inspection and heuristics. An optional OpenAI-compatible provider can be configured for LLM responses.

## Why DevFabric?

Many AI developer tools require paid subscriptions, mandatory cloud accounts, or third-party API keys before you can even run your first analysis. DevFabric is designed to give developers an immediate, transparent, and self-hostable alternative:

- **Works without an API key:** Run code explanations, potential bug detection, and test-snippet generation out of the box using the built-in local heuristic analyzer—no paid subscription or LLM key required.
- **Local-first & privacy-friendly:** By default, analysis runs locally on your own backend, keeping your code off external servers unless you explicitly opt in to an external LLM provider.
- **Optional, vendor-neutral AI:** Need LLM-backed responses? Configure any OpenAI-compatible endpoint (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL`) on the backend without being locked into a single vendor.
- **Unified multi-tool workspace:** Combines **Explain Code**, **Find Bugs**, and **Generate Tests** for Python, JavaScript, and TypeScript in one clean dashboard instead of splitting workflows across separate tools.
- **Open-source & easy to self-host:** Licensed under the [MIT License](LICENSE) with a lightweight FastAPI + React stack (`python dev.py --run` locally or one-click import with [`vercel.json`](vercel.json)), so you can inspect, customize, and extend every part of the platform.

| Feature | DevFabric | Typical Cloud-Only AI Tools |
| --- | --- | --- |
| **Works without an API key** | Yes (built-in local analyzer) | Usually no |
| **Local / private by default** | Yes (code stays local unless LLM is configured) | No (code sent to external servers) |
| **Provider flexibility** | Any OpenAI-compatible API (optional) | Often locked to one vendor |
| **Open-source & self-hostable** | Yes (MIT License) | Often proprietary or hosted-only |
| **Setup complexity** | Single command (`python dev.py --run`) | Account, billing, and key setup |

## What DevFabric aims to do

- Help developers understand unfamiliar code and its structure.
- Highlight selected syntax problems, common pitfalls, and anti-patterns.
- Generate test snippets that developers can review and adapt.
- Make these tools straightforward to run, test, and improve collaboratively.
- Explore optional LLM integrations while keeping their configuration clear.

## How it works

1. Choose **Explain Code**, **Find Bugs**, or **Generate Tests** in the dashboard.
2. Select Python, JavaScript, or TypeScript, then enter code or load a sample.
3. The frontend sends the request to the FastAPI backend.
4. Review, copy, and verify the returned analysis or test suggestions.

## Current capabilities

- A React dashboard connected to the backend's explain, debug, and test-generation endpoints.
- Parser-backed JavaScript/TypeScript analysis that ignores strings, comments, and regex literals.
- Bounded multi-file project analysis that attributes every finding to its file and resolves cross-file references.
- Local analysis that works without an LLM API key.
- Optional OpenAI-compatible chat completions integration.
- Backend tests and a GitHub Actions workflow for backend checks and frontend builds.
- Early Rust CLI and server scaffolding; these are not yet part of the main application workflow.

### Local analyzer coverage by language

DevFabric supports local analysis for Python, JavaScript, and TypeScript. The detection methods and limitations differ by language.

| Language | How local analysis works | Example findings | Limitations |
| --- | --- | --- | --- |
| Python | Uses Python's built-in AST parser for syntax inspection and selected static analyzer rules. | Syntax errors, bare or silent `except` blocks, mutable default arguments, `eval`/`exec`, and comparisons with `None`. | Does not execute code or prove runtime correctness. AST-based rules may not run when the submitted code has a syntax error. |
| JavaScript | Uses a lightweight tokenizer and structure scanner, together with selected pattern-based rules. | Function and class structure, loose equality, `console.log`, and potentially unsafe `eval` calls. | The scanner covers common syntax but is not a complete JavaScript compiler or runtime analyzer. Some pattern-based checks may produce false positives. |
| TypeScript | Uses tree-sitter parsing for TypeScript/TSX structure and selected rule-based checks. | TypeScript declarations, parser errors, loose equality, `console.log`, and `eval` usage. | Parsing does not provide full TypeScript type checking or runtime behavior analysis. |

**How to interpret results:** Findings are suggestions for developer review, not guarantees that code is correct or incorrect. Different languages and rules offer different levels of coverage. Missing findings do not mean that the code is bug-free.

For details on local analyzer rules, see the [Analyzer Rule Registry Guide](docs/analyzer-rules.md).

## Contributor opportunities

Contributors can help improve frontend error handling, backend behavior and tests, analysis quality, optional provider integrations, Rust tooling, and project documentation.

See the [good first issue guide](.github/GOOD_FIRST_ISSUE.md) and [open issues](https://github.com/deepikagandla7456/devfabric/issues) for ways to get started.

The [brand guidelines](docs/brand.md) describe the SVG mark and its light and dark variants.

### Issue levels

Official issue-level labels and criteria have not been announced for the repository yet. **Level guidance is coming soon.** Until then, use each issue's description to understand its scope and ask for clarification if needed.

## Get involved

1. Read the [contribution guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md).
2. Browse open issues and choose a task that matches your interests.
3. Comment on the issue and wait for maintainer assignment before starting work.
4. Make a focused change, run the relevant checks, and open a pull request that links the issue.

For setup instructions, branch workflow, and pull request expectations, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Getting started

Follow these steps to run DevFabric locally.

### Prerequisites

- [Python](https://www.python.org/) 3.10 or newer
- [Node.js](https://nodejs.org/) 18 or newer and npm
- [Git](https://git-scm.com/)

### 1. Clone the repository

```bash
git clone https://github.com/deepikagandla7456/devfabric.git
cd devfabric
```

### 2. Install dependencies

From the repository root, install the Python and frontend dependencies:

```bash
pip install -r requirements.txt
cd frontend
npm install
cd ..
```

TypeScript analysis is backed by `tree-sitter` and `tree-sitter-typescript` (installed via `requirements.txt` using prebuilt Python wheels), so the backend does not require a Node.js runtime or `tsc` binary.

### 3. Configure optional environment variables

DevFabric runs without an LLM API key using its built-in analyzer. If you want to configure an OpenAI-compatible provider, create `.env` from `.env.example`:

```bash
cp .env.example .env
```

On Windows PowerShell, use:

```powershell
Copy-Item .env.example .env
```

Then add your provider key and settings to `.env`. Keep the key on the backend; do not put it in frontend variables or commit `.env`.

### 4. Start the app

Start the frontend and backend together with one command from the repository root:

```bash
python dev.py --run
```

Open `http://localhost:3000` to use DevFabric. The API runs at `http://127.0.0.1:8000`, and its interactive documentation is at `http://127.0.0.1:8000/docs`. Press **Ctrl+C** in the terminal to stop both services.

## Installing the Rust CLI (Prebuilt Binaries)

Versioned prebuilt binaries for `devfabric-cli` are published on [GitHub Releases](https://github.com/deepikagandla7456/devfabric/releases) when a release tag (`v<version>`) matching `devfabric-cli/Cargo.toml` is pushed.

### Supported targets

| OS | Architecture | Target triple | Archive |
| --- | --- | --- | --- |
| Linux | x86_64 | `x86_64-unknown-linux-gnu` | `devfabric-cli-v<version>-x86_64-unknown-linux-gnu.tar.gz` |
| Linux | ARM64 | `aarch64-unknown-linux-gnu` | `devfabric-cli-v<version>-aarch64-unknown-linux-gnu.tar.gz` |
| macOS | Intel (x86_64) | `x86_64-apple-darwin` | `devfabric-cli-v<version>-x86_64-apple-darwin.tar.gz` |
| macOS | Apple Silicon (ARM64) | `aarch64-apple-darwin` | `devfabric-cli-v<version>-aarch64-apple-darwin.tar.gz` |
| Windows | x86_64 | `x86_64-pc-windows-msvc` | `devfabric-cli-v<version>-x86_64-pc-windows-msvc.zip` |

### Download, verify checksums, and install

Download the archive for your platform along with `SHA256SUMS.txt` from the release page, then verify the archive's SHA-256 checksum before extracting it.

**Linux:**

```bash
sha256sum -c --ignore-missing SHA256SUMS.txt
tar -xzf devfabric-cli-v<version>-<target>.tar.gz
./devfabric-cli-v<version>-<target>/devfabric-cli --version
```

**macOS:**

```bash
shasum -a 256 -c --ignore-missing SHA256SUMS.txt
tar -xzf devfabric-cli-v<version>-<target>.tar.gz
./devfabric-cli-v<version>-<target>/devfabric-cli --version
```

**Windows (PowerShell):**

```powershell
$archive = "devfabric-cli-v<version>-x86_64-pc-windows-msvc.zip"
$expected = (Select-String -Path SHA256SUMS.txt -Pattern ([regex]::Escape($archive))).Line.Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries)[0].ToUpper()
$actual = (Get-FileHash -Path $archive -Algorithm SHA256).Hash.ToUpper()
if ($actual -ne $expected) { throw "Checksum mismatch: expected $expected, got $actual" }
Expand-Archive -Path $archive -DestinationPath .
.\devfabric-cli-v<version>-x86_64-pc-windows-msvc\devfabric-cli.exe --version
```
### Run the backend and frontend separately

After installing the dependencies described above, you can run each
service independently for development and debugging.

**Terminal 1 — FastAPI backend**

From the repository root, activate your Python virtual environment
if you created one, then run:

```bash
python -m uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`.
Interactive API documentation is available at
`http://127.0.0.1:8000/docs`.

**Terminal 2 — React frontend**

From the repository root:

```bash
cd frontend
npm start
```

Open `http://localhost:3000` in your browser.
If port 3000 is occupied, use the alternative port displayed by the frontend terminal, including for the proxy health check.

#### How the frontend connects to the backend

The React application uses relative `/api` request paths.
The development server forwards these requests to
`http://127.0.0.1:8000` using the `proxy` setting in
`frontend/package.json`.

If you change the backend host or port, update the development proxy
to match and restart the frontend server.

The Uvicorn command above uses explicit host and port arguments.
The `DEVFABRIC_API_HOST` and `DEVFABRIC_API_PORT` settings apply
when starting the backend directly with `python app.py`.

Keep optional provider credentials in the backend `.env` file.
For direct cross-origin browser requests, ensure `CORS_ORIGINS`
allows the requesting frontend origin.

#### Verify the connection

With both services running, check the API directly and through
the frontend development proxy:

```bash
curl -fsS http://127.0.0.1:8000/api/health
curl -fsS -H 'Accept: application/json' http://localhost:3000/api/health
```

Both requests should return the backend health response as JSON.

Press **Ctrl+C** in each terminal to stop its service independently.

## API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Service information and endpoint list |
| `GET` | `/api/health` | Health and version information |
| `GET` | `/api/ai/capabilities` | Supported languages, operations, and test frameworks |
| `POST` | `/api/ai/explain` | Explain code and return quality suggestions |
| `POST` | `/api/ai/explain/stream` | Stream explanation text as server-sent events |
| `POST` | `/api/ai/debug` | Report selected potential issues |
| `POST` | `/api/ai/custom-rules` | Check code with your own rules, written in JSON ([guide](docs/custom-rules.md)) |
| `POST` | `/api/ai/refactor` | Suggest refactorings and optionally return rewritten code |
| `POST` | `/api/ai/generate-tests` | Generate test snippets |
| `POST` | `/api/ai/docstring` | Generate Python docstrings and JSDoc comments |

The API accepts Python, JavaScript, and TypeScript code. See `/docs` for request and response schemas.

The refactoring endpoint returns local suggestions without an API key.
When a configured LLM provider returns a valid response, it also includes
`refactored_code`. Otherwise, this field is `null`. Review generated code
before applying it.
### Generate documentation

Send source code to `POST /api/ai/docstring` with the `code`,
`language`, and optional `style` fields.

| Language | Supported styles | Default |
| --- | --- | --- |
| Python | `google`, `numpy` | `google` |
| JavaScript | `jsdoc` | `jsdoc` |
| TypeScript | `jsdoc` | `jsdoc` |

The local generator extracts function and class signatures and creates
editable documentation templates. An optional LLM provider can supply
more descriptive documentation. If the provider fails, the endpoint
returns the local templates.

JavaScript and TypeScript extraction supports common declarations and
may not recognize complex signatures or destructured parameters.
| `POST` | `/api/jobs/analyze` | Submit an asynchronous background analysis job (`202`) |
| `GET` | `/api/jobs` | List tracked background jobs and resource bounds |
| `GET` | `/api/jobs/{job_id}` | Retrieve job progress, status, and terminal result or error |
| `DELETE` | `/api/jobs/{job_id}` | Cancel a queued job or delete a tracked job record |
| `POST` | `/api/ai/compliance` | Check files against OWASP Top 10, PCI DSS and your own policy ([guide](docs/compliance.md)) |
| `POST` | `/api/ai/analyze-project` | Analyze related files together, attributing findings per file |

The API accepts Python, JavaScript, and TypeScript code. See `/docs` for request and response schemas.

Enable **Stream explanations** in the dashboard to receive provider output progressively. The streaming endpoint accepts the same request as `/api/ai/explain` and emits `delta` events with a `text` field, followed by a `result` event containing the full JSON response. Closing the request cancels the provider connection. If the provider is unavailable or its stream ends early, the final result replaces any partial text with the local analysis. The regular JSON endpoint remains available.

### Configurable local analysis rules

`/api/ai/explain` and `/api/ai/debug` accept an optional `disabled_rules` list of rule identifiers to opt out of specific local analyzer checks while keeping all rules enabled by default. Passing an unknown rule identifier returns a `422` validation error.

Supported rule identifiers:
- `bare-except`: Bare `except:` clauses in Python
- `silent-except`: `except` blocks that silently ignore errors with `pass`
- `mutable-default`: Mutable default arguments (`list`, `dict`, `set`) in Python functions
- `eval-exec`: `eval()` and `exec()` calls
- `print-call`: `print()` calls in Python when `logging` is not used
- `none-comparison`: `== None` and `!= None` comparisons in Python
- `loose-equality`: Loose equality (`==`) in JavaScript/TypeScript
- `console-log`: `console.log()` calls in JavaScript/TypeScript
- `missing-type-hints`: Missing type hints in Python functions
- `missing-docstrings`: Missing docstrings in Python functions and classes
- `long-function`: Python functions longer than 30 lines
- `missing-error-handling`: Missing `try`/`except` or `try`/`catch` error handling
- `var-declaration`: Use of `var` instead of `const` or `let` in JavaScript/TypeScript

### Try the API with curl

Start the backend with `python -m uvicorn app:app --reload`.
These examples work without provider credentials using the built-in analyzer.

**Health check**

~~~bash
curl http://127.0.0.1:8000/api/health
~~~

**Explain code**

~~~bash
curl -X POST http://127.0.0.1:8000/api/ai/explain -H "Content-Type: application/json" -d '{"code":"def add(a, b): return a + b","query":"explain","language":"python"}'
~~~

**Debug code**

~~~bash
curl -X POST http://127.0.0.1:8000/api/ai/debug -H "Content-Type: application/json" -d '{"code":"def divide(a, b): return a / b","query":"find potential bugs","language":"python"}'
~~~

**Generate tests**

~~~bash
curl -X POST http://127.0.0.1:8000/api/ai/generate-tests -H "Content-Type: application/json" -d '{"code":"def add(a, b): return a + b","language":"python","framework":"pytest"}'
~~~

**Analyze a project**

~~~bash
curl -X POST http://127.0.0.1:8000/api/ai/analyze-project -H "Content-Type: application/json" -d '{"files":[{"path":"src/util.js","content":"export const value = 1;\n"},{"path":"src/main.js","content":"import { value } from \"./util.js\";\nconsole.log(value);\n"}]}'
~~~

Paths must be project-relative: absolute paths and `..` segments are rejected, and backslashes are normalized to `/`. Each request is limited to a bounded number of files and total size.

Do not include API keys or other secrets in request payloads.

### Reporting an API problem

In your browser's developer tools, open **Network**, select the failed request, and copy `X-Request-ID` from **Response Headers**. Include it with the HTTP method, endpoint, and status in your bug report so maintainers can find the matching server log. Each request gets a fresh random UUID, including retries. Leave out source code, request bodies, and credentials.

## Test-generation response

This request to `POST /api/ai/generate-tests`:

```json
{
  "code": "def add(a, b):\n    return a + b\n",
  "language": "python",
  "framework": "pytest"
}
```

returns the following from the local analyzer (no LLM provider configured):

```json
{
  "tests": [
    "def test_add_happy_path():\n    # Arrange\n    # TODO: Replace placeholder inputs (a=None, b=None)\n    # Act\n    # result = add(a, b)\n    # Assert\n    assert True  # TODO: assert expected result\n\ndef test_add_edge_case():\n    # TODO: Verify behavior on empty, boundary, or invalid inputs\n    assert True"
  ],
  "count": 1,
  "language": "python",
  "framework": "pytest",
  "metadata": {
    "provider": "local-analyzer",
    "code_length": 32
  }
}
```

| Field | Meaning |
| --- | --- |
| `tests` | List of text snippets. |
| `count` | Length of `tests`, not the number of test functions or cases. Above, one snippet holds two test functions. |
| `language` | The requested language in lowercase: `python` (default), `javascript` or `typescript`. Other values get a `422` error. |
| `framework` | The framework in lowercase. Python accepts `pytest` (default) and `unittest`; JavaScript and TypeScript accept `jest` (default), `vitest` and `mocha`. Other values get a `422` error. The choice does not change the local template: Python ones are always pytest-style, and JavaScript and TypeScript ones use Jest-style `describe`/`it`. |
| `metadata.provider` | `local-analyzer` or `openai-compatible`. |
| `metadata.model` | Configured model name. Present only with `openai-compatible`. |
| `metadata.provider_error` | Error text from a failed provider call. Present only when the request fell back to `local-analyzer`. |
| `metadata.code_length` | Number of characters in the submitted code. |

How many snippets you get depends on who generated them:

- **Local, Python:** one per top-level function or class. Methods do not get their own snippets.
- **Local, JavaScript and TypeScript:** one per `function name` or `const name = (...)` match outside classes, plus one per public class method, up to six in total.
- **Local, nothing to generate:** if no match is found or Python code has a syntax error, `tests` holds an explanatory comment and `count` is `1`.
- **LLM provider:** the whole reply is a single string, so `count` is `1` even if it contains several tests.

### Review snippets before running them

Locally generated snippets are templates, not guaranteed runnable tests. The example above does not import `add`, its call is commented out, and `assert True` passes without checking anything. Add imports, real inputs, the call and meaningful assertions. Templates for `async` functions also need async test support such as `pytest-asyncio`. Review LLM output too before running it.

## Optional backend environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEVFABRIC_API_HOST` | `127.0.0.1` | Host for direct backend startup |
| `DEVFABRIC_API_PORT` | `8000` | Port for direct backend startup |
| `DEVFABRIC_MAX_CODE_LENGTH` | `50000` | Maximum source characters accepted by explain, debug and generate-tests (inclusive). Set a positive decimal integer and restart the API. Invalid values stop startup. |
| `DEVFABRIC_DEBUG` | `False` | Enables reload in the direct-run configuration |
| `CORS_ORIGINS` | `*` | Comma-separated allowed browser origins |
| `DEVFABRIC_PROVIDER` | `openai-compatible` | Registered model provider adapter name |
| `OPENAI_API_KEY` | *(unset)* | Optional key for an OpenAI-compatible provider |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Provider API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name sent to the provider |
| `OPENAI_TIMEOUT` | `20.0` | Request timeout in seconds for provider calls |
| `DEVFABRIC_RATE_LIMIT_ENABLED` | `true` | Enables sliding-window rate limits on `/api/ai/*` endpoints |
| `DEVFABRIC_RATE_LIMIT_REQUESTS` | `60` | Maximum requests allowed per client within each window |
| `DEVFABRIC_RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding-window duration in seconds |
| `DEVFABRIC_RATE_LIMIT_TRUST_PROXY` | `false` | Trust `X-Forwarded-For` / `X-Real-IP` when behind a reverse proxy |
| `DEVFABRIC_RATE_LIMIT_UNKNOWN_CLIENT_POLICY` | `shared` | Policy for clients without a stable IP (`shared`, `allow`, or `reject`) |
| `OPENAI_API_KEY` | *(unset)* | Optional key for an OpenAI-compatible provider |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Provider API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name sent to the provider |
| `DEVFABRIC_API_KEYS` | *(unset)* | Optional comma-separated API keys to protect `/api/ai/*` and `/api/jobs*` endpoints |
| `DEVFABRIC_API_KEY` | *(unset)* | Optional single API key fallback (merged with `DEVFABRIC_API_KEYS`) |
| `DEVFABRIC_API_URL` | `http://127.0.0.1:8000` | Backend URL used by the Rust CLI prototype |
| `DEVFABRIC_JOB_STORE` | `sqlite` | Background job store backend (`sqlite` or `memory`) |
| `DEVFABRIC_JOB_STORE_PATH` | *(system temp dir)* | Custom SQLite path for background job persistence |
| `DEVFABRIC_JOB_TTL_SECONDS` | `3600` | Job expiration time in seconds (`410 Gone` once expired) |
| `DEVFABRIC_MAX_JOBS` | `200` | Maximum stored jobs before evicting terminal/rejecting (`429`) |
| `DEVFABRIC_JOB_WORKERS` | `2` | Bounded worker thread pool size for background jobs |
| `DEVFABRIC_JOB_TIMEOUT_SECONDS` | `60` | Per-job execution timeout before transitioning to `failed` |
| `DEVFABRIC_JOB_EXECUTION_MODE` | `auto` | `auto` (`background` locally, `inline` on Vercel), `background`, or `inline` |

Do not commit `.env` files or credentials.

### Supporting additional model providers

Model provider integration is isolated behind the `ModelProvider` adapter interface in [`backend/providers.py`](backend/providers.py):

- **OpenAI-compatible services** (such as OpenRouter, Groq, Together, or local Ollama/vLLM servers): set `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_API_KEY` in `.env` without modifying application code.
- **Custom provider APIs**: subclass `ModelProvider` (implementing `is_configured`, `model_name`, `build_request`, `parse_response`, and `complete`), register it via `register_provider("<name>", YourProvider)`, and select it with `DEVFABRIC_PROVIDER=<name>`.
## Authentication for shared deployments

By default, `DEVFABRIC_API_KEYS` is unset and DevFabric runs in **public mode** so local development requires no credentials.

When deploying DevFabric beyond a trusted local environment, set `DEVFABRIC_API_KEYS` to one or more comma-separated secret tokens (for example, `DEVFABRIC_API_KEYS=token-primary,token-next` for key rotation):

- **Credential storage:** Configure keys only in backend environment variables (or your hosting provider's secret store). Never embed API keys in frontend build variables or commit `.env`.
- **Protected vs. public endpoints:** `GET /` and `GET /api/health` remain public and expose `"auth_required": true | false`. All analysis endpoints (`POST /api/ai/explain`, `POST /api/ai/generate-tests`, `POST /api/ai/debug`) require authentication when keys are configured.
- **Request validation:** Clients may pass a configured token using either `Authorization: Bearer <token>` or `X-API-Key: <token>`. The web UI automatically prompts for an API key when `auth_required` is `true` and stores it in `sessionStorage` for the active browser tab.
- **Failure responses:** Missing, malformed, or invalid credentials return `401 Unauthorized` with a `WWW-Authenticate: Bearer` header and a JSON `detail` message.

## Important notes
    ## Provider failure categories

If a configured provider fails, `/api/ai/explain` and `/api/ai/generate-tests` still return `200` with the local analyzer's result. `metadata.provider` is `local-analyzer`, and two extra fields describe the failure (`/api/ai/explain/stream` sends them in its final `result` event):

```json
{
  "provider": "local-analyzer",
  "provider_error": "Provider rejected the credentials. (HTTP 401)",
  "provider_error_category": "authentication"
}
```

Branch on `provider_error_category`. `provider_error` is a human-readable message whose wording may change; it never includes raw exception text, headers, URLs, or provider response bodies.

| Category | Meaning |
| --- | --- |
| `timeout` | The request exceeded the time limit |
| `authentication` | The provider answered `401` or `403` |
| `rate_limit` | The provider answered `429` |
| `http_error` | Any other non-success HTTP status |
| `connection` | Network, DNS, TLS, proxy, or protocol failure |
| `configuration` | The base URL or API key cannot be used to build a request |
| `invalid_response` | The response was not valid JSON, had an unexpected shape, or had empty content |
| `unknown` | Any other failure while calling the provider |

Neither field is present when the provider succeeds or no `OPENAI_API_KEY` is set. `/api/ai/debug` always uses the local analyzer.

- Locally generated analysis is heuristic and may miss issues or produce suggestions that do not fit your code.
- Generated tests are starting points and should be checked and run before use.
- If an LLM provider is configured, submitted code may be sent to that provider. Do not submit secrets or code you are not authorized to share.
- Optional AI output is not proof that code is correct, secure, or production-ready.

## Deployment

The repository includes a Vercel configuration in [`vercel.json`](vercel.json) for the frontend and backend services. Deployment requires importing the repository into Vercel and configuring any environment variables you need. LLM credentials are optional.

### Background jobs & environment compatibility

Long-running analyses can be submitted to `POST /api/jobs/analyze` and polled via `GET /api/jobs/{job_id}` through `queued`, `running`, `completed`, and `failed` states with explicit progress (`0`–`100`), stage, and `expires_at` metadata.

- **Local development:** Uses a zero-dependency SQLite store (`DEVFABRIC_JOB_STORE=sqlite`) and a bounded `ThreadPoolExecutor` (`DEVFABRIC_JOB_WORKERS=2`) so jobs survive `--reload` restarts without requiring Redis or external brokers.
- **Serverless (Vercel):** When `VERCEL` is detected (`DEVFABRIC_JOB_EXECUTION_MODE=auto`), jobs execute inline during the request while still persisting the full tracked job lifecycle in `/tmp`. For multi-instance horizontal scaling, swap in a shared external `JobStore` implementation.
The Python backend bundles `tree-sitter` and `tree-sitter-typescript` from [`requirements.txt`](requirements.txt) for parser-backed TypeScript analysis, so Python serverless environments (such as Vercel) do not need Node.js or external compiler binaries at runtime.
The frontend publishes `sitemap.xml` and `robots.txt` at the site root. The sitemap lists the canonical public home page at `https://devfabric.vercel.app/`; the API and API documentation are excluded from crawler discovery because they are not public search landing pages. If the canonical deployment domain changes, update both files together. Robots directives are crawler guidance, not access controls.

## Project layout

```text
.
├── api/                      # API entry point
├── app.py                    # FastAPI application and analysis logic
├── backend/
│   ├── ts_analyzer.py        # Parser-backed TypeScript AST analyzer
│   ├── providers.py          # Model provider adapter interface and OpenAI-compatible client
│   ├── rate_limit.py         # Configurable sliding-window rate limiter
│   ├── js_parser.py          # Dependency-free JavaScript/TypeScript lexer and scanner
│   └── tests/                # Backend tests
├── frontend/                 # React web application
├── devfabric-cli/            # Rust CLI scaffold
├── devfabric-server/         # Rust server scaffold
├── requirements.txt          # Python runtime and test dependencies
├── .github/
│   ├── workflows/            # CI workflow
│   └── GOOD_FIRST_ISSUE.md   # Contributor guidance
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── SECURITY.md
└── vercel.json
```

### HTTP protocol support

Vercel serves deployments over HTTPS and negotiates HTTP/2 automatically, so DevFabric needs no protocol settings. Vercel's [CDN security documentation](https://vercel.com/docs/cdn-security) does not list HTTP/3 as a supported protocol.

To verify, open the deployment in a browser, open DevTools → **Network**, enable the **Protocol** column and reload. The site's requests should show `h2`.

## Maintainer and community

- **Repository owner:** [@deepikagandla7456](https://github.com/deepikagandla7456)
- **Issues:** [GitHub Issues](https://github.com/deepikagandla7456/devfabric/issues)
- **Pull requests:** [GitHub Pull Requests](https://github.com/deepikagandla7456/devfabric/pulls)
- **Security:** See [SECURITY.md](SECURITY.md).

## License

DevFabric is available under the [MIT License](LICENSE).
