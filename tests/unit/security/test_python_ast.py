"""Unit tests for the Python AST detectors and their taint model (python_ast.py)."""

from __future__ import annotations

import ast

import pytest

from pragmatic_arch.analyzers.security import python_ast as pa
from pragmatic_arch.analyzers.security.source import make_source
from pragmatic_arch.core.model import Severity

ALL = pa.AST_RULE_IDS


def hits(text: str, wanted: frozenset[str] = ALL, path: str = "app.py") -> list[tuple[str, int]]:
    return sorted((h.rule_id, h.line) for h in pa.ast_hits(make_source(path, text), wanted))


def rules(text: str, wanted: frozenset[str] = ALL) -> set[str]:
    return {rule for rule, _ in hits(text, wanted)}


def precisions(text: str, rule: str) -> list[str | None]:
    return [h.precision for h in pa.ast_hits(make_source("a.py", text), ALL) if h.rule_id == rule]


def test_dotted_names_and_route_metadata() -> None:
    assert pa.dotted(ast.parse("get_db().cursor().execute", mode="eval").body) == "?.execute"
    tree = ast.parse(
        "@cache\n@app.route\n@bp.route(PATH)\n@router.get('/u/{user_id}/<path:p>')\ndef f(): pass\n"
    )
    func = tree.body[0]
    assert isinstance(func, ast.FunctionDef)
    route = pa.route_of(func)
    assert route is not None
    assert (route.path, dict(route.params), route.fastapi) == (
        "/u/{user_id}/<path:p>",
        {"user_id": "", "p": "path"},
        True,
    )
    plain = ast.parse("def g(): pass\n").body[0]
    assert isinstance(plain, ast.FunctionDef)
    assert pa.route_of(plain) is None


def test_module_scope_has_no_identifiers_or_strings() -> None:
    module = pa.build_scopes(ast.parse("x = 'a'\n"))[0]
    assert module.node is None
    assert module.identifiers == frozenset()
    assert module.strings == ()


def test_unparseable_text_uses_the_regex_fallbacks() -> None:
    text = (
        'print "python 2"\n'
        'cur.execute(f"SELECT {x}")\n'
        "# app.run(debug=True)\n"
        "app.run(debug=True)\n"
        "data = yaml.load(s, Loader=yaml.SafeLoader)\n"
        "data = yaml.load(s)\n"
    )
    assert hits(text) == [("SEC-INFRA-010", 4), ("SEC-OTHER-002", 6), ("SEC-SQLI-001", 2)]
    assert hits(text, frozenset({"SEC-SQLI-001"})) == [("SEC-SQLI-001", 2)]
    assert pa.parse("x = 1\x00") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('q = "SELECT * FROM t WHERE id = " + uid\ncur.execute(q)\n', True),
        ('cur.execute("DELETE FROM t WHERE id = %s" % (1, 2))\n', False),
        ('cur.execute("SELECT * FROM t WHERE a = {}".format(a))\n', True),
        ('cur.execute("SELECT * FROM t WHERE a = {}".format("x"))\n', False),
        ('session.execute(text(f"SELECT * FROM t WHERE a = {a}"))\n', True),
        ('label = text(f"Hello {name} from home")\n', False),
        ("cur.execute(a + b)\n", False),
        ('cur.execute(f"SELECT * FROM t WHERE a = {1}")\n', False),
        ('cur.execute(f"Hello {name}")\n', False),
        ("cur.execute()\n", False),
        ('q = "SELECT 1"\ncur.execute(q)\n', False),
    ],
)
def test_sql_injection_variants(text: str, expected: bool) -> None:
    assert ("SEC-SQLI-001" in rules(text)) is expected


