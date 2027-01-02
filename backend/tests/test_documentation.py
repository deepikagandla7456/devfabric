"""Tests for the documentation generator and its endpoint."""

import json
import re
import time
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.architecture import SourceFile
from backend.documentation import write_documentation
from backend.documentation_api import create_documentation_router

GUIDE = (Path(__file__).resolve().parents[2] / "docs" / "documentation-generator.md").read_text("utf-8")


def write(files, name="Shop"):
    return write_documentation([SourceFile(path, content) for path, content in files.items()], name)


def page(files, path="api.md"):
    return next(item.content for item in write(files).documents if item.path == path)


def section(text, heading):
    """The text below a heading, up to the next heading of any level."""
    return re.split(r"\n#+ ", text.split(f" {heading}\n", 1)[1])[0].strip()


def gaps(files):
    return [(item.kind, item.name) for item in write(files).gaps]


# Python


GOOGLE = '''
    """Adds up prices.

    Long text.

    Args:
        prices: Prices without tax,
            in rupees.
        tax (float, optional): Share | of the tax.
        **rest: Ignored.

    Returns:
        float: The sum.

    Raises:
        ValueError: If a price is negative.

    Example:
        total([1])
    """
'''
NUMPY = '''
    """Adds up prices.

    Long text.

    Parameters
    ----------
    prices
        Prices without tax,
        in rupees.
    tax : float, optional
        Share | of the tax.
    **rest
        Ignored.

    Returns
    -------
    float
        The sum.

    Raises
    ------
    ValueError
        If a price is negative.

    Examples
    --------
    total([1])
    """
'''
SPHINX = '''
    """Adds up prices.

    Long text.

    :param prices: Prices without tax,
        in rupees.
    :param float tax: Share | of the tax.
    :param rest: Ignored.
    :returns: The sum.
    :rtype: float
    :raises ValueError: If a price is negative.
    """
'''


@pytest.mark.parametrize("docstring", [GOOGLE, NUMPY, SPHINX])
def test_docstring_styles_give_the_same_reference(docstring):
    text = section(page({"a.py": f"async def total(prices: list[int], *, tax=0.18, **rest):{docstring}"}), "`total`")
    assert text.startswith(
        "```python\nasync def total(prices: list[int], *, tax=0.18, **rest)\n```\n\nAdds up prices.\n\nLong text.\n\n"
        "| Parameter | Type | Default | Description |\n| --- | --- | --- | --- |\n"
        "| `prices` | `list[int]` |  | Prices without tax, in rupees. |\n"
        "| `tax` | `float` | `0.18` | Share \\| of the tax. |\n"
        "| `**rest` |  |  | Ignored. |\n\n"
        "**Returns** `float`: The sum.\n\n**Raises**\n\n- `ValueError`: If a price is negative."
    )
    assert text.endswith("**Example**\n\n```python\ntotal([1])\n```") or docstring is SPHINX


def test_python_class():
    code = '''
class Order(Base, Generic[T]):
    """An order."""

    note: str = ""
    _secret: int = 1

    def __init__(self, number: int):
        """Args:
            number: Its number.
        """

    @property
    def open(self) -> bool:
        """Whether it is open. More."""

    @open.setter
    def open(self, value): ...

    @classmethod
    def load(cls, number):
        """Loads it."""

    @staticmethod
    def check(number): ...

    def _hidden(self): ...
'''
    text = page({"a.py": code})
    assert "class Order(Base, Generic[T])" in text
    assert "| `number` | `int` | Its number. |" in text
    assert "| `note` | `str` | `''` |  |\n| `open` | `bool` |  | Whether it is open. |" in text
    assert "#### `load`\n\n```python\n@classmethod\ndef load(number)\n```\n\nLoads it." in text
    assert "#### `check`\n\n```python\n@staticmethod\ndef check(number)\n```\n\n*No description.*" in text
    assert "hidden" not in text and "secret" not in text
    assert gaps({"a.py": code}) == [("method", "Order.check")]


def test_docstring_that_starts_with_a_section():
    text = page({"a.py": 'def f(a):\n    """Args:\n        a: First.\n\n    Later text.\n    """\n'})
    assert "Later text." in text
    assert "| `a` | First. |" in text


def test_public_names_of_python():
    assert gaps({"a.py": "def a(): ...\ndef _b(): ...\nif x:\n    def c(): ...\n"}) == [("function", "a")]
    assert gaps({"a.py": '__all__ = ["_b"]\ndef a(): ...\ndef _b(): ...\n'}) == [("function", "_b")]


