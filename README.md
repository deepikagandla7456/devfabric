# DevFabric

**An open-source AI-powered developer experience platform**

DevFabric is an early-stage community project exploring ways to simplify everyday development work with code understanding, debugging assistance, test generation, and developer workflow tools. The repository currently contains a small Python API and React interface, alongside Rust CLI and server experiments that are not yet complete.

The goal is to build these pieces carefully with contributors—not to present an unfinished prototype as a complete AI development ecosystem.

## The problem

Developers regularly spend time understanding unfamiliar code, investigating errors, writing tests, and repeating workflow steps. DevFabric explores whether focused, accessible tools can make some of that work easier. Existing code assistants and workflows have different trade-offs; DevFabric is an open project to learn, build, and improve in the open.

## Vision and objectives

DevFabric aims to help developers simplify everyday tasks through AI-assisted code understanding, debugging support, test generation, and workflow improvements. The project objectives are to:

- Make a small, understandable foundation that contributors can run locally.
- Improve the quality, reliability, and testability of the existing API and interface.
- Explore AI integrations without claiming that the current heuristic prototype is a production assistant.
- Welcome contributions across frontend, backend, AI integrations, CLI, testing, and documentation.

## Current features and implementation status

| Area | Status | What is present |
| --- | --- | --- |
| Python API | Partial prototype | FastAPI routes for health, code explanation, test generation, and debugging are implemented. Explanation and debugging are mostly simple heuristics. |
| Test generation | Prototype | A basic Python function-name matcher returns empty `pass` test stubs. It does not generate complete or validated tests. |
| OpenAI integration | Not ready | An optional call is present in the backend, but the OpenAI SDK is not in the backend dependencies. Without an API key the explanation endpoint uses local pattern checks. |
| React interface | Partial prototype | A code input, operation selector, and response display exist. The selector currently always submits to the explanation endpoint, and the development server has no API proxy configured. |
| Rust CLI | Incomplete | Command names and placeholder output exist. The crate references Rust modules that are not present and is not ready to build or use. |
| Rust server | Incomplete | Scaffolding and placeholder functions exist, but required modules are absent and server startup is not implemented. |
| `dev.py` helper | Broken | The script currently contains invalid Python syntax in a nested string and cannot be run as documented. |
| Tests and CI | Not present | No automated test suite or CI workflow is checked into this repository yet. |

These are prototype capabilities, not production-ready or end-to-end features. In particular, do not rely on the current debugging or test-generation output as a substitute for review or test execution.

## Planned features and roadmap

Work should first make the existing pieces reliable and connected:

1. Add backend tests and clear request validation.
2. Make frontend operations, API errors, and local API connectivity work end to end.
3. Repair or simplify the Rust CLI scaffold and connect supported commands to the API.
4. Improve AI integration behind a testable provider interface, with clear fallback behavior.
5. Add broader language support, workflow integrations, and contributor-facing automation after the foundations are stable.

This is a proposed direction, not a promise that these features already exist or have a fixed delivery date. See [STARTER_ISSUES.md](STARTER_ISSUES.md) for scoped contributor tasks.

## Architecture overview

The repository currently has separate prototype components. The intended HTTP connection from the React development server to the Python API is not configured, and the Rust crates are not functional services.

```text
React interface (frontend/)
  └── requests /api/ai/explain (no development proxy configured)

FastAPI application (backend/)
  ├── /api/ai/explain
  ├── /api/ai/generate-tests
  ├── /api/ai/debug
  └── /api/health

Rust CLI and server (devfabric-cli/, devfabric-server/)
  └── incomplete scaffolding; not connected or runnable
```

The API creates an in-memory SQLite database for each explanation request; it does not persist query history between requests or process restarts.

## Technology stack

Technology listed here is based on the checked-in source and dependency manifests:

- **Backend:** Python, FastAPI, Pydantic, Uvicorn; requirements also list SQLAlchemy, aiosqlite, httpx, and python-dotenv.
- **Frontend:** React 18, JavaScript/JSX, Create React App (`react-scripts`), and TypeScript packages.
- **CLI prototype:** Rust 2021 with Tokio, reqwest, Serde, and other declared crates.
- **Server prototype:** Rust 2021 with Actix Web, Tokio, Serde, and reqwest.

PostgreSQL, Redis, Docker, and a working local LLM integration are not configured in this repository.

## Repository structure

```text
.
├── backend/                 FastAPI application and Python requirements
├── frontend/                React application
├── devfabric-cli/            Incomplete Rust CLI crate
├── devfabric-server/         Incomplete Rust server crate
├── .github/                  Issue templates and contributor guidance
├── dev.py                    Broken project-generation experiment
├── DEVFABRIC_LANDING_PAGE.md Early-stage project introduction
├── DEVFABRIC_SWOC_APPLICATION.md
├── STARTER_ISSUES.md         Proposed contributor issue roadmap
└── README.md
```

