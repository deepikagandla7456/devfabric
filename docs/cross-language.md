# Cross-language analysis

`POST /api/ai/cross-language` finds the places where the Python, JavaScript and TypeScript code of a project meet, and problems such as a request to a route that doesn't exist.

The files are only parsed. No code runs, and no address is opened.

## Example

```json
{
  "files": [
    {
      "path": "api/main.py",
      "content": "import os\n\nfrom fastapi import FastAPI\n\napp = FastAPI()\nTOKEN = os.environ[\"SHOP_TOKEN\"]\n\n\n@app.get(\"/api/orders/{order_id}\")\ndef read_order(order_id: int):\n    return {\"id\": order_id}\n"
    },
    {
      "path": "web/orders.ts",
      "content": "const token = process.env.SHOP_TOKEN;\n\nexport const load = (id: number) => fetch(`/api/orders/${id}`);\nexport const cancel = (id: number) =>\n  fetch(`/api/orders/${id}`, { method: \"DELETE\" });\n"
    }
  ]
}
```

The second request uses a method that the route doesn't accept:

```json
{
  "languages": {
    "python": 1,
    "typescript": 1
  },
  "connections": [
    {
      "kind": "http",
      "status": "wrong_method",
      "detail": "DELETE /api/orders/…",
      "source": {
        "path": "web/orders.ts",
        "line": 5,
        "language": "typescript"
      },
      "target": {
        "path": "api/main.py",
        "line": 9,
        "language": "python"
      },
      "message": "This path only accepts GET."
    },
    {
      "kind": "http",
      "status": "matched",
      "detail": "GET /api/orders/…",
      "source": {
        "path": "web/orders.ts",
        "line": 3,
        "language": "typescript"
      },
      "target": {
        "path": "api/main.py",
        "line": 9,
        "language": "python"
      },
      "message": null
    }
  ],
  "total_connections": 2,
  "shared": [
    {
      "kind": "environment",
      "name": "SHOP_TOKEN",
      "uses": [
        {
          "path": "api/main.py",
          "line": 6,
          "language": "python"
        },
        {
          "path": "web/orders.ts",
          "line": 1,
          "language": "typescript"
        }
      ]
    }
  ],
  "skipped": [],
  "complete": true
}
```

## Connections

| `kind` | What is connected |
| --- | --- |
| `http` | A request and the route that answers it |
| `process` | Code that starts a program, and the script that it starts |
| `import` | JavaScript that imports TypeScript, or the other way round |

| `status` | Meaning |
| --- | --- |
| `matched` | Both sides were found |
| `wrong_method` | The route exists, but it doesn't accept this method |
| `not_found` | The submitted files have no such route or script |
| `unknown` | A part is only known when the program runs. If `target` is set, it is only a likely one |

- `detail` is the request, the command or the import. `…` stands for a part that is only known at run time.
- If only the server of an address is unknown, as in `${BASE_URL}/api/orders`, the rest is compared with the routes.
- Problems come first. The list has at most 500 connections, but `total_connections` counts all of them.
- Connections within one language are left out. JavaScript and TypeScript count as two languages.
- `not_found` is only used if other routes start with the same part, such as `/api`. Otherwise, the status is `unknown`, because the backend may be missing from the request.

`shared` lists data files and environment variables that several languages use. Data files must be part of the request. Variables of the system, such as `PATH`, are left out.

## What is recognised

| | Python | JavaScript and TypeScript |
| --- | --- | --- |
| Requests | `requests`, `httpx`, and their sessions and clients | `fetch`, `axios`, clients from `axios.create`, `EventSource`, `WebSocket` |
| Routes | FastAPI and Flask, with routers, blueprints and prefixes | Express with routers, Fastify, and Next.js files in `app/api` or `pages/api` |
| Programs | `subprocess`, `asyncio.create_subprocess_*`, `os.system`, `os.popen` | `child_process` and `execa` |
| Settings | `os.environ`, `os.getenv` | `process.env`, `import.meta.env` |

Simple constants, joined texts and paths such as `Path(__file__).parent / "data.json"` are followed. Requests through your own helper functions aren't recognised, and neither are the routes of other frameworks, such as Django.

The limits are the same as for `/api/ai/analyze-project`. At most 500 requests and 500 routes are compared. `complete` is `false` if there were more.