_DEEP_CHAIN = "".join(f"    a{i} = a{i - 1}\n" if i else "    a0 = 'x'\n" for i in range(12))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # dynamic pieces: parameters, request data, calls, lower-case attributes
        ("def f(c, name):\n    c.execute(f\"SELECT * FROM t WHERE n = '{name}'\")\n", True),
        ('def f(c, uid):\n    c.execute("SELECT * FROM u WHERE id=%s" % uid)\n', True),
        ('def f(c, uid):\n    c.execute("SELECT * FROM u WHERE id={}".format(uid))\n', True),
        ('def f(c, uid):\n    sql = f"DELETE FROM u WHERE id={uid}"\n    c.execute(sql)\n', True),
        ('def f(c):\n    c.execute(f"SELECT * FROM {get_table()}")\n', True),
        ('def f(self):\n    self.c.execute(f"SELECT * FROM {self.table}")\n', True),
        ('def f(c, TABLE):\n    c.execute(f"SELECT * FROM {TABLE}")\n', True),
        ('def f(c, *cols):\n    c.execute(f"SELECT {cols} FROM t")\n', True),
        ('def f(c):\n    c.execute(f"SELECT * FROM {table}")\n', True),
        ('def f(c, k):\n    t = k\n    t = t.lower()\n    c.execute(f"SELECT * FROM {t}")\n', True),
        ('def f(c):\n    a = b\n    b = a\n    c.execute(f"SELECT * FROM {a}")\n', True),
        ('def f(c):\n    c.execute(f"SELECT * FROM t WHERE a = {lambda: 1}")\n', True),
        (
            "def f(c, ids):\n"
            "    c.execute(f\"SELECT * FROM t WHERE id IN ({', '.join(str(i) for i in ids)})\")\n",
            True,
        ),
        ("def f(c, p):\n" + _DEEP_CHAIN + '    c.execute(f"SELECT * FROM {a11}")\n', True),  # noqa: S608
        # constant pieces: UPPER_CASE names, class constants, constant loops, safe calls
        ("TABLE = 'users'\ndef f(c):\n    c.execute(f\"SELECT * FROM {TABLE}\")\n", False),
        (
            "class R:\n    _T = 'billing.invoices'\n    def f(self):\n"
            '        self.c.execute(f"UPDATE {self._T} SET a = ? WHERE id = ?", (1, 2))\n',
            False,
        ),
        (
            "S = ('a', 'b')\ndef f(c):\n    for s in S:\n"
            '        c.execute(f"CREATE TABLE IF NOT EXISTS {s}.m (v TEXT)")\n'
            '        c.execute(f"SELECT v FROM {s}.m")\n',
            False,
        ),
        (
            "def f(c):\n    for s, t in [('a', 'b'), ('c', 'd')]:\n"
            "        c.execute(f\"SELECT name FROM {s}.x WHERE type = 'table'\")\n",
            False,
        ),
        ("def f(c):\n    t = 'users'\n    c.execute(f\"SELECT * FROM {t}\")\n", False),
        (
            "def f(c, ids):\n    marks = ', '.join('?' for _ in ids)\n"
            '    c.execute(f"SELECT * FROM t WHERE id IN ({marks})", ids)\n',
            False,
        ),
        (
            "def f(c, ids):\n"
            '    c.execute("SELECT * FROM t WHERE id IN ("'
            " + ','.join(['?'] * len(ids)) + \")\")\n",
            False,
        ),
        (
            "def f(c, ids):\n    c.execute(f\"SELECT * FROM t WHERE id IN ({'?' * len(ids)})\")\n",
            False,
        ),
        ('def f(c, n):\n    c.execute(f"SELECT * FROM {quote_ident(n)} LIMIT {int(n)}")\n', False),
        (
            "COLS = ('a', 'b')\ndef f(c):\n    c.execute(f\"SELECT {', '.join(COLS)} FROM t\")\n",
            False,
        ),
        (
            "COLS = ('a', 'b')\ndef f(c):\n"
            "    c.execute(f\"UPDATE t SET {', '.join(f'{k} = ?' for k in COLS)}\")\n",
            False,
        ),
        (
            "def f(c, desc):\n    order = 'DESC' if desc else 'ASC'\n"
            '    c.execute(f"SELECT * FROM t ORDER BY a {order}")\n',
            False,
        ),
        (
            "SORTS = {'a': 'n'}\n"
            'def f(c, k):\n    c.execute(f"SELECT * FROM t ORDER BY {SORTS[k]}")\n',
            False,
        ),
        ("def f(c):\n    c.execute(\"SELECT * FROM t WHERE a IN %s\" % ({'x', 'y'},))\n", False),
        ('def f(c):\n    c.execute(f"SELECT * FROM {str(cfg.SCHEMA).upper()}.t")\n', False),
        ('c.execute(f"SELECT * FROM {DB_SCHEMA}.t")\n', False),
    ],
)
def test_sql_injection_ignores_constant_interpolation(text: str, expected: bool) -> None:
    assert ("SEC-SQLI-001" in rules(text)) is expected


