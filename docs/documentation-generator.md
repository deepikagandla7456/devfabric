# Documentation from code

`POST /api/ai/documentation` writes Markdown documentation from the code and comments of a project. It makes three documents:

| Document | Content |
| --- | --- |
| `api.md` | HTTP routes, and the public functions, classes, types and constants of every module, with parameters, types, default values, results and errors |
| `architecture.md` | A diagram of the modules, their layers, purpose and packages, and import cycles |
| `guide.md` | The start of a user guide: installation, commands, options and settings |

Everything is taken from the files. The code is only parsed, never run, and no AI provider is used. If something public has no description, the reference says so and the answer lists it under `gaps`.

## Example

```json
{
  "name": "Shop",
  "files": [
    {
      "path": "shop/prices.py",
      "content": "\"\"\"Prices of the shop.\"\"\"\n\nimport os\n\nCURRENCY = os.getenv(\"SHOP_CURRENCY\", \"INR\")\n\n\ndef total(prices: list[int], tax: float = 0.18) -> float:\n    \"\"\"Add up the prices.\n\n    Args:\n        prices: Prices without tax.\n        tax: Share of the tax.\n\n    Returns:\n        The sum with tax.\n    \"\"\"\n    return sum(prices) * (1 + tax)\n\n\ndef clear():\n    pass\n"
    }
  ]
}
```

The answer has the three documents and what is missing:

```json
{
  "documents": [
    {
      "path": "api.md",
      "title": "API reference",
      "content": "# Shop: API reference\n\n## `shop/prices.py`\n\nPrices of the shop.\n\n### `total`\n\n```python\ndef total(prices: list[int], tax: float = 0.18) -> float\n```\n\nAdd up the prices.\n\n| Parameter | Type | Default | Description |\n| --- | --- | --- | --- |\n| `prices` | `list[int]` |  | Prices without tax. |\n| `tax` | `float` | `0.18` | Share of the tax. |\n\n**Returns** `float`: The sum with tax.\n\n### `clear`\n\n```python\ndef clear()\n```\n\n*No description.*\n"
    },
    {
      "path": "architecture.md",
      "title": "Architecture",
      "content": "# Shop: Architecture\n\nModules by language: Python (1).\n\n## Layers\n\nEvery module is one layer above the highest module that it imports.\n\n### Layer 0\n\n| Module | Purpose |\n| --- | --- |\n| `shop/prices.py` | Prices of the shop. |\n"
    },
    {
      "path": "guide.md",
      "title": "User guide",
      "content": "# Shop: User guide\n\n## Settings\n\nThese environment variables are read by the code.\n\n| Variable | Default | Used in |\n| --- | --- | --- |\n| `SHOP_CURRENCY` | `INR` | `shop/prices.py` |\n"
    }
  ],
  "gaps": [
    {
      "path": "shop/prices.py",
      "line": 21,
      "kind": "function",
      "name": "clear"
    }
  ],
  "total": 2,
  "documented": 1,
  "skipped": []
}
```

## Where the text comes from

- **Python:** docstrings in the Google, NumPy and Sphinx style. Public means a name without a leading `_`, or the names in `__all__`.
- **JavaScript and TypeScript:** JSDoc comments right in front of a declaration. Public means exported. `@private` and `@internal` are left out.
- **Purpose of a module:** the docstring of a Python module, or the first comment of a script if a blank line or an import follows. Comments about the license are left out.
- **HTTP routes:** decorators of FastAPI and Flask with a fixed path. A prefix of a router isn't included.
- **Commands:** Python files with `if __name__ == "__main__":`, `__main__.py`, and the scripts in `package.json`.
- **Options:** `argparse` and `click`.
- **Settings:** `os.environ`, `os.getenv`, `process.env` and `import.meta.env`.
- **Installation:** `requirements.txt`, `pyproject.toml` and `package.json`, if they are part of the request.

Default values of settings and options with names such as `API_KEY`, `PASSWORD` or `DATABASE_URL` aren't copied, because they could be real. The guide only says that they are set in the code.

Tests are left out of the reference and the guide. The limits are the same as for `/api/ai/analyze-project`, so document a large project in parts.
