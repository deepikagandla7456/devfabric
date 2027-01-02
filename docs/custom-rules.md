# Custom analysis rules

You can add your own checks to DevFabric without writing Python. A rule is a small piece of JSON that says what to look for and what to tell the person who wrote the code.

## A first rule file

A ready-to-use starter configuration is included at [`devfabric-rules.example.json`](../devfabric-rules.example.json). Save a copy as `rules.json` (or paste it into `CustomRulesPanel`), or start with this minimal example:

```json
{
  "version": 1,
  "rules": [
    {
      "id": "team.request-timeout",
      "message": "{match}() can wait forever without a timeout.",
      "suggestion": "Pass timeout=10.",
      "severity": "error",
      "languages": ["python"],
      "match": { "call": "requests.*", "without_argument": "timeout" }
    },
    {
      "id": "team.copyright",
      "message": "There is no copyright line in {match}.",
      "severity": "info",
      "languages": ["python", "javascript"],
      "match": { "not": { "text": "Copyright" } }
    }
  ]
}
```

Check the rule file, or check source files with it:

```bash
python -m backend.analyzer.custom_rules rules.json
python -m backend.analyzer.custom_rules rules.json src/main.py src/app.js
```

The command exits with `1` if a rule of severity `error` found something, and with `2` if the rule file or a source file can't be read. That makes it usable in CI.

## Over HTTP

`POST /api/ai/custom-rules` takes the same content in `rules`:

```bash
curl -X POST http://127.0.0.1:8000/api/ai/custom-rules -H "Content-Type: application/json" -d '{"code":"import pickle\n","language":"python","rules":{"version":1,"rules":[{"id":"team.no-pickle","message":"Do not use {match}.","languages":["python"],"match":{"import":"pickle"}}]}}'
```

```json
{
  "findings": [
    { "rule_id": "team.no-pickle", "severity": "warning", "message": "Do not use pickle.", "line": 1, "suggestion": "" }
  ],
  "count": 1,
  "rules_checked": 1
}
```

Set `include_builtin` to `true` to run the [built-in rules](analyzer-rules.md) as well.

## Parts of a rule

| Key | Needed | Meaning |
| --- | --- | --- |
| `id` | yes | Lowercase letters, digits, dots and dashes. It must be different from the built-in rules. |
| `message` | yes | What to show. `{match}` is replaced with what was found. |
| `languages` | yes | Any of `python`, `javascript`, `typescript`, `java`, `cpp`, `go`. |
| `match` | yes | One condition, see below. |
| `severity` | no | `info`, `warning` (default) or `error`. |
| `suggestion` | no | How to fix it. |
| `name`, `description` | no | For lists of rules. |

## Conditions

| Condition | Finds | Languages |
| --- | --- | --- |
| `{"call": "eval"}` | Calls of a function or method | Python, JavaScript, TypeScript |
| `{"call": "open", "without_argument": "encoding"}` | Calls that leave out a named argument. `with_argument` does the opposite. | Python |
| `{"import": "pickle"}` | Imports of a module and its submodules | Python, JavaScript, TypeScript |
| `{"text": "FIXME"}` | Lines with this text. `ignore_case` and `whole_word` can be set to `true`. | all |
| `{"function": {"max_lines": 50}}` | Functions that are longer | Python |
| `{"function": {"max_arguments": 5}}` | Functions with more arguments, not counting `self` and `cls` | Python |
| `{"function": {"name": "get_*", "missing_docstring": true}}` | Functions with this name and no docstring | Python |

- `*` stands for any characters. `requests.*` finds `requests.get`, and `*.execute` finds `cursor.execute` and `db.cursor().execute`.
- In Python, renamed imports are followed. `requests.get` is also found after `from requests import get` and `import requests as r`.
- With several limits in one `function` condition, one of them is enough.
- `text` searches comments and strings too. `call` and `import` don't.

### Combining conditions

- `{"all": [...]}` needs every condition, `{"any": [...]}` needs one, and `{"not": ...}` needs the condition to find nothing.
- Each condition is checked for the **whole file**, not for one line. `{"all": [{"text": "TODO"}, {"not": {"text": "TODO("}}]}` therefore reports nothing if the file has even one `TODO(name)`.
- `all` reports the lines of its first condition that has lines. Put what you want to point at first: `{"all": [{"call": "requests.get"}, {"not": {"import": "tenacity"}}]}` marks the calls.
- A rule can match without a line, like `team.copyright` above. Its finding is for the whole file, and `line` is `null`.

## Mistakes in a rule

Every mistake is reported at once, with its place:

```text
rules[0].severity: Must be 'info', 'warning' or 'error'.
rules[1].match.cal: Unknown key. Did you mean 'call'?
```

Over HTTP this is a `422` response with `path` and `msg` for each mistake.

## Limits

- 50 rules and 200 conditions in a file, nested up to 5 levels deep.
- 300 characters for each text.
- 100 findings for each rule.
- If a Python file has a syntax error, rules with `call`, `import` or `function` are skipped for it.
- Regular expressions aren't supported, because a slow one could block the server.
