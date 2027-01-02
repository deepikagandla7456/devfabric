"""Tests for semantic code search across Python and JS/TS sources."""

from backend.semantic_search import search_codebase, split_identifier_tokens


def test_split_identifier_tokens_handles_camel_and_snake_case():
    tokens = split_identifier_tokens("verifyUserCredentials_and_jwtToken")
    assert tokens == ["verify", "user", "credentials", "jwt", "token"]


def test_semantic_search_matches_functionality_beyond_exact_names():
    sources = [
        (
            "auth.py",
            "python",
            (
                "def check_hmac_signature(header_value, secret):\n"
                "    '''Validate incoming bearer token and session.'''\n"
                "    return hmac.compare_digest(header_value, secret)\n"
            ),
        ),
        (
            "storage.py",
            "python",
            (
                "def insert_order_row(cursor, order_id):\n"
                "    cursor.execute('INSERT INTO orders VALUES (?)', (order_id,))\n"
            ),
        ),
    ]

    results, metadata = search_codebase(
        query="authenticate user login password credentials",
        sources=sources,
    )
    assert len(results) >= 1
    assert results[0]["symbol"] == "check_hmac_signature"
    assert "authentication" in results[0]["matched_concepts"]
    assert "authentication" in metadata["query_concepts"]


def test_semantic_search_ranks_js_and_python_units_by_relevance():
    sources = [
        (
            "client.js",
            "javascript",
            (
                "export async function fetchOrderStatus(orderId) {\n"
                "  const res = await fetch(`/api/orders/${orderId}`);\n"
                "  return res.json();\n"
                "}\n"
            ),
        ),
        (
            "math.py",
            "python",
            (
                "def add_numbers(a, b):\n"
                "    return a + b\n"
            ),
        ),
    ]

    results, _ = search_codebase(
        query="async http api request to get order",
        sources=sources,
        min_score=0.1,
    )
    assert len(results) >= 1
    assert results[0]["path"] == "client.js"
    assert results[0]["symbol"] == "fetchOrderStatus"
    assert "networking" in results[0]["matched_concepts"]
    assert "concurrency" in results[0]["matched_concepts"]


def test_semantic_search_respects_limit_and_min_score():
    sources = [
        (
            "utils.py",
            "python",
            (
                "def parse_json_payload(raw):\n    return json.loads(raw)\n\n"
                "def decode_json_stream(raw):\n    return json.loads(raw)\n\n"
                "def unrelated_helper(x):\n    return x * 2\n"
            ),
        )
    ]

    results, _ = search_codebase(
        query="parse json",
        sources=sources,
        limit=1,
        min_score=0.2,
    )
    assert len(results) == 1
    assert results[0]["symbol"] in {"parse_json_payload", "decode_json_stream"}