def test_long_declarations_have_a_line_for_every_parameter():
    names = [f"a_long_name_{index}" for index in range(8)]
    text = page({"a.py": f"def f({', '.join(names)}): ...\n"})
    assert "def f(\n    a_long_name_0,\n" in text and "    a_long_name_7,\n)\n```" in text
    # The table would only repeat the names.
    assert "| Parameter |" not in text


# JavaScript and TypeScript


def test_typescript_function():
    code = '''
/**
 * Loads an order.
 *
 * Second paragraph.
 * @param {number} id - The number
 * @param {Map} [options={}] Settings
 * @returns {Promise<Order>} The order
 * @throws {TypeError} If the number is wrong
 * @deprecated Use `read`.
 * @see read
 * @example
 * load(1);
 */
export async function load<T extends object>(
  id: number, options: Map<string, number> = new Map(), { a, b }: Props = {}
): Promise<{ id: number }> {
  function inner(x) {}
}
'''
    text = section(page({"a.ts": code}), "`load`")
    declaration = (
        "async function load<T extends object>( id: number, options: Map<string, number> = new Map(), "
        "{ a, b }: Props = {} ): Promise<{ id: number }>"
    )
    assert text == (
        f"```typescript\n{declaration}\n```\n\n**Deprecated.** Use `read`.\n\nLoads an order.\n\nSecond paragraph.\n\n"
        "| Parameter | Type | Default | Description |\n| --- | --- | --- | --- |\n"
        "| `id` | `number` |  | The number |\n"
        "| `options` | `Map<string, number>` | `new Map()` | Settings |\n"
        "| `{ a, b }` | `Props` | `{}` |  |\n\n"
        "**Returns** `Promise<{ id: number }>`: The order\n\n"
        "**Raises**\n\n- `TypeError`: If the number is wrong\n\n"
        "**Example**\n\n```typescript\nload(1);\n```"
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("export function a() {}", [("function", "a")]),
        ("export default function a() {}", [("function", "a")]),
        ("export function* a() {}", [("function", "a")]),
        ("export const a = async (b) => { const c = 1; };", [("function", "a")]),
        ("export const a: Handler = (b): void => {};", [("function", "a")]),
        ("export const a = function b() {}", [("function", "a")]),
        ("export const a = (1 + 2);", [("constant", "a")]),
        ("export const a = { b() {} }\nexport const c = 1", [("constant", "a"), ("constant", "c")]),
        ("function a() {}\nfunction b() {}\nexport { a as c };", [("function", "a")]),
        ("const a = 1;\nexport default a;", [("constant", "a")]),
        ("function a() {}\nmodule.exports = { b: a };", [("function", "a")]),
        ("class A {}\nmodule.exports = A;", [("class", "A")]),
        ("export interface A { b: string }\nexport type B<T> = T | null;\nexport enum C { D }",
         [("type", "A"), ("type", "B"), ("type", "C")]),
        ("function a() {}", []),
        ('export { a } from "./b"; export * from "./c";', []),
        ('function a() {}\nexport { a } from "./b";', []),
        ("/** @internal */\nexport function a() {}", []),
        ("// A note\nexport function a() {}", [("function", "a")]),
        ("/** Good */\nexport function a() {}", []),
        ("const text = 'export function a() {}'", []),
    ],
)
def test_exports(code, expected):
    assert gaps({"a.ts": code}) == expected


def test_typescript_class():
    code = '''
/** A cart. */
export default class Cart extends Base<Order> {
  /** All items. */
  items: Order[] = [];
  #secret = 1;
  private hidden = 2;
  /** @param shop - The shop */
  constructor(private readonly shop: Shop, size = 3) { super(); }
  /** Adds one. */
  @log("x")
  async add(item: Order): Promise<void> { if (item) { this.items.push(item); } }
  static of(...items: Order[]) { return new Cart(); }
  /** How many. */
  get count(): number { return 1; }
  set count(value) {}
  private save() {}
  _x() {}
}
'''
    text = page({"a.ts": code})
    assert "class Cart extends Base<Order>\n" in text
    assert "| `shop` | `Shop` |  | The shop |\n| `size` |  | `3` |  |" in text
    assert "| `items` | `Order[]` | `[]` | All items. |\n| `count` | `number` |  | How many. |" in text
    assert "```typescript\nasync add(item: Order): Promise<void>\n```\n\nAdds one." in text
    assert "static of(...items: Order[])" in text
    assert not re.search("secret|hidden|save|_x|set count", text)
    assert gaps({"a.ts": code}) == [("method", "Cart.of")]