def test_constant_names_are_memoised_and_bounded() -> None:
    tree = ast.parse("def f(c, k):\n    t = 'x'\n    u = t\n    v = k\n")
    _, scope = pa.build_scopes(tree)
    assert scope.parameters == frozenset({"c", "k"})
    assert not scope.constant_name("t", depth=pa._CONSTANT_DEPTH)  # too deep to follow
    assert scope.constant_name("u")
    assert scope._constant_memo == {"u": True, "t": True}
    assert scope.constant_name("u")  # answered from the memo
    assert not scope.constant_name("v")
    (module,) = pa.build_scopes(ast.parse("x = 1\n"))
    assert module.parameters == frozenset()
    assert not module.constant_name("missing")


def test_long_concatenations_do_not_exhaust_the_stack() -> None:
    chain = "+ q " * 3000
    text = f'cursor.execute("SELECT * FROM t WHERE a=" {chain})\n'  # noqa: S608
    assert hits(text) == [(pa.SQLI, 1)]


def test_reflected_xss_variants() -> None:
    route = '@app.route("/s")\ndef s():\n    q = request.args["q"]\n'
    assert "SEC-XSS-008" in rules(route + "    return make_response(f'<b>{q}</b>')\n")
    assert "SEC-XSS-008" in rules(route + "    return '<b>' + q + '</b>', 200\n")
    assert "SEC-XSS-008" not in rules(route + "    return f'plain {q}'\n")
    assert "SEC-XSS-008" not in rules(route + "    return\n")
    assert "SEC-XSS-008" not in rules("def s(q):\n    return f'<b>{q}</b>'\n")


def test_path_traversal_variants() -> None:
    fastapi = '@app.get("/f")\ndef f(name: str):\n    return Path(name).read_text()\n'
    assert precisions(fastapi, "SEC-PATH-001") == ["M"]
    direct = '@app.route("/f")\ndef f():\n    return open(request.args["p"]).read()\n'
    assert precisions(direct, "SEC-PATH-001") == ["H"]
    int_param = '@app.route("/f/<int:fid>")\ndef f(fid):\n    return open(f"/d/{fid}").read()\n'
    assert precisions(int_param, "SEC-PATH-001") == []
    safe = '@app.get("/f")\ndef f(name: str):\n    return open(os.path.realpath(name))\n'
    assert precisions(safe, "SEC-PATH-001") == []
    assert precisions("def f():\n    return Path().read_text()\n", "SEC-PATH-001") == []
    assert precisions("def f():\n    return open()\n", "SEC-PATH-001") == []


def test_taint_propagates_through_assignments_loops_and_unpacking() -> None:
    text = (
        '@app.post("/x")\n'
        "def x(db, request):\n"
        "    body = request.json\n"
        "    a, b = body['a'], body['b']\n"
        "    c: str = a\n"
        "    c += b\n"
        "    for item in request.args.getlist('i'):\n"
        "        (d := item)\n"
        "    e, f = request.form\n"
        "    return open(c), open(d), open(e)\n"
    )
    assert precisions(text, "SEC-PATH-001") == ["M", "M", "M"]


