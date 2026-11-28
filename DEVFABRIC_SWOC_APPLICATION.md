# DevFabric — SWoC 2027 Project Admin Application

> This document presents DevFabric for consideration as a Social Winter of Code 2027 project. It does not imply that DevFabric has been accepted into SWoC.

## Project overview

**DevFabric: An Open-Source AI-Powered Developer Experience Platform**

DevFabric is an early-stage, community-driven project exploring AI-assisted code understanding, debugging assistance, test generation, and developer workflow improvements. The repository currently contains a small FastAPI backend and React interface, plus incomplete Rust CLI and server scaffolding. It is a prototype, not a finished developer platform.

The project is intended to give contributors practical, scoped opportunities in frontend development, backend engineering, AI integrations, Rust/CLI work, testing, and documentation.

## Problem being addressed

Understanding unfamiliar code, investigating errors, preparing tests, and repeating development tasks take time. Developers also need tools whose behavior is understandable and whose limitations are clear. DevFabric explores ways to support these everyday tasks while creating an approachable codebase for contributors to improve.

This is a project motivation, not a claim about measured time savings or user research.

## Proposed solution

Build an open-source developer experience platform in small, verifiable steps:

1. Make the current API and interface reliable, testable, and straightforward to run.
2. Connect the frontend to backend operations and present useful results and errors.
3. Improve code explanation and debugging capabilities through documented, testable integrations.
4. Develop CLI workflows after the Rust scaffold is buildable and connected.
5. Expand language and workflow support in response to maintainable, clearly scoped needs.

## Current implementation

- **Python API:** FastAPI routes exist for health checks, code explanation, test generation, and debugging.
- **Analysis behavior:** In the absence of an external model, explanation uses basic source-pattern checks; debugging checks for a few textual patterns; test generation emits empty Python test stubs from matched function names.
- **AI integration:** An OpenAI call is sketched in the backend, but its SDK is not declared as a dependency. This integration is not ready to use.
- **Frontend:** A React code input, operation selector, and output area exist. The selector currently always calls the explanation route, and the development server has no API proxy configured.
- **Rust CLI and server:** These are incomplete scaffolds with references to source modules that are not present. They are not currently buildable or integrated with the Python API.
- **Testing and automation:** No automated tests or continuous-integration workflow are checked in.
- **Project helper:** `dev.py` has invalid Python syntax and is not a working setup utility.

These limitations are useful contributor opportunities, but they must not be presented as completed features. A more detailed status and verified setup instructions are in the [README](README.md).

## Technologies used

The checked-in code and manifests identify:

- Python, FastAPI, Pydantic, and Uvicorn for the API.
- React 18, JavaScript/JSX, and Create React App for the web interface.
- Rust 2021, Tokio, reqwest, and Serde in the CLI scaffold.
- Rust 2021, Actix Web, Tokio, and Serde in the server scaffold.

PostgreSQL, Redis, Docker, and a working local LLM are not configured in the current repository.

## Contribution opportunities

Contributors can work across several areas:

- **Frontend:** accessible form behavior, operation-specific requests, response rendering, and API error states.
- **Backend:** request validation, route tests, API consistency, and maintainable analysis helpers.
- **AI integrations:** provider boundaries, configuration, predictable fallbacks, and tests that do not require live credentials.
- **CLI and server:** complete the missing Rust modules, ensure the crates build, and connect only supported behavior to the API.
- **Testing and developer experience:** establish lightweight test/CI workflows, improve setup instructions, and document known limitations.
- **Project documentation:** keep architecture, roadmap, and contributor tasks aligned with shipped code.

## Expected contributor skill levels

- **New contributors:** basic familiarity with Git and one of Python, JavaScript, or technical writing. Issues can be scoped to a single file or focused test/documentation task.
- **Contributors with some experience:** comfortable navigating a web application, Python API, package manager, or test framework and validating changes locally.
- **Experienced contributors:** able to design interfaces across components, assess API/security implications, work in Rust, or establish testing and integration foundations.

Prior AI/ML experience is not required for every contribution. Tasks should include clear guidance, and contributors should ask questions on the relevant GitHub issue when scope or behavior is unclear.

## Potential contributor tasks

The [starter issue roadmap](STARTER_ISSUES.md) contains scoped proposals with acceptance criteria and estimates. Examples include:

- **Beginner:** Show network and server errors in the existing React form; add tests around current backend health and heuristic behavior.
- **Intermediate:** Connect the React operation selector to the corresponding existing backend routes and render their different response shapes.
- **Advanced:** Repair the Rust CLI crate’s missing modules and connect a small, tested command to the API.
- **Advanced:** Design a testable provider interface for the backend’s optional AI integration and define reliable behavior when no provider is configured.

These are proposed tasks, not opened GitHub issues or promises of official program rewards or points.

## Project roadmap

1. **Foundation:** add backend tests, request validation, clear frontend error handling, and reliable setup guidance.
2. **Integration:** make the React interface call the intended API operations and document local end-to-end use.
3. **Tooling:** make the Rust CLI build and implement supported API-backed commands; decide whether the separate Rust server scaffold should be developed or retired.
4. **AI reliability:** implement and test a provider integration with explicit configuration and deterministic fallback behavior.
5. **Expansion:** evaluate broader language support and workflow integrations only after the core paths have tests and maintainers.

The roadmap is directional and subject to contributor capacity and maintainer review.

## How contributors can learn and participate

1. Read the root [README](README.md) for the architecture, current status, and setup.
2. Read [CONTRIBUTING.md](.github/CONTRIBUTING.md) and [good first issue guidance](.github/GOOD_FIRST_ISSUE.md).
3. Select a task from [STARTER_ISSUES.md](STARTER_ISSUES.md), or open a GitHub issue to discuss a new proposal.
4. Set up the relevant component and run its available checks; where automated tests do not exist, describe manual verification in the pull request.
5. Submit a focused pull request using the repository template and respond to review feedback.

No SWoC acceptance, contributor count, program point value, or user-adoption figure is claimed here.

## Long-term maintenance plans

The project intends to keep the roadmap, setup instructions, and feature-status table current; review contributions against stated acceptance criteria; and prioritize bug fixes and tests before broad feature expansion. The current repository does not yet include a maintainer roster, test suite, or CI workflow. Those are explicit project-readiness gaps, and named maintainers, response expectations, and license details should be confirmed by the project owner before being promised to applicants.

## Project links

- [DevFabric repository](https://github.com/deepikagandla7456/devfabric)
- [Contribution guide](.github/CONTRIBUTING.md)
- [Proposed starter issue roadmap](STARTER_ISSUES.md)