def test_purpose_of_a_script():
    def purpose(code):
        text = page({"a.js": code + "\nexport const x = 1;"})
        return text.split("## `a.js`\n\n")[1].split("### ")[0].strip()

    assert purpose("/** Talks to the shop. */\n") == "Talks to the shop."
    assert purpose("// Talks to\n// the shop.\nimport a from './a';") == "Talks to\nthe shop."
    assert purpose("/** @file Talks to the shop. */") == "Talks to the shop."
    assert purpose("/** About x. */") == ""
    assert purpose("/* Copyright 2027. MIT license */\n") == ""


# Text in Markdown


def test_comments_cannot_change_the_page():
    code = '''
def f(a="`"):
    """Uses <script> and `a < b`.

    # No heading

    >>> f("<")
    1
    >>> f()

    ```
    a < b
    """
'''
    text = section(page({"a.py": code}).replace("\\#", "HASH"), "`f`")
    assert "Uses &lt;script> and `a < b`.\n\nHASH No heading\n\n```python\n>>> f(\"<\")\n1\n>>> f()\n```" in text
    assert text.count("```") % 2 == 0
    assert "| `a` | `` '`' `` |" in text


def test_name_of_the_project_is_text():
    result = write({"a.py": ""}, "A\n# <b> | c")
    assert [item.content.splitlines()[0] for item in result.documents] == [
        "# A \\# &lt;b> \\| c: API reference",
        "# A \\# &lt;b> \\| c: Architecture",
        "# A \\# &lt;b> \\| c: User guide",
    ]


# Routes, architecture and guide


def test_http_routes():
    code = '''
@app.get("/orders/{number}")
async def read(number):
    """Reads an order. More."""

@shop.route("/orders", methods=["GET", "POST"])
@login
def orders(): ...

@app.route("/")
def home(): ...

@mock.patch("shop.db")
def other(): ...
'''
    table = section(page({"a.py": code}), "HTTP routes")
    assert table.splitlines()[-4:] == [
        "| GET | `/orders/{number}` | `read` | Reads an order. | a.py:3 |",
        "| GET | `/orders` | `orders` |  | a.py:8 |",
        "| POST | `/orders` | `orders` |  | a.py:8 |",
        "| GET | `/` | `home` |  | a.py:11 |",
    ]


def test_architecture_page():
    text = page(
        {
            "shop/main.py": '"""Starts the shop. More."""\nimport fastapi\nfrom . import db',
            "shop/db.py": "",
            'web/a"<.ts': 'import type { B } from "./b";',
            "web/b.ts": "",
            "web/c.js": 'import "./d";',
            "web/d.js": 'import "./c";',
        },
        "architecture.md",
    )
    assert "Modules by language: JavaScript (2), Python (2), TypeScript (2)." in text
    assert '    m2["web/a&quot;&lt;.ts"]\n' in text
    assert "    m1 --> m0\n    m2 -.-> m3\n    m4 --> m5\n    m5 --> m4\n```" in text
    assert section(text, "Layer 1").endswith("| `shop/main.py` | Starts the shop. | `fastapi` |")
    assert section(text, "Import cycles") == "- `web/c.js` → `web/d.js` → `web/c.js`"


def test_user_guide():
    text = page(
        {
            "run.py": '"""Runs it."""\nif __name__ == "__main__":\n    pass\n',
            "shop/__init__.py": "",
            "shop/__main__.py": "",
            "shop/tool.py": 'parser.add_argument("file", help="A file")\nparser.add_argument("names", nargs="*")\n'
            'parser.add_argument("-f", "--fast", default=3)\nparser.add_argument("--api-key", default="abc")\n'
            'if "__main__" == x or __name__ == "__main__": pass\nif __name__ == "__main__": pass\n',
            "tools/job.py": 'from .a import b\nif __name__ == "__main__": pass\n',
            "cli.py": '@click.option("--size", required=True, help="How many")\ndef main(size): ...\n',
            "requirements.txt": "fastapi",
            "web/package.json": '{"scripts": {"build": "vite build", "bad": 1}}',
            "pyproject.toml": "[project]\nname = 'shop'",
        },
        "guide.md",
    )
    assert section(text, "Installation") == (
        "- `pip install .`\n- `pip install -r requirements.txt`\n- `npm install` in `web`"
    )
    assert section(text, "Commands").splitlines()[2:] == [
        "| `python run.py` | Runs it. |",
        "| `python -m shop` |  |",
        "| `python -m shop.tool` |  |",
        "| `python -m tools.job` |  |",
        "| `npm run build` | `vite build` in `web` |",
    ]
    assert section(text, "Options of `shop/tool.py`").splitlines()[2:] == [
        "| `file` | yes |  | A file |",
        "| `names` | no |  |  |",
        "| `-f, --fast` | no | `3` |  |",
        "| `--api-key` | no | set in the code |  |",
    ]
    assert "| `--size` | yes | How many |" in text


