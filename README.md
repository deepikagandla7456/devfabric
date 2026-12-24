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

> **Program update:** DevFabric has been selected for [Social Winter of Code (SWoC)](https://www.swoc.in/). Issue-level names and criteria will be added when they are announced.

---

## About DevFabric

DevFabric brings code explanation, potential bug detection, and test generation into one web application. The project has a React frontend and a Python/FastAPI backend, with Rust CLI and server scaffolding for future development.

The built-in analyzer uses local code inspection and heuristics. An optional OpenAI-compatible provider can be configured for LLM responses.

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
- Local analysis that works without an LLM API key.
- Optional OpenAI-compatible chat completions integration.
- Backend tests and a GitHub Actions workflow for backend checks and frontend builds.
- Early Rust CLI and server scaffolding; these are not yet part of the main application workflow.

## Contributor opportunities

Contributors can help improve frontend error handling, backend behavior and tests, analysis quality, optional provider integrations, Rust tooling, and project documentation.

See the [good first issue guide](.github/GOOD_FIRST_ISSUE.md) and [open issues](https://github.com/deepikagandla7456/devfabric/issues) for ways to get started.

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

## API endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` | Service information and endpoint list |
| `GET` | `/api/health` | Health and version information |
| `POST` | `/api/ai/explain` | Explain code and return quality suggestions |
| `POST` | `/api/ai/debug` | Report selected potential issues |
| `POST` | `/api/ai/generate-tests` | Generate test snippets |
| `POST` | `/api/ai/docstring` | Generate Python docstrings and JSDoc comments |

The API accepts Python, JavaScript, and TypeScript code. See `/docs` for request and response schemas.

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

## Optional backend environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DEVFABRIC_API_HOST` | `127.0.0.1` | Host for direct backend startup |
| `DEVFABRIC_API_PORT` | `8000` | Port for direct backend startup |
| `DEVFABRIC_DEBUG` | `False` | Enables reload in the direct-run configuration |
| `CORS_ORIGINS` | `*` | Comma-separated allowed browser origins |
| `OPENAI_API_KEY` | *(unset)* | Optional key for an OpenAI-compatible provider |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Provider API base URL |
| `OPENAI_MODEL` | `gpt-4o-mini` | Model name sent to the provider |
| `DEVFABRIC_API_URL` | `http://127.0.0.1:8000` | Backend URL used by the Rust CLI prototype |

Do not commit `.env` files or credentials.

## Important notes

- Locally generated analysis is heuristic and may miss issues or produce suggestions that do not fit your code.
- Generated tests are starting points and should be checked and run before use.
- If an LLM provider is configured, submitted code may be sent to that provider. Do not submit secrets or code you are not authorized to share.
- Optional AI output is not proof that code is correct, secure, or production-ready.

## Deployment

The repository includes a Vercel configuration in [`vercel.json`](vercel.json) for the frontend and backend services. Deployment requires importing the repository into Vercel and configuring any environment variables you need. LLM credentials are optional.

## Project layout

```text
.
├── api/                      # API entry point
├── app.py                    # FastAPI application and analysis logic
├── backend/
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

## Maintainer and community

- **Repository owner:** [@deepikagandla7456](https://github.com/deepikagandla7456)
- **Issues:** [GitHub Issues](https://github.com/deepikagandla7456/devfabric/issues)
- **Pull requests:** [GitHub Pull Requests](https://github.com/deepikagandla7456/devfabric/pulls)
- **Security:** See [SECURITY.md](SECURITY.md).

## License

DevFabric is available under the [MIT License](LICENSE).