def test_idor_precision_and_ownership_signals() -> None:
    base = '@app.route("/a/<int:item_id>")\n'
    staff = base + "def a(item_id):\n    return load(item_id)\n"
    assert precisions(staff, "SEC-IDOR-001") == ["L"]
    scoped_sql = base + (  # noqa: S608
        "def a(item_id):\n    if session.get('u') is None:\n        abort(401)\n"
        "    return db.q('SELECT * FROM t WHERE id = %s AND owner_id = %s', (item_id, 1))\n"
    )
    assert precisions(scoped_sql, "SEC-IDOR-001") == []
    passed = base + "def a(item_id):\n    return load(item_id, owner_id=current_user.id)\n"
    assert precisions(passed, "SEC-IDOR-001") == []
    policy = base + "def a(item_id):\n    authorize(item_id)\n    return load(item_id)\n"
    assert precisions(policy, "SEC-IDOR-001") == []
    decorated = base + "@permission_required('x')\ndef a(item_id):\n    return load(item_id)\n"
    assert precisions(decorated, "SEC-IDOR-001") == []
    unused = base + "def a(item_id):\n    return 'ok'\n"
    assert precisions(unused, "SEC-IDOR-001") == []
    slug = '@app.route("/a/<slug>")\ndef a(slug):\n    return load(slug)\n'
    assert precisions(slug, "SEC-IDOR-001") == []


def test_unbounded_upload_variants() -> None:
    assert "SEC-DOS-006" in rules("def up():\n    return request.files['f'].read()\n")
    other = "def up():\n    fh = open('x')\n    return fh.read(), fh.read(10)\n"
    assert "SEC-DOS-006" not in rules(other)


def test_ops_routes() -> None:
    open_route = '@app.route("/internal/jobs")\ndef jobs():\n    return run_all()\n'
    found = [h.severity for h in pa.ast_hits(make_source("a.py", open_route), ALL)]
    assert found == [Severity.MEDIUM]
    token = (
        '@app.route("/admin/stats")\ndef stats():\n'  # noqa: S105
        "    if request.headers.get('X-Token') != TOKEN:\n        abort(403)\n    return 1\n"
    )
    assert "SEC-PUB-010" not in rules(token)
    assert "SEC-PUB-010" not in rules('@app.route("/health")\ndef h():\n    return 1\n')


def test_logging_variants() -> None:
    assert precisions("print('pw', password)\n", "SEC-LOG-001") == ["M"]
    assert precisions("app.logger.debug(request.cookies)\n", "SEC-LOG-002") == ["H"]
    body = "def f():\n    content = request.get_json()\n    print(content)\n"
    assert precisions(body, "SEC-LOG-002") == ["L"]
    assert precisions("self.audit_log.info({'token': t})\n", "SEC-LOG-001") == ["H"]
    assert precisions("metrics.info(password)\n", "SEC-LOG-001") == []
    assert hits("log.info(password)\n", frozenset({"SEC-LOG-002"})) == []
    assert hits("log.info('x')\n", frozenset({"SEC-LOG-001"})) == []


def test_debug_run_requires_literal_true() -> None:
    assert "SEC-INFRA-010" not in rules("app.run(debug=DEBUG)\napp.run(port=5)\nrun(debug=True)\n")


def test_password_hashing_variants() -> None:
    assert precisions("h = hashlib.new('md5', password.encode())\n", "SEC-PWD-001") == ["H"]
    assert precisions("h = hashlib.sha256(salt + password)\n", "SEC-PWD-001") == ["M"]
    assert precisions("h = md5(password)\n", "SEC-PWD-001") == ["H"]
    assert precisions("h = other.md5(password)\n", "SEC-PWD-001") == []
    assert precisions("h = hashlib.new(algo, password)\n", "SEC-PWD-001") == []
    assert hits("e = base64.b64encode(pwd)\n", frozenset({"SEC-PWD-001"})) == []
    assert hits("e = hashlib.md5(pwd)\n", frozenset({"SEC-PWD-003"})) == []


