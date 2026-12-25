"""Focused automated tests for the DevFabric FastAPI backend.

All tests run deterministically without external credentials or network access.
"""

from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "endpoints" in data
    assert "program" not in data


def test_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "timestamp" in data


def test_explain_python_code_locally():
    code = '''
def add(a, b):
    """Add two numbers."""
    return a + b
'''
    response = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "context": "unit test", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "add" in data["analysis"]
    assert data["metadata"]["provider"] == "local-analyzer"
    assert isinstance(data["suggestions"], list)
    assert len(data["suggestions"]) > 0


def test_explain_rejects_empty_code():
    response = client.post(
        "/api/ai/explain",
        json={"code": "   ", "query": "explain"},
    )
    assert response.status_code == 422


def test_generate_tests_for_python_function():
    code = "def multiply(x, y):\n    return x * y\n"
    response = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "python", "framework": "pytest"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert "test_multiply_happy_path" in data["tests"][0]
    assert "test_multiply_edge_case" in data["tests"][0]


def test_debug_detects_syntax_error():
    code = "def broken(:\n    return 1\n"
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] >= 1
    assert any(item["severity"] == "error" for item in data["details"])


def test_debug_detects_common_python_pitfalls():
    code = (
        "def bad(items=[]):\n"
        "    try:\n"
        "        return eval(items[0])\n"
        "    except:\n"
        "        pass\n"
    )
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "python"},
    )
    assert response.status_code == 200
    data = response.json()
    messages = " ".join(data["issues"])
    assert "Mutable default" in messages
    assert "eval()" in messages
    assert "Bare `except:`" in messages


def test_debug_javascript_loose_equality():
    code = "if (x == 1) { console.log('hi'); }"
    response = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "javascript"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["count"] >= 2


def test_explain_java_code_locally():
    code = (
        'import java.util.List;\n'
        'public class Greeter {\n'
        '    public static String greet(String name) {\n'
        '        if (name == "admin") {\n'
        '            System.out.println("hi");\n'
        '        }\n'
        '        return name;\n'
        '    }\n'
        '}\n'
    )
    response = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "java"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "Local Java Analyzer" in data["analysis"]
    assert "Greeter" in data["analysis"]
    assert "greet()" in data["analysis"]


def test_generate_tests_and_debug_java():
    code = (
        'public class Calculator {\n'
        '    public int add(int a, int b) { return a + b; }\n'
        '}\n'
    )
    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "java", "framework": "junit"},
    )
    assert gen_res.status_code == 200
    gen_data = gen_res.json()
    assert gen_data["count"] == 1
    assert "@Test" in gen_data["tests"][0]
    assert "add_happyPath" in gen_data["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={
            "code": 'if (name == "admin") { System.out.println(name); }',
            "query": "debug",
            "language": "java",
        },
    )
    assert dbg_res.status_code == 200
    dbg_data = dbg_res.json()
    assert dbg_data["count"] >= 2


def test_explain_generate_tests_and_debug_cpp():
    code = (
        "#include <iostream>\n"
        "using namespace std;\n"
        "int* makeBuffer(const char* src) {\n"
        "    char dst[16];\n"
        "    strcpy(dst, src);\n"
        "    return new int[4];\n"
        "}\n"
    )
    exp_res = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "cpp"},
    )
    assert exp_res.status_code == 200
    assert "Local C++ Analyzer" in exp_res.json()["analysis"]
    assert "makeBuffer()" in exp_res.json()["analysis"]

    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "cpp", "framework": "googletest"},
    )
    assert gen_res.status_code == 200
    assert "TEST(MakeBufferTest, HappyPath)" in gen_res.json()["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "cpp"},
    )
    assert dbg_res.status_code == 200
    assert dbg_res.json()["count"] >= 3


def test_explain_generate_tests_and_debug_go():
    code = (
        'package main\n'
        'import "fmt"\n'
        'type Server struct { Port int }\n'
        'func startServer(raw string) int {\n'
        '    n, _ := fmt.Println(raw)\n'
        '    if n == 0 { panic("failed") }\n'
        '    return n\n'
        '}\n'
    )
    exp_res = client.post(
        "/api/ai/explain",
        json={"code": code, "query": "explain", "language": "go"},
    )
    assert exp_res.status_code == 200
    exp_data = exp_res.json()
    assert "Local Go Analyzer" in exp_data["analysis"]
    assert "Server" in exp_data["analysis"]
    assert "startServer()" in exp_data["analysis"]

    gen_res = client.post(
        "/api/ai/generate-tests",
        json={"code": code, "language": "go", "framework": "testing"},
    )
    assert gen_res.status_code == 200
    assert "func TestStartServer(t *testing.T)" in gen_res.json()["tests"][0]

    dbg_res = client.post(
        "/api/ai/debug",
        json={"code": code, "query": "debug", "language": "go"},
    )
    assert dbg_res.status_code == 200
    assert dbg_res.json()["count"] >= 3
