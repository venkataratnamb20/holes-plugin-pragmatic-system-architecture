# Injection: XSS, SQL injection and other injection

## 8. Cross-site scripting — category `xss`

**Scenario.** An e-commerce site lets customers write product reviews. One review contains
a script; it is stored and runs in the browser of every visitor who opens the product
(stored XSS — the more dangerous kind). Separately, a phishing email carries a link whose
search query holds a script that the results page echoes back (reflected XSS).

**Why it happens.** User text is stored or reflected without validation and rendered raw;
internal users are assumed trustworthy, so back-office tools skip the rules.

**Prevention.**
- Validate every user-definable input with the strictest rules each case allows (length,
  character set, format; value objects help — Step 7).
- Encode output when rendering: HTML-encode so `<` becomes `&lt;` and the browser shows
  text instead of running it. Keep the framework's auto-escaping on.
- Apply zero trust: internal apps follow the same rules, because internal accounts and
  laptops get compromised.
- Plugin additions: a Content-Security-Policy header and `HttpOnly` cookies limit the
  damage when something slips through.

**Misconception.** "Only our staff use this screen, so XSS cannot happen."

**What `pa` flags.** Raw-HTML sinks — `innerHTML`/`outerHTML`, `insertAdjacentHTML`,
`document.write`, `eval`, React `dangerouslySetInnerHTML`, Vue `v-html`, Angular
`bypassSecurityTrust*`, Svelte `{@html}`, Jinja `|safe` or autoescape off, Django
`mark_safe`, `render_template_string` with request data, JSP `<%= request.getParameter`,
Thymeleaf `th:utext`, Razor `Html.Raw`. Presence is high precision; exploitability needs a
data-flow check, and a sanitiser nearby (DOMPurify, bleach, sanitize-html, Jsoup.clean,
HtmlSanitizer) lowers it to medium.

**Verify by hand.** Trace the sink's value back to its source. Constant or
server-generated → false positive (suppress with a reason). User-controlled → finding.

## 9. SQL injection — category `sql-injection`

**Scenario.** A banking API builds `SELECT … WHERE customer_id = ` + the request's
`customerId`. An attacker sends a value with a quote, a semicolon, a second statement
(e.g. one that truncates a table or reads another table) and a comment marker for the
rest. The database runs it all.

**Why it happens.** Usually lack of knowledge rather than oversight. Stored procedures that
build dynamic SQL from their arguments have exactly the same problem.

**Prevention.**
- Always use bound parameters; they are never parsed as SQL.
- Inside stored procedures, parameterise the dynamic SQL too (`sp_executesql` with
  parameters, `EXECUTE … USING`, `format()` with `%I`/`%L`).
- Dynamic identifiers (sort column, table name) come from an allowlist, never from input.

**Misconception.** "We use stored procedures, so we are safe." Concatenation inside a
procedure is as injectable as in application code.

**What `pa` flags (high precision when a non-literal is concatenated or interpolated).**
Python `execute`/`raw`/`text` with f-strings, `%` or `.format` on SQL; JS/TS template
literals with `${}` passed to `query`, `raw`, `$queryRawUnsafe`; Java string concatenation
in `executeQuery`/`prepareStatement`/`createNativeQuery`, MyBatis `${}`; C# interpolated
or concatenated `SqlCommand`, `CommandText`, `FromSqlRaw`, Dapper calls; T-SQL `EXEC(@sql)`
and PL/pgSQL `EXECUTE '…' ||` without `USING`. Literal-to-literal concatenation is not
flagged. Safe forms: Prisma's tagged `$queryRaw`, EF `FromSqlInterpolated`, `#{}` in
MyBatis.

**Fix sketch.**
```python
cursor.execute(
    "SELECT * FROM transactions WHERE customer_id = %s", (customer_id,)
)
```

## Other injection — category `security-other` (plugin addition)

Not covered by the book's Step 8 list; the scanner reports them with a CWE so they are not
lost: server-side template injection (templates built from input), XXE (XML parsers with
external entities on), unsafe YAML loading (`yaml.load` without a safe loader), JWT
verification that accepts `alg: none` or skips signature checks, and SSRF (server-side
fetches of user-supplied URLs). Treat them like the book's issues: four parts, verify,
fix, test.

## Questions to ask

- Where is user content rendered as HTML, and is encoding ever bypassed?
- Are internal and admin tools held to the same validation and encoding rules?
- Is any SQL concatenated or interpolated — including stored procedures, migrations, admin
  scripts and reports?
- Where do dynamic identifiers come from?

## ADR candidates

- "All SQL uses bound parameters; dynamic identifiers come from allowlists"
- "Framework auto-escaping stays on; raw HTML only through the approved sanitiser"
