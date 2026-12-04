"""Every security rule has at least one positive and one negative example (meta-tested).

Secret-looking values are assembled from fragments at run time so no literal secret is
ever written to disk (secret-scanning hooks and push protection stay quiet).
"""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.security.engine import scan
from pragmatic_arch.analyzers.security.posture import posture_findings
from pragmatic_arch.analyzers.security.rules import POSTURE, RULES
from pragmatic_arch.core.fs import snapshot_from_texts


def j(*parts: str) -> str:
    """Join fragments (keeps secret-shaped literals out of the source file)."""
    return "".join(parts)


SHA = "b4ffde65f46336ab88eb53be808477a3936bae11"
RANDOM = "Q2E0A8F3B7C1D9E4aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"
PEM = j("-----BEGIN RSA ", "PRIVATE KEY-----")

Case = tuple[str, str]

CONTENT_CASES: dict[str, tuple[list[Case], list[Case]]] = {
    "SEC-SQLI-001": (
        [("app.py", 'cur.execute(f"SELECT * FROM t WHERE id = {uid}")\n')],
        [("app.py", 'cur.execute("SELECT * FROM t WHERE id = %s", (uid,))\n')],
    ),
    "SEC-SQLI-002": (
        [("repo.ts", "pool.query(\n  `SELECT * FROM t WHERE name = '${name}'`,\n);\n")],
        [("repo.ts", "pool.query(`SELECT * FROM t WHERE id = $1`, [id]);\n")],
    ),
    "SEC-SQLI-003": (
        [("db.js", 'db.query("SELECT * FROM users WHERE id = " + userId);\n')],
        [("db.js", 'db.query("SELECT * FROM users WHERE id = " + "1");\n')],
    ),
    "SEC-SQLI-004": (
        [("Repo.java", 'stmt.executeQuery("SELECT * FROM users WHERE id = " + id);\n')],
        [("Repo.java", 'stmt.executeQuery("DELETE FROM a; " + "DELETE FROM b");\n')],
    ),
    "SEC-SQLI-005": (
        [("Repo.java", 'String q = String.format("SELECT * FROM t WHERE id = %s", id);\n')],
        [("Repo.java", 'String m = String.format("Hello %s", name);\n')],
    ),
    "SEC-SQLI-006": (
        [
            (
                "M.xml",
                '<mapper namespace="x">\n<select id="f">SELECT * FROM t ORDER BY ${col}</select>\n',
            )
        ],
        [("pom.xml", "<project><version>${project.version}</version></project>\n")],
    ),
    "SEC-SQLI-007": (
        [("Repo.cs", 'var c = new SqlCommand($"SELECT * FROM T WHERE Id = {id}", conn);\n')],
        [("Repo.cs", 'var c = new SqlCommand("SELECT * FROM T WHERE Id = @id", conn);\n')],
    ),
    "SEC-SQLI-008": (
        [
            (
                "Repo.cs",
                'var r = await conn.QueryAsync<Order>($"SELECT * FROM O WHERE Id = {id}");\n',
            )
        ],
        [
            (
                "Repo.cs",
                'var r = await conn.QueryAsync<Order>("SELECT * FROM O WHERE Id = @Id", p);\n',
            )
        ],
    ),
    "SEC-SQLI-009": (
        [("repo.go", 'rows, err := db.Query(fmt.Sprintf("SELECT * FROM t WHERE id = %s", id))\n')],
        [("repo.go", 'rows, err := db.Query("SELECT * FROM t WHERE id = $1", id)\n')],
    ),
    "SEC-SQLI-010": (
        [("p.sql", "SET @sql = 'SELECT * FROM T WHERE N = ''' + @name + '''';\nEXEC(@sql);\n")],
        [("p.sql", "EXEC sp_executesql @sql, N'@name nvarchar(50)', @name;\n")],
    ),
    "SEC-SQLI-011": (
        [("f.sql", "EXECUTE 'SELECT * FROM t WHERE name = ' || name;\n")],
        [("f.sql", "EXECUTE 'SELECT * FROM t WHERE name = ' || $1 USING name;\n")],
    ),
    "SEC-XSS-001": (
        [("ui.js", "el.innerHTML = userInput;\n")],
        [("ui.js", 'el.innerHTML = "";\n')],
    ),
    "SEC-XSS-002": (
        [("C.tsx", "<div dangerouslySetInnerHTML={{ __html: html }} />\n")],
        [("C.tsx", "<div>{html}</div>\n")],
    ),
    "SEC-XSS-003": (
        [("c.ts", "this.safe = this.sanitizer.bypassSecurityTrustHtml(value);\n")],
        [("c.ts", "this.safe = this.sanitizer.sanitize(SecurityContext.HTML, value);\n")],
    ),
    "SEC-XSS-004": (
        [("ui.js", "$('#out').html(data.message);\n")],
        [("ui.js", "$('#out').text(data.message);\n")],
    ),
    "SEC-XSS-005": (
        [("t.html", "<p>{{ note.text | safe }}</p>\n")],
        [("t.html", "<p>{{ note.text }}</p>\n")],
    ),
    "SEC-XSS-006": (
        [("v.py", 'html = Markup(f"<b>{name}</b>")\n')],
        [("v.py", 'html = Markup("<b>static</b>")\n')],
    ),
    "SEC-XSS-007": (
        [("v.py", "return mark_safe(comment)\n")],
        [("v.py", 'return mark_safe("<br>")\n')],
    ),
    "SEC-XSS-008": (
        [
            (
                "app.py",
                '@app.route("/s")\n'
                'def s():\n    q = request.args.get("q")\n    return f"<p>{q}</p>"\n',
            )
        ],
        [
            (
                "app.py",
                '@app.route("/s")\ndef s():\n    q = request.args.get("q")\n    return render(q)\n',
            )
        ],
    ),
    "SEC-XSS-009": (
        [("r.py", "env = Environment(loader=loader, autoescape=False)\n")],
        [("r.py", "env = Environment(loader=loader, autoescape=True)\n")],
    ),
    "SEC-XSS-010": (
        [("page.jsp", '<p><%= request.getParameter("q") %></p>\n')],
        [("page.jsp", '<p><c:out value="${param.q}"/></p>\n')],
    ),
    "SEC-XSS-011": (
        [("t.html", '<p th:utext="${msg}"></p>\n')],
        [("t.html", '<p th:text="${msg}"></p>\n')],
    ),
    "SEC-XSS-012": (
        [("V.cshtml", "<div>@Html.Raw(Model.Bio)</div>\n")],
        [("V.cshtml", "<div>@Model.Bio</div>\n")],
    ),
    "SEC-XSS-013": (
        [("h.go", "out := template.HTML(userInput)\n")],
        [("h.go", 'out := template.HTML("<b>ok</b>")\n')],
    ),
    "SEC-PATH-001": (
        [("r.py", '@app.route("/d")\ndef d():\n    return send_file(request.args["file"])\n')],
        [
            (
                "r.py",
                '@app.route("/d")\ndef d():\n    name = secure_filename(request.args["file"])\n'
                "    return send_file(os.path.join(BASE, name))\n",
            )
        ],
    ),
    "SEC-PATH-002": (
        [("r.ts", "router.get('/files/:filePath', handler);\n")],
        [("r.ts", "router.get('/files/:fileId', handler);\n")],
    ),
    "SEC-PATH-003": (
        [("r.js", "res.sendFile(req.query.path);\n")],
        [("r.js", "res.sendFile('index.html', { root: PUBLIC });\n")],
    ),
    "SEC-PATH-004": (
        [("S.java", 'File f = new File(request.getParameter("path"));\n')],
        [("S.java", 'File f = new File(BASE, "report.csv");\n')],
    ),
    "SEC-PATH-005": (
        [
            (
                "C.java",
                "byte[] get(@RequestParam String path) {\n  return read(Paths.get(path));\n}\n",
            )
        ],
        [("C.java", "byte[] get(@RequestParam String path) {\n  return repo.find(path);\n}\n")],
    ),
    "SEC-PATH-006": (
        [("C.cs", 'IActionResult Get([FromQuery] string path) => PhysicalFile(path, "a/b");\n')],
        [("C.cs", "IActionResult Get([FromQuery] string path) => Ok(path);\n")],
    ),
    "SEC-PATH-007": (
        [("h.go", 'http.ServeFile(w, r, r.URL.Query().Get("file"))\n')],
        [("h.go", 'http.ServeFile(w, r, "static/index.html")\n')],
    ),
    "SEC-PATH-008": (
        [("nginx.conf", "location /files { autoindex on; }\n")],
        [("nginx.conf", "location /files { autoindex off; }\n")],
    ),
    "SEC-IDOR-001": (
        [
            (
                "api.py",
                '@app.route("/api/invoices/<int:invoice_id>")\ndef invoice(invoice_id):\n'
                "    if current_user_id() is None:\n        abort(401)\n"
                "    return jsonify(load_invoice(invoice_id))\n",
            )
        ],
        [
            (
                "api.py",
                '@app.route("/api/invoices/<int:invoice_id>")\ndef invoice(invoice_id):\n'
                "    inv = load_invoice(invoice_id)\n"
                "    if inv.owner_id != current_user_id():\n        abort(403)\n"
                "    return jsonify(inv)\n",
            )
        ],
    ),
    "SEC-IDOR-002": (
        [
            (
                "r.ts",
                "router.get('/orders/:id', async (req, res) => {\n"
                "  res.json(find(req.params.id));\n});\n",
            )
        ],
        [
            (
                "r.ts",
                "router.get('/orders/:id', async (req, res) => {\n"
                "  res.json(find(req.params.id, req.user.id));\n});\n",
            )
        ],
    ),
    "SEC-IDOR-003": (
        [
            (
                "C.java",
                '@GetMapping("/orders/{orderId}")\nOrder get(@PathVariable Long orderId) {}\n',
            )
        ],
        [
            (
                "C.java",
                '@PreAuthorize("isOwner(#orderId)")\n@GetMapping("/orders/{orderId}")\n'
                "Order get(@PathVariable Long orderId) {}\n",
            )
        ],
    ),
    "SEC-IDOR-004": (
        [("C.cs", '[HttpGet("orders/{id}")]\npublic Order Get(int id) => db.Orders.Find(id);\n')],
        [
            (
                "C.cs",
                '[HttpGet("orders/{id}")]\npublic Order Get(int id) => '
                "db.Orders.First(o => o.Id == id && o.Buyer == User.Identity.Name);\n",
            )
        ],
    ),
    "SEC-PUB-001": (
        [("Sec.java", "http.authorizeHttpRequests(a -> a.anyRequest().permitAll());\n")],
        [("Sec.java", "http.authorizeHttpRequests(a -> a.anyRequest().authenticated());\n")],
    ),
    "SEC-PUB-002": (
        [("Sec.java", 'a.requestMatchers("/health").permitAll();\n')],
        [("Sec.java", 'a.requestMatchers("/admin/**").hasRole("ADMIN");\n')],
    ),
    "SEC-PUB-003": (
        [("C.cs", "[AllowAnonymous]\npublic IActionResult Register() => Ok();\n")],
        [("C.cs", "[Authorize]\npublic IActionResult Me() => Ok();\n")],
    ),
    "SEC-PUB-004": (
        [("views.py", "class V(APIView):\n    permission_classes = [AllowAny]\n")],
        [("views.py", "class V(APIView):\n    permission_classes = [IsAuthenticated]\n")],
    ),
    "SEC-PUB-005": (
        [("c.ts", "@Public()\n@Get('status')\nstatus() {}\n")],
        [("c.ts", "@UseGuards(AuthGuard)\n@Get('me')\nme() {}\n")],
    ),
    "SEC-PUB-006": (
        [("application.properties", "management.endpoints.web.exposure.include=*\n")],
        [("application.properties", "management.endpoints.web.exposure.include=health,info\n")],
    ),
    "SEC-PUB-007": (
        [("Program.cs", "app.UseSwagger();\napp.UseSwaggerUI();\n")],
        [("Program.cs", "if (app.Environment.IsDevelopment())\n{\n    app.UseSwagger();\n}\n")],
    ),
    "SEC-PUB-008": (
        [("svc.yaml", "kind: Service\nspec:\n  type: LoadBalancer\n")],
        [
            (
                "svc.yaml",
                "kind: Service\nspec:\n  type: LoadBalancer\n  loadBalancerSourceRanges: []\n",
            )
        ],
    ),
    "SEC-PUB-009": (
        [("ing.yaml", "      - path: /admin\n")],
        [("ing.yaml", "      - path: /orders\n")],
    ),
    "SEC-PUB-010": (
        [("app.py", '@app.route("/debug/config")\ndef dbg():\n    return jsonify(CONFIG)\n')],
        [
            (
                "app.py",
                '@app.route("/debug/config")\n@login_required\ndef dbg():\n    return jsonify(C)\n',
            )
        ],
    ),
    "SEC-PUB-011": (
        [("app.js", "app.get('/admin/stats', handler);\n")],
        [("app.js", "app.get('/stats', handler);\n")],
    ),
    "SEC-PUB-012": (
        [("openapi.yaml", "    get:\n      security: []\n")],
        [("openapi.yaml", "    get:\n      security:\n        - bearerAuth: []\n")],
    ),
    "SEC-DOS-001": (
        [("policy.json", '{"Statement": [{"Principal": "*", "Action": "s3:PutObject"}]}\n')],
        [("policy.json", '{"Statement": [{"Principal": "*", "Action": "s3:GetObject"}]}\n')],
    ),
    "SEC-DOS-002": (
        [("gcs.tf", 'role = "roles/storage.objectCreator"\nmembers = ["allUsers"]\n')],
        [("gcs.tf", 'role = "roles/storage.objectViewer"\nmembers = ["allUsers"]\n')],
    ),
    "SEC-DOS-003": (
        [("hpa.yaml", "  maxReplicas: 200\n")],
        [("hpa.yaml", "  maxReplicas: 10\n")],
    ),
    "SEC-DOS-004": (
        [("api.py", 'limit = int(request.args.get("limit", 500000))\n')],
        [("api.py", 'limit = min(int(request.args.get("limit", 50000)), 100)\n')],
    ),
    "SEC-DOS-005": (
        [("r.js", "const limit = Number(req.query.limit);\n")],
        [("r.js", "const limit = Math.min(Number(req.query.limit), 100);\n")],
    ),
    "SEC-DOS-006": (
        [("up.py", 'def up():\n    f = request.files["file"]\n    data = f.read()\n')],
        [
            (
                "up.py",
                'app.config["MAX_CONTENT_LENGTH"] = 1024\n'
                'def up():\n    f = request.files["file"]\n    data = f.read()\n',
            )
        ],
    ),
    "SEC-DOS-007": (
        [("dep.yaml", "apiVersion: apps/v1\nspec:\n  containers:\n    - name: a\n")],
        [
            (
                "dep.yaml",
                "apiVersion: apps/v1\nspec:\n  containers:\n    - resources:\n        limits: {}\n",
            )
        ],
    ),
    "SEC-DOS-008": (
        [("fn.tf", 'resource "aws_lambda_function" "f" {\n  function_name = "f"\n}\n')],
        [
            (
                "fn.tf",
                'resource "aws_lambda_function" "f" {\n  reserved_concurrent_executions = 5\n}\n',
            )
        ],
    ),
    "SEC-CRYPT-001": (
        [("001.sql", "CREATE TABLE p (\n  card_number VARCHAR(19)\n);\n")],
        [("001.sql", "CREATE TABLE p (\n  card_last4 VARCHAR(4)\n);\n")],
    ),
    "SEC-CRYPT-002": (
        [("models.py", "    ssn = db.Column(db.String(11))\n")],
        [("models.py", "    ssn = db.Column(EncryptedType(db.String, key))\n")],
    ),
    "SEC-CRYPT-003": (
        [("schema.prisma", "  ssn String\n")],
        [("schema.prisma", "  ssn String /// @encrypted\n")],
    ),
    "SEC-CRYPT-004": (
        [("Patient.java", "@Entity\nclass Patient {\n  private String diagnosis;\n}\n")],
        [("PatientDto.java", "class PatientDto {\n  private String diagnosis;\n}\n")],
    ),
    "SEC-CRYPT-005": (
        [("db.tf", "  storage_encrypted = false\n")],
        [("db.tf", "  storage_encrypted = true\n")],
    ),
    "SEC-CRYPT-006": (
        [("c.py", "cipher = AES.new(key, AES.MODE_ECB)\n")],
        [("c.py", "cipher = AES.new(key, AES.MODE_GCM)\n")],
    ),
    "SEC-CRYPT-007": (
        [("conf/app.properties", "db.url=jdbc:postgresql://db.prod:5432/a?sslmode=disable\n")],
        [("conf/app.properties", "db.url=jdbc:postgresql://localhost:5432/a?sslmode=disable\n")],
    ),
    "SEC-LOG-001": (
        [("auth.py", 'log.info("login %s %s", user, password)\n')],
        [("auth.py", 'log.info("sent %d reminders", sent)\n')],
    ),
    "SEC-LOG-002": (
        [("app.py", 'logger.info("headers %s", request.headers)\n')],
        [("app.py", 'logger.info("path %s", request.path)\n')],
    ),
    "SEC-LOG-003": (
        [("r.js", 'console.log("body", JSON.stringify(req.body));\n')],
        [("r.js", 'console.log("id", req.params.id);\n')],
    ),
    "SEC-LOG-004": (
        [("p.ts", 'logger.info("charging", card.number, cvv);\n')],
        [("p.ts", 'logger.error("failed", (err as Error).message);\n')],
    ),
    "SEC-LOG-005": (
        [("application.properties", "logging.level.org.hibernate.SQL=DEBUG\n")],
        [("application.properties", "logging.level.org.hibernate.SQL=WARN\n")],
    ),
    "SEC-LOG-006": (
        [("app.py", "logging.basicConfig(level=logging.DEBUG)\n")],
        [("app.py", "logging.basicConfig(level=logging.INFO)\n")],
    ),
    "SEC-LOG-007": (
        [("appsettings.Production.json", '{"LogLevel": {"Default": "Debug"}}\n')],
        [("appsettings.Development.json", '{"LogLevel": {"Default": "Debug"}}\n')],
    ),
    "SEC-SUPPLY-001": (
        [("install.sh", "curl -fsSL https://get.example.com | sh\n")],
        [("install.sh", "curl -fsSLo install.sh https://get.example.com\n")],
    ),
    "SEC-SUPPLY-002": (
        [(".github/workflows/ci.yml", "    steps:\n      - uses: actions/checkout@v4\n")],
        [(".github/workflows/ci.yml", f"    steps:\n      - uses: actions/checkout@{SHA}\n")],
    ),
    "SEC-SUPPLY-003": (
        [(".github/workflows/ci.yml", "      - run: npm install\n")],
        [(".github/workflows/ci.yml", "      - run: npm ci\n")],
    ),
    "SEC-SUPPLY-004": (
        [("requirements.txt", "--extra-index-url http://pypi.internal/simple\nflask==3.0.0\n")],
        [("requirements.txt", "--index-url https://pypi.org/simple\nflask==3.0.0\n")],
    ),
    "SEC-SUPPLY-005": (
        [("requirements.txt", "--extra-index-url https://pypi.internal/simple\n")],
        [("requirements.txt", "flask==3.0.0\n")],
    ),
    "SEC-SUPPLY-006": (
        [("requirements.txt", "git+https://github.com/o/r.git@main#egg=r\n")],
        [("requirements.txt", f"git+https://github.com/o/r.git@{SHA}#egg=r\n")],
    ),
    "SEC-SUPPLY-007": (
        [("Dockerfile", "FROM python:latest\n")],
        [("Dockerfile", "FROM python:3.12-slim AS build\nFROM build\n")],
    ),
    "SEC-SUPPLY-008": (
        [("k8s/d.yaml", "        image: nginx:latest\n")],
        [("k8s/d.yaml", "        image: nginx:1.27\n")],
    ),
    "SEC-SUPPLY-009": (
        [("Dockerfile", "ADD https://example.com/tool.tgz /opt/\n")],
        [("Dockerfile", "ADD tool.tgz /opt/\n")],
    ),
    "SEC-INFRA-001": (
        [("s3.tf", '  acl = "public-read"\n')],
        [("s3.tf", '  acl = "private"\n')],
    ),
    "SEC-INFRA-002": (
        [
            (
                "sg.tf",
                'resource "aws_security_group" "web" {\n  ingress {\n    from_port = 22\n'
                '    to_port = 22\n    cidr_blocks = ["0.0.0.0/0"]\n  }\n}\n',
            )
        ],
        [
            (
                "sg.tf",
                'resource "aws_security_group" "web" {\n  ingress {\n    from_port = 443\n'
                '    to_port = 443\n    cidr_blocks = ["0.0.0.0/0"]\n  }\n}\n',
            )
        ],
    ),
    "SEC-INFRA-003": (
        [("rds.tf", "  publicly_accessible = true\n")],
        [("rds.tf", "  publicly_accessible = false\n")],
    ),
    "SEC-INFRA-004": (
        [("sql.tf", "  public_network_access_enabled = true\n")],
        [("sql.tf", "  public_network_access_enabled = false\n")],
    ),
    "SEC-INFRA-005": (
        [("pod.yaml", "      securityContext:\n        privileged: true\n")],
        [("pod.yaml", "      securityContext:\n        privileged: false\n")],
    ),
    "SEC-INFRA-006": (
        [("crb.yaml", "kind: ClusterRoleBinding\nroleRef:\n  name: cluster-admin\n")],
        [("cr.yaml", "kind: ClusterRole\nmetadata:\n  name: cluster-admin\n")],
    ),
    "SEC-INFRA-007": (
        [("pod.yaml", "        runAsUser: 0\n")],
        [("pod.yaml", "        runAsUser: 1000\n")],
    ),
    "SEC-INFRA-008": (
        [("Dockerfile", "EXPOSE 80 22\n")],
        [("Dockerfile", "EXPOSE 8022\n")],
    ),
    "SEC-INFRA-009": (
        [("proj/settings.py", "DEBUG = True\n")],
        [("proj/settings/dev.py", "DEBUG = True\n")],
    ),
    "SEC-INFRA-010": (
        [("app.py", "app.run(debug=True)\n")],
        [("app.py", "app.run(debug=False)\n")],
    ),
    "SEC-INFRA-011": (
        [("Program.cs", "app.UseDeveloperExceptionPage();\n")],
        [("Program.cs", "if (app.Environment.IsDevelopment()) app.UseDeveloperExceptionPage();\n")],
    ),
    "SEC-INFRA-012": (
        [("server.js", "app.use(cors({ origin: '*', credentials: true }));\n")],
        [("server.js", "app.use(cors({ origin: '*' }));\n")],
    ),
    "SEC-INFRA-013": (
        [("client.py", "requests.get(url, verify=False)\n")],
        [("client.py", "requests.get(url, verify=True)\n")],
    ),
    "SEC-INFRA-018": (
        [
            ("mail.py", "import smtplib\nserver = smtplib.SMTP(host, 587)\nserver.starttls()\n"),
            (
                "notify.py",
                "import smtplib\nwith smtplib.SMTP(h) as s:\n    s.starttls(keyfile=k)\n",
            ),
        ],
        [
            (
                "mail.py",
                "import smtplib, ssl\nserver = smtplib.SMTP(host, 587)\n"
                "server.starttls(context=ssl.create_default_context())\n",
            ),
            ("tls.py", "conn.starttls()\n"),
        ],
    ),
    "SEC-INFRA-014": (
        [
            (
                ".github/workflows/s.yml",
                "      - name: Scan\n        run: trivy fs .\n        continue-on-error: true\n",
            )
        ],
        [
            (
                ".github/workflows/s.yml",
                "      - name: Test\n        run: pytest\n        continue-on-error: true\n",
            )
        ],
    ),
    "SEC-PWD-001": (
        [("auth.py", "digest = hashlib.md5(password.encode()).hexdigest()\n")],
        [("auth.py", "digest = hashlib.sha1(data).hexdigest()\n")],
    ),
    "SEC-PWD-002": (
        [("auth.ts", "const h = crypto.createHash('md5').update(password).digest('hex');\n")],
        [("auth.ts", "const h = crypto.createHash('sha256').update(fileBuffer).digest('hex');\n")],
    ),
    "SEC-PWD-003": (
        [("auth.py", "stored = base64.b64encode(password.encode())\n")],
        [("auth.py", "blob = base64.b64encode(image_bytes)\n")],
    ),
    "SEC-PWD-004": (
        [("auth.js", "user.pw = btoa(password);\n")],
        [("auth.js", "const s = btoa(json);\n")],
    ),
    "SEC-PWD-005": (
        [("auth.py", "if user.password == form_password:\n    ok = True\n")],
        [
            (
                "auth.py",
                "if check_password_hash(user.password_hash, form_password):\n    ok = True\n",
            )
        ],
    ),
    "SEC-PWD-006": (
        [("auth.ts", "if (user.password === input) { ok(); }\n")],
        [("auth.ts", "if (user.password === undefined) { fail(); }\n")],
    ),
    "SEC-PWD-007": (
        [("q.sql", "SELECT id FROM users WHERE name = ? AND password = ?;\n")],
        [("q.sql", "SELECT id FROM users WHERE name = ? AND password_hash = ?;\n")],
    ),
    "SEC-PWD-008": (
        [("Sec.java", "return NoOpPasswordEncoder.getInstance();\n")],
        [("Sec.java", "return new BCryptPasswordEncoder();\n")],
    ),
    "SEC-PWD-009": (
        [("auth.py", 'SALT = "s0me-static-salt"\n')],
        [("auth.py", "salt = os.urandom(16)\n")],
    ),
    "SEC-SECRET-001": (
        [("keys/id.txt", f"{PEM}\nMIIEowIBAAKCAQEA{RANDOM[:40]}\n")],
        [("docs/keys.txt", f"{PEM}\n...\n")],
    ),
    "SEC-SECRET-002": (
        [("cfg.py", j('aws_id = "', "AK", "IA", "Q2E0A8F3B7C1D9E4", '"\n'))],
        [("cfg.py", j('aws_id = "', "AK", "IA", "IOSFODNN7", "EXAMPLE", '"\n'))],
    ),
    "SEC-SECRET-003": (
        [("cfg.py", j('aws_secret_access_key = "', RANDOM[:40], '"\n'))],
        [("cfg.py", 'aws_secret_access_key = os.environ["AWS_SECRET_ACCESS_KEY"]\n')],
    ),
    "SEC-SECRET-004": (
        [("ci.sh", j("TOKEN=", "gh", "p_", RANDOM[:36], "\n"))],
        [("ci.sh", "TOKEN=$GITHUB_TOKEN\n")],
    ),
    "SEC-SECRET-005": (
        [
            (
                "n.py",
                j(
                    'hook = "https://hooks.slack.com/services/',
                    "T01ABCDEF/B02GHIJKL/",
                    RANDOM[:24],
                    '"\n',
                ),
            )
        ],
        [("n.py", 'hook = os.environ["SLACK_WEBHOOK"]\n')],
    ),
    "SEC-SECRET-006": (
        [("pay.ts", j('const key = "', "sk", "_live_", RANDOM[:24], '";\n'))],
        [("pay.ts", j('const key = "', "pk", "_live_", RANDOM[:24], '";\n'))],
    ),
    "SEC-SECRET-007": (
        [("maps.js", j('const k = "', "AI", "za", RANDOM[:35], '";\n'))],
        [("maps.js", "const k = process.env.MAPS_KEY;\n")],
    ),
    "SEC-SECRET-008": (
        [("ai.py", j('key = "', "sk-", "ant-api03-", RANDOM[:32], '"\n'))],
        [("ai.py", 'model = "sk-learn-is-a-library-name"\n')],
    ),
    "SEC-SECRET-009": (
        [(".npmrc", j("//registry.npmjs.org/:_authToken=", "npm", "_", RANDOM[:36], "\n"))],
        [(".npmrc", "//registry.npmjs.org/:_authToken=${NPM_TOKEN}\n")],
    ),
    "SEC-SECRET-010": (
        [("k8s/d.yaml", j("  value: postgres://app:", "Gr33nhouse-Prod", "@db.prod/app\n"))],
        [("docker-compose.yml", "  DATABASE_URL: postgres://app:${PG_PASSWORD}@db/app\n")],
    ),
    "SEC-SECRET-011": (
        [("config.py", j('DB_PASSWORD = "', "Wh1sk", "ers&Paws2019", '"\n'))],
        [("config.py", 'DB_PASSWORD = os.environ.get("DB_PASSWORD", "")\n')],
    ),
    "SEC-SECRET-012": (
        [
            (
                "t.js",
                j(
                    "const t = '",
                    "eyJ",
                    "hbGciOiJIUzI1NiJ9",
                    ".eyJ",
                    "zdWIiOiIxMjM0NTY3",
                    ".",
                    RANDOM[:22],
                    "';\n",
                ),
            )
        ],
        [("t.js", "const t = req.headers.authorization;\n")],
    ),
    "SEC-SECRET-013": (
        [("C.java", 'var k = new SecretKeySpec("0123456789abcdef".getBytes(), "AES");\n')],
        [("C.java", 'var k = new SecretKeySpec(keyBytes, "AES");\n')],
    ),
    "SEC-OTHER-001": (
        [
            (
                "app.py",
                "def h():\n"
                '    tpl = "<h1>%s</h1>" % request.url\n    return render_template_string(tpl)\n',
            )
        ],
        [("app.py", 'def h():\n    return render_template_string("<h1>{{ t }}</h1>", t=t)\n')],
    ),
    "SEC-OTHER-002": (
        [("l.py", "data = yaml.load(text)\n")],
        [("l.py", "data = yaml.load(text, Loader=yaml.SafeLoader)\n")],
    ),
    "SEC-OTHER-003": (
        [("l.py", "obj = pickle.loads(blob)\n")],
        [("l.py", "obj = json.loads(blob)\n")],
    ),
    "SEC-OTHER-004": (
        [("t.py", "claims = jwt.decode(token, verify=False)\n")],
        [("t.py", 'claims = jwt.decode(token, key, algorithms=["RS256"])\n')],
    ),
    "SEC-OTHER-005": (
        [("P.cs", "settings.DtdProcessing = DtdProcessing.Parse;\n")],
        [("P.cs", "settings.DtdProcessing = DtdProcessing.Prohibit;\n")],
    ),
    "SEC-OTHER-006": (
        [("p.py", 'def proxy():\n    return requests.get(request.args["url"]).text\n')],
        [("p.py", "def proxy():\n    return requests.get(API_URL).text\n")],
    ),
    "SEC-OTHER-007": (
        [("p.js", "const r = await fetch(req.query.url);\n")],
        [("p.js", "const r = await fetch(API_URL);\n")],
    ),
    "SEC-OTHER-008": (
        [("s.py", 'subprocess.run(f"ls {path}", shell=True)\n')],
        [("s.py", 'subprocess.run(["ls", path])\n')],
    ),
    "SEC-OTHER-009": (
        [("s.js", "exec(`ls ${dir}`);\n")],
        [("s.js", "execFile('ls', [dir]);\n")],
    ),
    "SEC-OTHER-010": (
        [("e.py", "result = eval(expression)\n")],
        [("e.py", 'result = eval("1 + 1")\n')],
    ),
    "SEC-OTHER-011": (
        [("e.js", "const r = eval(code);\n")],
        [("e.js", "const r = evaluate(code);\n")],
    ),
    "SEC-OTHER-012": (
        [("h.py", "if token == expected_token:\n    ok()\n")],
        [("h.py", "if hmac.compare_digest(token, expected_token):\n    ok()\n")],
    ),
    "SEC-OTHER-013": (
        [("t.py", "reset_token = str(random.randint(100000, 999999))\n")],
        [("t.py", "reset_token = secrets.token_urlsafe(32)\n")],
    ),
}

