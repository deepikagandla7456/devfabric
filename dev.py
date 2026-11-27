#!/usr/bin/env python3
"""DevFabric - AI Developer Experience Platform (MVP)"""
"""Builds the core infrastructure for AI-assisted development"""

import sys
import os
import subprocess
import time
from pathlib import Path

def init_project():
    """Initialize DevFabric in current directory"""
    print("Initializing DevFabric project...")
    # Create project structure
    os.makedirs("devfabric-cli", exist_ok=True)
    os.makedirs("devfabric-server", exist_ok=True)
    os.makedirs("frontend", exist_ok=True)
    print("✓ Project structure created")

    # Create sample files
    with open("devfabric-cli/Cargo.toml", "w") as f:
        f.write("""
[package]
name = "devfabric-cli"
version = "0.1.0"
edition = "2021"

[dependencies]
tokio = { version = "1.0", features = ["full"] }
reqwest = { version = "0.11", features = ["json"] }
serde = { version = "1.0", features = ["derive"] }
"""
    )
    print("✓ Created devfabric-cli/Cargo.toml")

    with open("frontend/package.json", "w") as f:
        f.write("""{
  "name": "devfabric-web",
  "version": "0.1.0",
  "private": true,
  "dependencies": {
    "react": "^18.2.0",
    "react-dom": "^18.2.0",
    "react-scripts": "5.0.1",
    "typescript": "^4.9.5",
    "@types/react": "^4.19.0",
    "@types/react-dom": "^4.19.0"
  },
  "scripts": {
    "start": "react-scripts start",
    "build": "react-scripts build",
    "test": "react-scripts test",
    "eject": "react-scripts eject"
  }
}""")
    print("✓ Created frontend/package.json")

    # Create basic Python server
    with open("devfabric-server/app.py", "w") as f:
        f.write("""
#!/usr/bin/env python3
"""DevFabric Server - AI Developer Experience Platform"""

from flask import Flask, request, jsonify
import time

app = Flask(__name__)

@app.route('/')
def home():
    return jsonify({
        "status": "running",
        "version": "0.1.0",
        "message": "DevFabric AI Platform - 5% MVP"
    })

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
""")
    print("✓ Created devfabric-server/app.py")

    # Create README
    with open("README.md", "w") as f:
        f.write(f"""
# DevFabric - AI Developer Experience Platform (MVP)

## What This Is
DevFabric is an AI-powered developer experience platform that helps developers work faster and smarter.

## How to Use
1. Initialize: `python dev.py init`
2. Use AI: `python dev.py ai "explain this function"`
3. Run server: `python dev.py server`

## Starter Issues
- #12: Add error handling for invalid Python syntax
- #15: Support .tsx files in code explanation
- #18: Improve response time for large files
- #18: Add .gitignore pattern support
- #15: Add Go language support
""")
    print("✓ Created README.md")

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        init_project()
        print("✓ DevFabric initialized successfully!")
    else:
        print("Usage: python dev.py init")
        print("Run 'python dev.py init' to initialize DevFabric project")

if __name__ == "__main__":
    main()