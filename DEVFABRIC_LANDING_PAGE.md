# DevFabric

## An open-source project exploring better developer workflows

DevFabric is an early-stage project exploring how AI-assisted tools might help developers understand code, investigate errors, generate test starting points, and improve everyday development workflows.

## Why we are building it

Developers often need to understand unfamiliar code, troubleshoot problems, and create tests alongside their main work. DevFabric aims to explore practical support for those tasks in an open, contributor-friendly project. The current repository is a prototype, and its behavior and limitations are documented openly.

## What exists today

- A small FastAPI backend with health, explanation, test-generation, and debugging endpoints.
- A React interface with code input and an operation selector. Its API connection and operation handling are incomplete.
- Basic local heuristics for code explanation/debugging and simple Python test stubs; these are not production-quality AI features.
- Rust CLI and server scaffolding that is not currently buildable or integrated.

The optional OpenAI code path is incomplete, and no working local-model integration is configured. See the [README](README.md) for setup instructions and a fuller implementation-status breakdown.

## What we hope to improve

The near-term focus is on backend tests, clearer API behavior, a working frontend-to-backend flow, and reliable contributor setup. Later work may improve AI provider integrations, CLI workflows, language support, and developer-tool integrations as the project matures.

## Contribute

Contributions are welcome in frontend development, backend engineering, AI integrations, CLI development, testing, and documentation. Start with the [contribution guide](.github/CONTRIBUTING.md) and [starter issue roadmap](STARTER_ISSUES.md), or open an issue to discuss an idea.

**Repository:** [github.com/deepikagandla7456/devfabric](https://github.com/deepikagandla7456/devfabric)
