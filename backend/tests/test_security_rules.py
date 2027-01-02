"""Tests for the security rules. Secrets and card numbers in here are made up."""

import pytest

from backend.analyzer import RuleRegistry
from backend.analyzer.security_rules import create_security_rules


def found(code, language="python"):
    findings = RuleRegistry(create_security_rules()).run(code, language)
    return [(item.rule_id.removeprefix("security."), item.line) for item in findings]


UNSAFE_PYTHON = [
    ("sql-injection", 'cursor.execute(f"SELECT a FROM t WHERE id = {user_id}")'),
    ("sql-injection", 'cursor.execute("DELETE FROM t WHERE id = " + user_id)'),
    ("sql-injection", 'cursor.execute("UPDATE t SET a = %s" % value)'),
    ("sql-injection", 'session.execute(text("INSERT INTO t VALUES ({})".format(value)))'),
    ("command-injection", 'import os\nos.system("ls " + folder)'),
    ("command-injection", 'import subprocess as sp\nsp.run(f"ls {folder}", shell=True)'),
    ("command-injection", "from subprocess import check_output\ncheck_output(command, shell=True)"),
    ("unsafe-deserialization", "import pickle\npickle.loads(data)"),
    ("unsafe-deserialization", "import yaml\nyaml.load(data)"),
    ("unsafe-deserialization", "import yaml\nyaml.load(data, Loader=yaml.FullLoader)"),
    ("cross-site-scripting", "from django.utils.safestring import mark_safe\nmark_safe('<b>' + name)"),
    ("csrf-disabled", "@csrf_exempt\ndef view(request): ..."),
    ("hardcoded-secret", 'DB_PASSWORD = "hunter2x"'),
    ("hardcoded-secret", 'config["api_key"] = "a1b2c3d4e5"'),
    ("hardcoded-secret", 'connect(password="hunter2x")'),
    ("hardcoded-secret", 'password = "correct_horse_battery"'),
    ("hardcoded-secret", 'settings = {"clientSecret": "a1b2c3d4e5"}'),
    ("hardcoded-secret", 'def connect(*, password="hunter2x"): ...'),
    ("hardcoded-secret", 'URL = "postgres://shop:hunter2x@db/shop"'),
    ("secret-in-log", 'logger.info("Login with %s", password)'),
    ("secret-in-log", 'print(f"Token: {user.access_token}")'),
    ("card-data-in-log", 'logging.debug("Card {}".format(card_number))'),
    ("card-data-in-log", 'log.info(payment["cvv"])'),
    ("tls-check-disabled", "requests.get(url, verify=False)"),
    ("tls-check-disabled", "context.check_hostname = False"),
    ("tls-check-disabled", "context.verify_mode = ssl.CERT_NONE"),
    ("tls-check-disabled", "ssl._create_unverified_context()"),
    ("unencrypted-http", 'requests.post("http://shop.example-bank.com/pay")'),
    ("unencrypted-http", 'requests.get(f"http://api.shop.com/{name}")'),
    ("weak-hash", "import hashlib\nhashlib.md5(data)"),
    ("weak-hash", 'import hashlib\nhashlib.new("SHA1", data)'),
    ("predictable-random", "import random\nsession_token = str(random.random())"),
    ("predictable-random", "import random\ndef make_password():\n    return random.choice(words)"),
    ("debug-mode", "app.run(debug=True)"),
    ("debug-mode", "DEBUG = True"),
    ("insecure-temp-file", "import tempfile\ntempfile.mktemp()"),
]

SAFE_PYTHON = [
    'cursor.execute("SELECT a FROM t WHERE id = %s", (user_id,))',
    'cursor.execute(f"SELECT a FROM {TABLE}")',
    'cursor.execute(f"SELECT a FROM t WHERE id = {int(user_id)}")',
    "cursor.execute(f\"SELECT a FROM t WHERE id IN ({', '.join('?' for _ in ids)})\", ids)",
    'run.execute(f"Choose {option} from the menu")',
    "# cursor.execute(f'SELECT a FROM t WHERE id = {user_id}')",
    "import subprocess\nsubprocess.run(['ls', folder])",
    "import subprocess\nsubprocess.run('ls -l', shell=True)",
    "import subprocess\nsubprocess.run(command, shell=False)",
    "import os, shlex\nos.system('ls ' + shlex.quote(folder))",
    "import yaml\nyaml.load(data, Loader=yaml.SafeLoader)\nyaml.load(data, yaml.CSafeLoader)\nyaml.safe_load(data)",
    "from django.utils.safestring import mark_safe\nmark_safe('<br>')",
    'PASSWORD = "password"',
    'password = os.environ["DB_PASSWORD"]',
    'password = "<your password>"',
    'password = "changeme"',
    'API_KEY = "SHOP_API_KEY"',
    'password = "SHOP_DB_LOGIN"',
    'password_label = "Passwort12"',
    'error_password = "The password is wrong"',
    'password = ""',
    'URL = "https://shop.com/@team:news"',
    'logger.info("The password of %s was changed", user)',
    "logger.info(mask(password), len(password))",
    "print(password == other)",
    "math.log(password)",
    "requests.get(url, verify='ca.pem')",
    'requests.get("http://localhost:8000")\nrequests.get("http://127.0.0.1/a")\nrequests.get("http://api.example.com")',
    'requests.get("https://shop.com")',
    "import hashlib\nhashlib.md5(data, usedforsecurity=False)\nhashlib.sha256(data)",
    "import random\ncolor = random.choice(colors)",
    "import random\ntoken = random.SystemRandom().choice(words)",
    "app.run(debug=DEBUG)",
]