ENV_VALUE = j("API_KEY=", "Q2E0", "A8F3B7C1", "\n")
CI = ".github/workflows/ci.yml"
Tree = dict[str, str]

POSTURE_CASES: dict[str, tuple[list[Tree], list[Tree]]] = {
    "SEC-SUPPLY-010": (
        [{"requirements.txt": "flask==3.0\n"}],
        [
            {
                "requirements.txt": "flask==3.0\n",
                ".github/dependabot.yml": "updates:\n  - package-ecosystem: pip\n",
            },
            {
                "package.json": '{"renovate": {}, "dependencies": {"a": "1"}}',
                "package-lock.json": "{}",
            },
        ],
    ),
    "SEC-SUPPLY-011": (
        [
            {
                "package.json": '{"dependencies": {"a": "1.0.0"}}',
                "package-lock.json": "{}",
                "requirements.txt": "x==1\n",
                ".github/dependabot.yml": "updates:\n  - package-ecosystem: npm\n",
            }
        ],
        [
            {
                "requirements.txt": "x==1\n",
                ".github/dependabot.yml": "updates:\n  - package-ecosystem: pip\n",
            },
            {"requirements.txt": "x==1\n", "renovate.json": "{}"},
        ],
    ),
    "SEC-SUPPLY-012": (
        [{"package.json": '{"dependencies": {"a": "1.0.0"}}'}],
        [
            {"package.json": '{"dependencies": {"a": "1.0.0"}}', "package-lock.json": "{}"},
            {"package.json": '{"name": "no-deps"}'},
            {"package.json": "not json"},
            {"package.json": "[1, 2]"},
        ],
    ),
    "SEC-SUPPLY-013": (
        [{"requirements.txt": "# deps\n\n-r base.txt\nflask\n"}],
        [
            {"requirements.txt": "flask==3.0.0\nrequests @ https://x/r.whl\n"},
            {"requirements.txt": "flask\n", "poetry.lock": ""},
            {"requirements.txt": "-c constraints.txt\nflask\n"},
        ],
    ),
    "SEC-SUPPLY-014": (
        [
            {
                "package.json": '{\n  "dependencies": {\n    "left-pad": "latest"\n  }\n}',
                "package-lock.json": "{}",
            }
        ],
        [
            {
                "package.json": '{"dependencies": {"@acme/models": "*", "b": "workspace:*"}}',
                "models/package.json": '{"name": "@acme/models"}',
                "package-lock.json": "{}",
            }
        ],
    ),
    "SEC-SUPPLY-015": (
        [{CI: "jobs: {}\n", "requirements.txt": "x==1\n"}],
        [{CI: "steps:\n  - run: pip-audit\n", "requirements.txt": "x==1\n"}, {CI: "jobs: {}\n"}],
    ),
    "SEC-INFRA-015": (
        [{CI: "jobs: {}\n", "main.tf": 'resource "x" "y" {}\n'}],
        [
            {CI: "steps:\n  - run: checkov -d .\n", "main.tf": 'resource "x" "y" {}\n'},
            {CI: "jobs: {}\n", "docker-compose.yml": "services: {}\n", "cfg.yaml": "a: 1\n"},
            {"main.tf": 'resource "x" "y" {}\n'},
        ],
    ),
    "SEC-INFRA-016": (
        [
            {"Dockerfile": 'FROM python:3.12\nCMD ["python"]\n'},
            {"Dockerfile": "FROM python:3.12\nUSER root\n"},
            {"Dockerfile": "FROM node:20 AS base\nFROM base\nRUN npm ci\n"},
        ],
        [
            {"Dockerfile": 'FROM python:3.12\nUSER app\nCMD ["python"]\n'},
            {"Dockerfile": "FROM node:20 AS base\nUSER node\nFROM base\n"},
            {"Dockerfile": "FROM gcr.io/distroless/python3:nonroot\n"},
            {"Dockerfile": "# no instructions\n"},
        ],
    ),
    "SEC-INFRA-017": (
        [{"Dockerfile": "FROM python:3.12\nUSER app\nCOPY . .\n"}],
        [
            {"Dockerfile": "FROM python:3.12\nUSER app\nCOPY . .\n", ".dockerignore": ".env\n"},
            {"Dockerfile": "FROM python:3.12\nUSER app\nCOPY app/ /app/\n"},
        ],
    ),
    "SEC-SECRET-014": (
        [{".env": ENV_VALUE}],
        [
            {".env": ENV_VALUE, ".gitignore": ".env\n"},
            {".env": "API_KEY=changeme\n", ".gitignore": "node_modules\n"},
            {".env.example": ENV_VALUE, ".gitignore": ".env\n"},
        ],
    ),
    "SEC-SECRET-015": (
        [{".env.example": "API_KEY=\n"}, {".env.example": "API_KEY=\n", ".gitignore": "dist\n"}],
        [{".env.example": "API_KEY=\n", ".gitignore": ".env*\n"}, {"app.py": "x = 1\n"}],
    ),
    "SEC-DOS-009": (
        [{"app.py": "from flask import Flask\n", "README.md": "docs\n"}],
        [
            {"app.py": "from flask import Flask\nfrom flask_limiter import Limiter\n"},
            {"lib.py": "def f():\n    return 1\n"},
        ],
    ),
    "SEC-OTHER-014": (
        [{CI: "jobs: {}\n"}],
        [{CI: "steps:\n  - uses: github/codeql-action/analyze@v3\n"}, {"app.py": "x = 1\n"}],
    ),
}