def test_settings_do_not_show_secrets():
    text = page(
        {
            "a.py": 'import os\nos.getenv("PORT", "80")\nos.environ.get("DB_PASSWORD", "hunter2")\nos.environ["MODE"]\n',
            "b.ts": 'process.env.PORT ?? "81"; import.meta.env.API_KEY || "sk-1"; process.env.MODE || fallback;',
        },
        "guide.md",
    )
    assert section(text, "Settings").splitlines()[4:] == [
        "| `API_KEY` | set in the code | `b.ts` |",
        "| `DB_PASSWORD` | set in the code | `a.py` |",
        "| `MODE` |  | `a.py`, `b.ts` |",
        "| `PORT` | `80`, `81` | `a.py`, `b.ts` |",
    ]
    assert "hunter2" not in text and "sk-1" not in text


def test_tests_and_other_files():
    files = {
        "tests/helpers.py": "def a(): ...",
        "test_a.py": "def b(): ...",
        "web/a.test.ts": "export function c() {}",
        "contest.py": "def d(): ...",
        "a.css": "",
        "bad.py": "def (",
        "bad/package.json": "[1",
    }
    result = write(files)
    assert [(item.kind, item.name) for item in result.gaps] == [("function", "d")]
    assert (result.total, result.documented) == (1, 0)
    assert [(item.path, item.reason) for item in result.skipped] == [
        ("a.css", "The language isn't supported."),
        ("bad.py", "Syntax error in line 1."),
    ]
    assert "tests/helpers.py" in page(files, "architecture.md")


def test_empty_project():
    reference, architecture, guide = (item.content for item in write({"a.css": ""}).documents)
    assert reference == "# Shop: API reference\n\nThe files have no public functions, classes or types.\n"
    assert architecture == "# Shop: Architecture\n\nModules by language: none.\n"
    assert guide.endswith("The files have no commands, options or settings that can be read from the code.\n")


@pytest.mark.parametrize(
    "files",
    [
        {"a.py": 'def f(a):\n    """X.\n\n    Args:\n        ' + "a " * 20000 + '\n    """\n'},
        {"a.py": 'def f(a):\n    """' + "`" * 40000 + '"""\n'},
        {"a.js": "/** x" + "\n" * 40000 + "*/export function f(){}"},
        {"a.js": "export const a = <" * 3000},
        {"a.js": "class a " * 6000},
        {"a.js": "export class C {" + "a():b " * 8000 + "}"},
    ],
)
def test_hostile_input_stays_fast(files):
    start = time.perf_counter()
    write(files)
    assert time.perf_counter() - start < 10


# Endpoint


def deny():
    raise HTTPException(status_code=401)


def client(dependencies=()):
    def normalize(path):
        if path.startswith("/"):
            raise ValueError("Paths must be relative.")
        return path

    app = FastAPI()
    app.include_router(
        create_documentation_router(
            normalize_path=normalize, max_files=3, max_file_length=1000, max_total_length=1500, dependencies=dependencies
        )
    )
    return TestClient(app)


def test_example_of_the_guide():
    request, response = (json.loads(block) for block in re.findall(r"```json\n(.*?)\n```\n", GUIDE, re.DOTALL))
    answer = client().post("/api/ai/documentation", json=request)
    assert answer.status_code == 200
    assert answer.json() == response


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ([("/a.py", "")], "Paths must be relative."),
        ([("a.py", ""), ("a.py", "")], "File paths must be unique."),
        ([(f"{index}.py", "") for index in range(4)], "at most 3 files"),
        ([("a.py", "#" * 1001)], "a.py exceeds the maximum of 1000"),
        ([("a.py", "#" * 800), ("b.py", "#" * 800)], "1500 characters in total"),
    ],
)
def test_limits(files, message):
    body = {"files": [{"path": path, "content": content} for path, content in files]}
    answer = client().post("/api/ai/documentation", json=body)
    assert answer.status_code == 422
    assert message in answer.json()["detail"]


def test_empty_request_and_missing_key():
    assert client().post("/api/ai/documentation", json={"files": []}).status_code == 422
    body = {"files": [{"path": "a.py", "content": ""}]}
    assert client([Depends(deny)]).post("/api/ai/documentation", json=body).status_code == 401
