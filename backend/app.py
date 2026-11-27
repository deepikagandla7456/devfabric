#!/usr/bin/env python3
"""DevFabric Backend - FastAPI AI Developer Platform"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import uvicorn
import os
import sqlite3
from datetime import datetime

# --- Configuration ---
API_HOST = os.getenv("DEVFABRIC_API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("DEVFABRIC_API_PORT", "8000"))
API_DEBUG = os.getenv("DEVFABRIC_DEBUG", "False").lower() == "true"

# --- Models ---
class CodeQuery(BaseModel):
    """AI code query request."""
    code: str = Field(..., description="Code to analyze")
    query: str = Field(..., description="What to do with the code")
    context: str = Field("", description="Optional context about the project")

class AIResponse(BaseModel):
    """AI response model."""
    analysis: str = Field(..., description="AI analysis result")
    execution: str = Field("", description="Optional code execution result")
    suggestions: list = Field([], description="Suggested improvements")
    metadata: dict = Field({}, description="Additional metadata")

class TestGeneration(BaseModel):
    """Test generation request."""
    language: str = Field("python", description="Programming language")
    code: str = Field(..., description="Code to generate tests for")
    framework: str = Field("pytest", description="Testing framework")

# --- Database Helper ---
def get_db():
    """Get database connection."""
    conn = sqlite3.connect(":memory:")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS queries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code_snippet TEXT,
            query_type TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    return conn

# --- FastAPI App ---
app = FastAPI(
    title="DevFabric AI Platform",
    description="AI Developer Experience Platform - helping 50M+ developers work faster",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- API Routes ---

@app.get("/")
async def root():
    return {
        "message": "DevFabric AI Platform",
        "version": "0.1.0",
        "status": "running",
        "docs": "/docs"
    }

@app.post("/api/ai/explain")
async def explain_code(query: CodeQuery):
    """AI explains code functionality."""
    try:
        # Analyze the code
        analysis = analyze_snippet(query.code, query.query, query.context)

        # Store query in database
        db = get_db()
        cursor = db.cursor()
        cursor.execute(
            "INSERT INTO queries (code_snippet, query_type) VALUES (?, ?)",
            (query.code[:500], query.query[:50])
        )
        db.commit()
        db.close()

        return AIResponse(
            analysis=analysis,
            suggestions=["Consider adding type hints", "Add error handling for edge cases"],
            metadata={"query_type": query.query, "code_length": len(query.code)}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/ai/generate-tests")
async def generate_tests(test_req: TestGeneration):
    """Auto-generate test cases for code."""
    try:
        tests = generate_test_cases(test_req.code, test_req.language, test_req.framework)
        return {"tests": tests, "count": len(tests)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/ai/debug")
async def debug_code(query: CodeQuery):
    """Debug code and find issues."""
    try:
        issues = find_bugs(query.code, query.query, query.context)
        return {"issues": issues, "count": len(issues)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}

# --- Helper Functions ---

def _call_openai_api(prompt: str) -> str:
    """Call OpenAI API or return placeholder response."""
    # Try OpenAI first
    api_key = os.getenv("OPENAI_API_KEY")
    if api_key:
        try:
            import openai
            openai.api_key = api_key
            resp = openai.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=500
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            # Fall back to local
            return f"[API ERROR: {e}] Using local analysis..."
    return None

def analyze_snippet(code: str, query: str, context: str) -> str:
    """Analyze code functionality using AI or fallback."""
    # Try to use AI
    prompt = f"""You are a senior Python developer. Analyze this code snippet:

Code:
{code[:2000]}

Query: {query}
Context: {context or 'General code review'}

Respond with clear, concise analysis in markdown format."""

    # Try OpenAI first
    ai_result = _call_openai_api(prompt)
    if ai_result and not ai_result.startswith("[API ERROR"):
        return ai_result

    # Fallback: realistic placeholder that contributors can improve
    analysis = f"""**Code Analysis Report**

> Query: {query or 'General code analysis'}

**Detected Patterns:**
"""
    analysis_parts = []
    if "def " in code:
        analysis_parts.append("- Function definitions found")
    if "class " in code:
        analysis_parts.append("- Class definitions found")
    if "import " in code:
        analysis_parts.append("- Import statements present")
    if "lambda" in code:
        analysis_parts.append("- Lambda expressions detected")
    if "async def" in code:
        analysis_parts.append("- Async functions detected")
    if "try:" in code or "except" in code:
        analysis_parts.append("- Exception handling present")

    for part in analysis_parts:
        analysis += part + "\n"
    analysis += f"\n**Context:** {context or 'N/A'}\n"

    return analysis

def generate_test_cases(code: str, language: str, framework: str) -> list:
    """Generate test cases for code."""
    # Simple pattern-based test generation
    tests = []

    if language == "python":
        # Extract function names
        import re
        functions = re.findall(r'def (\w+)', code)
        for func in functions[:3]:  # Limit to 3 tests
            tests.append(f"def test_{func}(): pass")

    return tests

def find_bugs(code: str, query: str, context: str) -> list:
    """Find potential bugs in code."""
    issues = []

    if code.count("try:") != code.count("except:"):
        issues.append("Unbalanced try/except blocks detected")

    if "print(" in code and "log(" not in code:
        issues.append("Consider using logging instead of print statements")

    return issues

# --- Run ---
if __name__ == "__main__":
    uvicorn.run(
        "app:app",
        host=API_HOST,
        port=API_PORT,
        reload=API_DEBUG
    )