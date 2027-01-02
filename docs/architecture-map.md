# Architecture map

The architecture map shows the modules of a Python, JavaScript or TypeScript project, how they import each other, and in which layers they stand.

In the dashboard, choose files or a folder under **Architecture map**:

- Select a module to highlight what it uses and what uses it. The lists below the diagram lead to these modules.
- Search for a module by its path. Enter selects the first match.
- Zoom with the buttons, and scroll in the diagram to move around.
- With the keyboard, Tab moves to the next module, Enter selects it, and Escape clears the selection.

Only source files are sent. Folders such as `node_modules`, `dist`, `build` and hidden folders are left out.

## Layers

- Layer 0 has the modules that import no other module of the project.
- Every other module is one layer above the highest module that it imports.
- Modules that import each other in a circle share a layer. They are marked in red and with `⟳ cycle`.
- Imports that are only needed for types (`import type`, or below `if TYPE_CHECKING:`) are shown as dashed lines. They don't run, so they don't count for layers and cycles.

## API

`POST /api/ai/architecture` returns the same graph as data:

```json
{
  "files": [
    {
      "path": "shop/main.py",
      "content": "from fastapi import FastAPI\n\nfrom shop import orders\n"
    },
    {
      "path": "shop/orders.py",
      "content": "from shop.prices import total\nfrom .settings import CURRENCY\n"
    },
    {
      "path": "shop/prices.py",
      "content": "def total(items):\n    from shop.orders import tax\n\n    return sum(items) + tax(items)\n"
    }
  ]
}
```

```json
{
  "modules": [
    {
      "path": "shop/main.py",
      "language": "python",
      "folder": "shop",
      "lines": 3,
      "layer": 1,
      "uses": 1,
      "used_by": 0,
      "packages": [
        "fastapi"
      ]
    },
    {
      "path": "shop/orders.py",
      "language": "python",
      "folder": "shop",
      "lines": 2,
      "layer": 0,
      "uses": 1,
      "used_by": 2,
      "packages": []
    },
    {
      "path": "shop/prices.py",
      "language": "python",
      "folder": "shop",
      "lines": 4,
      "layer": 0,
      "uses": 1,
      "used_by": 1,
      "packages": []
    }
  ],
  "dependencies": [
    {
      "source": "shop/main.py",
      "target": "shop/orders.py",
      "line": 3,
      "type_only": false
    },
    {
      "source": "shop/orders.py",
      "target": "shop/prices.py",
      "line": 1,
      "type_only": false
    },
    {
      "source": "shop/prices.py",
      "target": "shop/orders.py",
      "line": 2,
      "type_only": false
    }
  ],
  "layers": [
    [
      "shop/orders.py",
      "shop/prices.py"
    ],
    [
      "shop/main.py"
    ]
  ],
  "cycles": [
    {
      "modules": [
        "shop/orders.py",
        "shop/prices.py"
      ],
      "path": [
        "shop/orders.py",
        "shop/prices.py",
        "shop/orders.py"
      ]
    }
  ],
  "unresolved": [
    {
      "source": "shop/orders.py",
      "line": 2,
      "name": ".settings.CURRENCY"
    }
  ],
  "skipped": []
}
```

- `dependencies` has one entry for two modules, with the first line that imports the target.
- `cycles` has all modules of a circle, and in `path` one of the shortest ways around.
- `unresolved` lists imports of project files that aren't in the request. Installed packages are in `packages` of the module. The standard libraries of Python and Node.js (`node:fs`) are left out.
- `skipped` lists files in other languages, and files whose imports are missing because of a syntax error.

## What is followed

- Python: absolute and relative imports, also within functions. Importing a module of a package doesn't count as importing its `__init__.py`.
- JavaScript and TypeScript: `import`, `export … from`, `import()` and `require()` with a fixed path, files without an extension, `index` files, and `./x.js` that is built from `x.ts`.
- `@/x` and `~/x` are followed if exactly one file fits. Other short names from a configuration file count as packages.

The limits are the same as for `/api/ai/analyze-project`.