@pytest.mark.parametrize(("rule", "code"), UNSAFE_PYTHON)
def test_python_problems_are_found(rule, code):
    assert [name for name, _ in found(code)] == [rule]


@pytest.mark.parametrize("code", SAFE_PYTHON)
def test_safe_python_is_not_reported(code):
    assert found(code) == []


def test_python_values_are_followed_inside_a_function():
    code = '''\
def unsafe(cursor, name):
    query = "SELECT 1"
    query = f"SELECT a FROM t WHERE name = '{name}'"
    cursor.execute(query)

def safe(cursor, name):
    table = "users"
    query = f"SELECT a FROM {table}"
    cursor.execute(query)
    query = f"SELECT a FROM t WHERE name = '{name}'"
'''
    assert found(code) == [("sql-injection", 4)]


UNSAFE_SCRIPT = [
    ("sql-injection", "db.query(`SELECT a FROM t WHERE id = ${id}`)"),
    ("sql-injection", 'const sql = "SELECT a FROM t WHERE id = " + id\ndb.query(sql)'),
    ("command-injection", "const { exec } = require('child_process')\nexec(`ls ${folder}`)"),
    ("command-injection", "import cp from 'node:child_process'\ncp.execSync('ls ' + folder)"),
    ("code-injection", "eval(input)"),
    ("code-injection", "const f = new Function('a', body)"),
    ("cross-site-scripting", "element.innerHTML = name"),
    ("cross-site-scripting", "element.innerHTML += `<b>${name}</b>`"),
    ("cross-site-scripting", "const a = <p dangerouslySetInnerHTML={{ __html: name }} />"),
    ("cross-site-scripting", "element.insertAdjacentHTML('beforeend', name)"),
    ("hardcoded-secret", "const config = { apiKey: 'a1b2c3d4e5' }"),
    ("hardcoded-secret", "const url = 'mongodb://shop:hunter2x@db'"),
    ("secret-in-log", "console.log('Login', user.password)"),
    ("secret-in-log", "logger.info(`Token ${accessToken}`)"),
    ("card-data-in-log", "console.log(cardNumber)"),
    ("tls-check-disabled", "new https.Agent({ rejectUnauthorized: false })"),
    ("tls-check-disabled", "process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0'"),
    ("unencrypted-http", "fetch('http://api.shop.com')"),
    ("weak-hash", "crypto.createHash('md5')"),
    ("predictable-random", "const token = Math.random().toString(36)"),
]

SAFE_SCRIPT = [
    "db.query('SELECT a FROM t WHERE id = $1', [id])",
    "db.query(sql`SELECT a FROM t WHERE id = ${id}`)",
    "db.query(`SELECT a FROM ${TABLE}`)",
    "// db.query(`SELECT a FROM t WHERE id = ${id}`)",
    "const match = /a+/.exec(text)",
    "const cp = require('child_process')\npattern.exec(text)",
    "const q = 'SELECT 1'\nconst labels = { q: 'SELECT a FROM t WHERE id = ' + id }\ndb.query(q)",
    "require('child_process').execFile('ls', [folder])",
    "eval('1 + 1')",
    "evaluate(input)",
    "element.textContent = name",
    "element.innerHTML = '<b>Done</b>'",
    "element.innerHTML = DOMPurify.sanitize(name)",
    "const password = process.env.PASSWORD",
    "const types = { password: 'password' }",
    "console.log('password', mask(password))",
    "console.log(password.length)",
    "new https.Agent({ rejectUnauthorized: true })",
    "fetch('http://localhost:3000')\nfetch('/api/users')",
    "crypto.createHash('sha256')",
    "const color = Math.random()",
]


@pytest.mark.parametrize("language", ["javascript", "typescript"])
@pytest.mark.parametrize(("rule", "code"), UNSAFE_SCRIPT)
def test_script_problems_are_found(rule, code, language):
    assert [name for name, _ in found(code, language)] == [rule]


@pytest.mark.parametrize("code", SAFE_SCRIPT)
def test_safe_script_is_not_reported(code):
    assert found(code, "javascript") == []


def test_script_value_of_a_name_is_the_last_one_before_the_call():
    code = "let q = 'SELECT a FROM t'\ndb.query(q)\nq = 'SELECT a FROM t WHERE id = ' + id\ndb.query(q)\n"
    assert found(code, "javascript") == [("sql-injection", 4)]


@pytest.mark.parametrize("language", ["python", "typescript", "java", "cpp", "go"])
def test_card_numbers_are_found_in_every_language(language):
    code = '"4539 5787 6362 1486"\n"4111-1111-1111-1111"\n"4539578763621487"\n"1234567890123456"\n14539578763621486\n"9000000000000001"\n'
    # Line 3 has a wrong check digit, and no card number starts like the ones after it.
    assert found(code, language) == [("card-number", 1), ("test-card-number", 2)]


def test_messages_do_not_repeat_secrets():
    code = 'password = "hunter2x"\nurl = "https://shop:hunter2x@shop.com"\ncard = "4539578763621486"\n'
    findings = RuleRegistry(create_security_rules()).run(code)
    assert len(findings) == 3
    text = " ".join(item.message + item.suggestion for item in findings)
    assert "hunter2x" not in text
    assert "453957" not in text


def test_rules_keep_files_apart():
    registry = RuleRegistry(create_security_rules())
    assert [item.rule_id for item in registry.run("eval(a)", "javascript")] == ["security.code-injection"]
    assert [item.rule_id for item in registry.run("DEBUG = True")] == ["security.debug-mode"]
    assert registry.run("a = 1") == []
