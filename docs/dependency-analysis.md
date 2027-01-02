# Dependency analysis

`POST /api/ai/analyze-project` lists the external packages of a project in `dependencies`: which manifest declares each package, where it is imported, and a graph of files and packages. Python, JavaScript and TypeScript are supported.

The analysis works offline on the submitted files. It never installs or runs them.

## Example

Submit the manifest together with the source files:

```bash
curl -X POST http://127.0.0.1:8000/api/ai/analyze-project -H "Content-Type: application/json" -d '{"files":[{"path":"requirements.txt","content":"PyYAML>=6.0\nrequests==2.32.3\n"},{"path":"main.py","content":"import numpy as np\nfrom yaml import safe_load\n"}]}'
```

`dependencies.packages` has three entries:

| Package | Status | Why |
| --- | --- | --- |
| `numpy` | `undeclared` | Imported in `main.py`, but `requirements.txt` doesn't list it |
| `pyyaml` | `used` | Listed, and imported as `yaml` |
| `requests` | `unused` | Listed, but no submitted file imports it |

This is the entry for `pyyaml`:

```json
{
  "name": "pyyaml",
  "ecosystem": "python",
  "status": "used",
  "declarations": [{ "manifest": "requirements.txt", "group": "requirements", "version": ">=6.0" }],
  "usages": [{ "path": "main.py", "line": 2, "module": "yaml", "names": ["safe_load"], "declared": true }]
}
```

## Status

| Status | Meaning |
| --- | --- |
| `used` | A manifest lists the package, and a submitted file uses it |
| `unused` | A manifest lists the package, but no submitted file imports it |
| `undeclared` | At least one file imports the package, and no manifest for that file lists it. Its usages have `"declared": false` |
| `unchecked` | Can't be decided, because a manifest or a source file is missing or can't be read |

**Check before you remove an `unused` package.** Only the submitted files are searched, and some packages are needed without an import, for example command-line tools, plugins and database drivers.

## Manifests

- **Python:** `requirements.txt` and similar names such as `requirements-dev.txt` or `requirements/dev.txt`, and `pyproject.toml` (`[project]`, `[dependency-groups]` and Poetry). Together they count for all Python files.
- **JavaScript and TypeScript:** `package.json`. It counts for files in its folder and below. A package that is named in `scripts` is `used`, and `@types/react` is `used` if `react` is.

`dependencies.manifests` lists the manifests that were found, with an `error` if one can't be read. `dependencies.unread_files` lists source files with syntax errors that hide their imports.

## Graph

`dependencies.graph` has `nodes` (`file:main.py`, `python:pyyaml`, `npm:react`) and `edges` from a file to each file and package that it uses.

## Limits

- Import names that differ from the package name, such as `yaml` and `PyYAML`, are known for common packages only. Other ones show up as an undeclared and an unused package.
- A module that matches a submitted Python file or folder counts as part of the project, unless a manifest lists a package with that name.
- Imports with a name that is computed at run time are not seen, and optional imports count like any other.
- Aliases from `paths` in `tsconfig.json` are not read. Aliases that start with `@/`, `~` or `#` are skipped.
- Files that a requirements file includes with `-r` have to be submitted too.
- `setup.py`, `Pipfile` and lock files are not read. `pyproject.toml` needs Python 3.11 or newer on the server.
