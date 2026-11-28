# Contributing to DevFabric

Thanks for considering a contribution. DevFabric is an early-stage project, so clear issue discussion and focused changes are especially helpful. Contributions are welcome in frontend, backend, AI integrations, Rust/CLI, testing, and documentation.

## Before you start

1. Read the root [README](../README.md), especially its implementation status and setup sections.
2. Check [good first issue guidance](GOOD_FIRST_ISSUE.md) and [the proposed issue roadmap](../STARTER_ISSUES.md).
3. Check existing GitHub issues before opening a duplicate. The roadmap is not a list of already-open issues.
4. For a substantial change, open or comment on an issue first to agree on scope. For a small documentation correction, a pull request is fine.

If anything is unclear, ask in the relevant issue. Please include the component and the command or steps you tried.

## Fork and clone

1. Fork `https://github.com/deepikagandla7456/devfabric` using GitHub.
2. Clone your fork and enter the repository:

   ```bash
   git clone https://github.com/<your-github-username>/devfabric.git
   cd devfabric
   ```

3. Add the upstream repository so you can sync later:

   ```bash
   git remote add upstream https://github.com/deepikagandla7456/devfabric.git
   ```

4. Create a focused branch:

   ```bash
   git switch -c docs/describe-api-setup
   ```

Use a descriptive branch name appropriate to your change.

## Set up the relevant component

Follow the backend or frontend steps in the root [README](../README.md). The repository currently has no automated test suite or CI workflow. Do not assume the React interface is connected to the backend in local development.

Available checks include:

- Backend syntax: `python -m compileall backend`
- Backend smoke check: start the API as shown in the README, then request `http://127.0.0.1:8000/api/health`.
- Frontend production build: from `frontend/`, run `npm run build`.

The Rust crates and `dev.py` are incomplete/broken in the current repository. If your change targets them, record the existing build or syntax failure and distinguish it from regressions caused by your branch. Do not claim those checks pass unless they do.

## Make and verify your changes

- Keep the change focused on the agreed issue.
- Follow the existing language and formatting patterns.
- Add or update tests when the relevant test infrastructure is available; if there is no suitable test yet, explain how you manually verified the change.
- Update documentation when setup instructions, API behavior, or feature status changes.
- Do not commit credentials, private code, or generated build output.
- Do not describe heuristic or incomplete functionality as production-ready.

## Commit and submit a pull request

1. Review your changes with `git diff` and run the relevant checks.
2. Commit with a concise message describing the change:

   ```bash
   git add <changed-files>
   git commit -m "Document local API setup"
   ```

3. Push your branch:

   ```bash
   git push -u origin docs/describe-api-setup
   ```

4. Open a pull request from your fork/branch to the repository's default branch. Fill out the pull request template, link the related issue if one exists, summarize verification, and mention known limitations.
5. Respond to review feedback and update the pull request as needed.

There is no checked-in license or formal maintainer response-time commitment yet. Please do not assume a particular license or program reward; see the root README and ask in an issue if that affects your contribution.