## Installation and setup

The Python API and React development server can be started independently. The React interface is not yet connected to the API in local development; see [Current features and implementation status](#current-features-and-implementation-status).

### Backend

Requirements: Python 3.9 or newer and pip.

From the repository root, create and activate a virtual environment, then install the checked-in requirements:

```bash
python -m venv .venv
```

On macOS/Linux:

```bash
source .venv/bin/activate
```

On Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Then:

```bash
python -m pip install -r backend/requirements.txt
python -m uvicorn app:app --app-dir backend --reload
```

The API listens on `http://127.0.0.1:8000` by default. Interactive API documentation is available at `http://127.0.0.1:8000/docs`.

### Frontend

Requirements: Node.js and npm. From the repository root:

```bash
cd frontend
npm install
npm start
```

Create React App opens the interface at `http://localhost:3000`. As noted above, its `/api/...` request is not proxied to the API, so submitting the form will not currently reach the backend through this development setup.

## Environment variable configuration

The backend reads these variables directly from the process environment. The `python-dotenv` dependency is present, but the application does not load a `.env` file.

| Variable | Default | Purpose and status |
| --- | --- | --- |
| `DEVFABRIC_API_HOST` | `127.0.0.1` | Host used by the backend when run as a script. |
| `DEVFABRIC_API_PORT` | `8000` | Port used by the backend when run as a script. |
| `DEVFABRIC_DEBUG` | `False` | Enables Uvicorn reload when the backend is run as a script. |
| `OPENAI_API_KEY` | Unset | Recognized by an unfinished optional backend integration. The OpenAI client package is not declared, so this is not a supported working integration. |
| `DEVFABRIC_API_URL` | `http://localhost:8000` | Read by incomplete Rust CLI scaffolding; the CLI crate currently does not build. |
| `DEVFABRIC_API_KEY` | Unset | Read by incomplete Rust CLI scaffolding; no API-key behavior is implemented. |

When using the documented `uvicorn` command, host and port are controlled by Uvicorn command-line options rather than the script-only `DEVFABRIC_API_HOST` and `DEVFABRIC_API_PORT` settings.

## Example usage

With the backend running, query its implemented explanation endpoint directly:

```bash
curl -X POST http://127.0.0.1:8000/api/ai/explain \
  -H "Content-Type: application/json" \
  -d '{"code":"def add(a, b):\n    return a + b","query":"explain","context":""}'
```

The response contains an `analysis`, `suggestions`, and `metadata`. Without the unavailable OpenAI dependency, the analysis is based on simple pattern checks; it is not an AI-generated explanation. Other available endpoints are documented at `/docs`.

In Windows PowerShell, the same request can be sent with:

```powershell
$body = @{
  code = "def add(a, b):`n    return a + b"
  query = "explain"
  context = ""
} | ConvertTo-Json

Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/api/ai/explain" `
  -Method Post `
  -ContentType "application/json" `
  -Body $body
```

## How to contribute

Contributions are welcome in frontend development, backend engineering, AI integration, Rust tooling, testing, and documentation. Start with [CONTRIBUTING.md](.github/CONTRIBUTING.md), review [good first issue guidance](.github/GOOD_FIRST_ISSUE.md), and check the proposed tasks in [STARTER_ISSUES.md](STARTER_ISSUES.md). The starter list is a roadmap, not a list of already-open GitHub issues.

Before starting substantial work, open or comment on a GitHub issue so the scope can be agreed. Use the repository’s GitHub Issues to ask project questions or report problems.

## Good first issues

Some approachable starting points include:

- Display useful network and API error states in the existing React form.
- Add focused tests for the existing API health and heuristic behavior.
- Improve API and local setup documentation based on a fresh checkout.

See [STARTER_ISSUES.md](STARTER_ISSUES.md) for descriptions, acceptance criteria, prerequisites, and estimates.

## Development guidelines

- Keep changes focused and explain the problem they solve.
- Do not commit credentials, private code, or generated build artifacts.
- Update documentation when setup or behavior changes.
- Add tests for changed behavior where test infrastructure supports them; otherwise document the manual checks performed.
- Be explicit when behavior is heuristic, incomplete, or dependent on an external service.

See [CONTRIBUTING.md](.github/CONTRIBUTING.md) for the contribution workflow and current validation guidance.

## Project maintainers

No maintainer roster or project contact address is checked into this repository. For questions, use the repository’s GitHub Issues and tag the repository owner, [@deepikagandla7456](https://github.com/deepikagandla7456), where appropriate. Please see [SECURITY.md](.github/SECURITY.md) for reporting security concerns.

## License

No license file or confirmed license is present in the repository. The project license needs to be selected and added by the project owner before contributors can be told that reuse or contribution is covered by a particular open-source license.
