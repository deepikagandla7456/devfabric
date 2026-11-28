# DevFabric contributor issue roadmap

The tasks below are proposed work based on the code currently in the repository. They are not opened GitHub issues, and they do not represent official SWoC issue numbers or rewards. Check the current repository issues and discuss scope before starting.

Complexity estimates are approximate effort ranges for someone familiar with the relevant language; setup and review time can vary.

## Good First Issue

### Show API and network errors in the React form

- **Problem:** `frontend/src/App.jsx` catches fetch errors by writing to the console only. It also does not check the HTTP status before displaying the response.
- **Expected outcome:** A clear, accessible error message appears for network failures and unsuccessful HTTP responses, and the form remains usable for a retry.
- **Relevant module:** `frontend/src/App.jsx`, optionally `frontend/src/App.css`.
- **Acceptance criteria:**
  - The user can distinguish a failed request from a successful response.
  - Non-2xx responses are not presented as successful analysis output.
  - Loading state is reset after both success and failure.
  - Any new UI behavior has a focused test if an appropriate test is added or available.
- **Prerequisites:** Basic React and JavaScript; read the frontend setup in the README.
- **Estimated complexity:** Small, about 2–4 hours.

## Beginner

### Add focused tests for the existing Python API

- **Problem:** There is no checked-in backend test suite. Existing `/api/health`, explanation fallback, test-stub generation, and debugging heuristics have no automated regression checks.
- **Expected outcome:** A documented way to run tests and focused tests that describe current behavior without requiring external credentials.
- **Relevant module:** `backend/app.py`; add a test directory and test configuration as needed.
- **Acceptance criteria:**
  - Tests exercise at least the health route and representative no-credential behavior.
  - Tests run without an OpenAI API key or external service.
  - Test dependencies and the exact command are documented without changing runtime behavior.
- **Prerequisites:** Basic Python and familiarity with HTTP/API tests.
- **Estimated complexity:** Small to medium, about half a day.

## Intermediate

### Connect the React operation selector to the matching API route

- **Problem:** The selector in `frontend/src/App.jsx` offers explain, generate-tests, and debug choices, but `handleAnalyze` always posts to `/api/ai/explain`. The other backend routes return different response shapes.
- **Expected outcome:** Each selected operation calls its corresponding existing route and presents its result in a useful format.
- **Relevant modules:** `frontend/src/App.jsx`, optionally `frontend/src/App.css`; API contracts in `backend/app.py`.
- **Acceptance criteria:**
  - Explain calls `/api/ai/explain`, test generation calls `/api/ai/generate-tests`, and debugging calls `/api/ai/debug`.
  - Each response shape is rendered without assuming all routes return `analysis`.
  - Errors and loading state are handled for all operations.
  - Focused tests cover route selection and the distinct response shapes where test infrastructure permits.
- **Prerequisites:** React fundamentals and the request/response models in `backend/app.py`. The frontend-to-backend development proxy is a separate integration gap; tests should not assume it already exists.
- **Estimated complexity:** Medium, about 1–2 days.

### Configure a reliable local frontend-to-backend development connection

- **Problem:** The React app fetches a relative `/api/...` URL, while `frontend/package.json` has no proxy configuration. The backend runs separately on port 8000, so the current development servers do not connect by default.
- **Expected outcome:** A documented and reproducible local setup in which the frontend can reach the backend, without hard-coding environment-specific URLs into UI code.
- **Relevant modules:** `frontend/package.json`, frontend request handling, and root `README.md`.
- **Acceptance criteria:**
  - The setup instructions start both services and describe the connection.
  - The frontend request reaches the backend in the documented development workflow.
  - The chosen configuration is compatible with the project's Create React App setup.
  - A smoke test or clear manual verification steps are included.
- **Prerequisites:** Basic npm, React, and HTTP knowledge.
- **Estimated complexity:** Medium, about 1 day.

## Advanced

### Make the Rust CLI crate build and implement one real API-backed command

- **Problem:** `devfabric-cli/src/main.rs` declares `config`, `commands`, and `ai_client` modules that are absent. `Cargo.toml` also declares `serde_json` twice, and the commands in `cli.rs` currently only print placeholder text.
- **Expected outcome:** A buildable CLI with a small, documented command that sends a request to an implemented backend endpoint and reports errors clearly.
- **Relevant modules:** `devfabric-cli/Cargo.toml`, `devfabric-cli/src/main.rs`, `devfabric-cli/src/cli.rs`, plus the missing modules to be added.
- **Acceptance criteria:**
  - `cargo check` succeeds from `devfabric-cli/`.
  - The duplicate dependency declaration is resolved.
  - One selected command communicates with the documented API contract rather than printing a success-shaped placeholder.
  - Configuration and failure behavior are documented and testable without secrets.
- **Prerequisites:** Rust, Cargo, async HTTP clients, and basic API knowledge.
- **Estimated complexity:** Large, about 3–5 days.

### Introduce a testable backend AI-provider boundary

- **Problem:** The backend's optional OpenAI call imports a package that is not declared in `backend/requirements.txt`, catches provider errors internally, and falls back to local pattern checks. This makes the behavior difficult to configure and verify.
- **Expected outcome:** A clearly defined optional provider boundary with explicit configuration, predictable no-provider behavior, and tests that do not make live API calls.
- **Relevant modules:** `backend/app.py`, `backend/requirements.txt`, and new focused backend tests.
- **Acceptance criteria:**
  - External provider dependencies are declared and configured explicitly if retained.
  - Provider failures are not confused with successful model output.
  - No-key behavior remains deterministic and is described accurately.
  - Tests use a stub/fake provider and do not require credentials or network access.
  - Documentation explains what data is sent to any configured provider.
- **Prerequisites:** Python API design, testing, and experience with external service integration.
- **Estimated complexity:** Large, about 3–5 days.

## Additional foundation work

The Rust server in `devfabric-server/` also references missing `api`, `db`, `ai`, and `models` modules and does not start a server. It requires an initial implementation decision—complete this scaffold or remove/defer it—before proposing features that depend on it. Similarly, `dev.py` is currently syntactically invalid and should not be used as an initializer.