def test_plaintext_password_variants() -> None:
    assert "SEC-PWD-005" in rules("if 'admin123' == user.password:\n    pass\n")
    assert "SEC-PWD-005" in rules("ok = user['password'] != submitted\n")
    assert "SEC-PWD-005" not in rules("if user.password is None:\n    pass\n")
    assert "SEC-PWD-005" not in rules("if user.password == '':\n    pass\n")
    assert "SEC-PWD-005" not in rules("if user.password == hash_pw(x):\n    pass\n")
    assert "SEC-PWD-005" not in rules("if password != confirm_password:\n    pass\n")
    assert "SEC-PWD-005" not in rules("if len(password) < 8:\n    pass\n")
    assert "SEC-PWD-005" in rules("u = User.objects.get(name=n, password=p)\n")
    assert "SEC-PWD-005" not in rules("u = User.objects.get(password=make_password(p))\n")
    assert "SEC-PWD-005" not in rules("u = q.filter_by(password=None, **kw)\n")
    assert "SEC-PWD-005" not in rules("u = q.update(password=p)\n")


def test_template_injection_variants() -> None:
    assert "SEC-OTHER-001" in rules("t = jinja2.Template(request.args['t'])\n")
    assert "SEC-OTHER-001" in rules("t = env.from_string('<b>' + name)\n")
    assert "SEC-OTHER-001" not in rules("t = env.from_string(TEMPLATE)\n")
    assert "SEC-OTHER-001" not in rules("t = render_template_string()\n")


def test_yaml_loader_variants() -> None:
    assert "SEC-OTHER-002" in rules("yaml.unsafe_load(s)\n")
    assert "SEC-OTHER-002" in rules("yaml.load_all(s, Loader=yaml.FullLoader)\n")
    assert "SEC-OTHER-002" not in rules("yaml.load(s, yaml.CSafeLoader)\n")
    assert "SEC-OTHER-002" not in rules("json.load(s)\n")


def test_ssrf_variants() -> None:
    route = '@app.route("/p")\ndef p():\n    u = request.args["u"]\n'
    assert "SEC-OTHER-006" in rules(route + "    return requests.request('GET', u)\n")
    assert "SEC-OTHER-006" in rules(route + "    return httpx.get(url=u)\n")
    assert "SEC-OTHER-006" in rules(route + "    return urlopen(u)\n")
    assert "SEC-OTHER-006" not in rules(route + "    return session.get(u)\n")


def test_shell_and_eval_variants() -> None:
    assert "SEC-OTHER-008" in rules("os.system(cmd)\n")
    assert "SEC-OTHER-008" not in rules("os.system('ls')\n")
    assert "SEC-OTHER-008" not in rules("subprocess.run(cmd)\n")
    assert "SEC-OTHER-008" not in rules("subprocess.run(cmd, shell=flag)\n")
    assert "SEC-OTHER-008" not in rules("os.system()\n")
    assert "SEC-OTHER-010" in rules("exec(code)\n")
    assert "SEC-OTHER-010" not in rules("exec()\nruntime.eval(code)\n")


def test_pruning_skips_functions_without_relevant_lines() -> None:
    text = "def quiet():\n    return 1\n\ndef loud():\n    return eval(code)\n"
    scopes = pa.build_scopes(ast.parse(text), [5])
    assert [s.node.name for s in scopes if s.node is not None] == ["loud"]


def test_identifiers_skip_non_string_keys_and_read_keyword_names() -> None:
    assert precisions("log.info(rows[0], extra=dict(password=p))\n", "SEC-LOG-001") == ["H"]
    plain = '@app.route("/f/<name>")\ndef f(name):\n    return open(name)\n'
    assert precisions(plain, "SEC-PATH-001") == ["M"]