def _ids(path: str, text: str) -> set[str]:
    return {f.rule_id for f in scan(path, text, min_precision="L")}


def _posture_ids(tree: Tree) -> set[str]:
    return {f.rule_id for f in posture_findings(snapshot_from_texts(tree), None)}


def test_every_rule_has_a_positive_and_a_negative_case() -> None:
    content = {r.id for r in RULES if r.check != POSTURE}
    posture = {r.id for r in RULES if r.check == POSTURE}
    assert set(CONTENT_CASES) == content
    assert set(POSTURE_CASES) == posture
    for positives, negatives in (*CONTENT_CASES.values(), *POSTURE_CASES.values()):
        assert positives
        assert negatives


@pytest.mark.parametrize(
    ("rule_id", "path", "text"),
    [(rid, p, t) for rid, (pos, _) in CONTENT_CASES.items() for p, t in pos],
)
def test_content_rule_fires_on_its_positive_example(rule_id: str, path: str, text: str) -> None:
    assert rule_id in _ids(path, text)


@pytest.mark.parametrize(
    ("rule_id", "path", "text"),
    [(rid, p, t) for rid, (_, neg) in CONTENT_CASES.items() for p, t in neg],
)
def test_content_rule_is_silent_on_its_negative_example(rule_id: str, path: str, text: str) -> None:
    assert rule_id not in _ids(path, text)


@pytest.mark.parametrize(
    ("rule_id", "tree"),
    [(rid, tree) for rid, (pos, _) in POSTURE_CASES.items() for tree in pos],
)
def test_posture_rule_fires_on_its_positive_repository(rule_id: str, tree: Tree) -> None:
    assert rule_id in _posture_ids(tree)


@pytest.mark.parametrize(
    ("rule_id", "tree"),
    [(rid, tree) for rid, (_, neg) in POSTURE_CASES.items() for tree in neg],
)
def test_posture_rule_is_silent_on_its_negative_repository(rule_id: str, tree: Tree) -> None:
    assert rule_id not in _posture_ids(tree)
