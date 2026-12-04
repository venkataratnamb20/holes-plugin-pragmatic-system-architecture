# Access control: IDOR, unnecessary public endpoints, file paths as parameters

Each issue: scenario → why it happens → prevention → misconception, then what `pa` flags and
how to verify by hand. Regex designs and precision tiers are plugin additions.

## 1. Insecure direct object reference (IDOR) — category `idor`

**Scenario.** An invoicing SaaS serves `/companies/{companyId}/invoices` to logged-in
users. A user changes the company ID in the URL and reads another tenant's invoices.

**Why it happens.** The handler loads the resource by ID and only checks that *someone* is
logged in. The team trusts hard-to-guess IDs, or assumes nobody will edit a URL.

**Prevention.**
- Check every request against the caller's permissions for that specific resource.
- Enforce it in one place the team cannot forget: a policy or authorization handler, a
  middleware, or a repository-level tenant filter that every query passes through.
- Answer with 401 (book), 403 (more precise) or 404 (hides existence); pick one per API and
  test it.
- Add a cross-tenant test per resource: user A requests B's ID and is refused.

**Misconception.** "Our IDs are UUIDs, nobody can guess them." IDs leak through other
surfaces: a public job page showing a company ID, share links, emails, logs, browser
history. Obscurity is not authorization.

**What `pa` flags (medium/low precision — always verify).** Routes with an `{id}`-style
parameter whose handler loads by ID (`get`, `findById`, `FindAsync`, `get_object_or_404`,
…) without referencing the principal, tenant, owner or a permission call, and without an
authorization decorator or attribute (`@PreAuthorize`, `[Authorize(Policy…)]`,
`Depends(auth…)`, `@UseGuards`).

**Verify by hand.**
1. Follow the ID from the route to the data access. Is the query scoped by tenant or owner?
2. Look for a global filter (ORM query filter, row-level security, middleware) that makes
   the local check unnecessary; if present, mark the finding as a false positive with a
   `pa-ignore` reason naming the filter.
3. Look for a test where another tenant is refused. No test → recommend one.

**Fix sketch (framework-neutral).**
```python
def get_invoice(company_id: str, invoice_id: str, principal: Principal) -> Invoice:
    if not principal.can_access_company(company_id):      # per-resource check
        raise Forbidden()
    return invoices.get(company_id=company_id, invoice_id=invoice_id)  # scoped query
```

## 3. Unnecessary public endpoints — category `unnecessary-public-endpoint`

**Scenario.** A job portal exposes an anonymous job-listing endpoint that runs heavy
queries. Someone scripts it at high volume: costs rise, the site slows, and business logic
(e.g. free promotions) is abused.

**Why it happens.** "Public" gets read as "no limits". Endpoints meant only for the
company's own anonymous front-end are left open to the whole internet; admin, metrics,
Swagger or actuator surfaces ship enabled.

**Prevention.**
- Ask for each anonymous endpoint: must the whole world call it (a weather API), or only
  our own apps' anonymous users? Most are the latter.
- Gate those with an API key per client app: the key lives in a key vault, the client sends
  it in a custom header, the API or gateway compares it and answers 401 on mismatch.
- Plugin additions: compare keys in constant time, rotate them, and pair the key with rate
  limiting — a key shipped inside a client app is a throttle and attribution tool, not a
  strong secret.
- Pay most attention to heavy or expensive anonymous endpoints; remove ops surfaces from
  the internet.

**Misconception.** "It's public, so it needs no protection." Public means unauthenticated,
not unlimited or uncontrolled.

**What `pa` flags.** An inventory of anonymous routes (`[AllowAnonymous]`, `permitAll()`,
`AllowAny`, `@Public()`, OpenAPI `security: []`) — inventory, not violations; high
precision for a catch-all `permitAll` on every path, actuator `exposure.include=*`, and API
keys compared with string literals; medium for Swagger or developer pages outside a
development guard and LoadBalancer services without source ranges.

**Verify by hand.** For each anonymous route: who calls it, is it heavy (DB or downstream
calls), is it gated by key or rate limit? Registration, login and email-confirmation
endpoints are legitimately anonymous — record them in the register, don't flag them.

**Public-endpoint register (row).**

| Method + route | Why public | Expected callers | Cost (light/heavy) | Protection (key / rate limit / WAF / CDN) | Last review |
|---|---|---|---|---|---|

## 4. Full file path as an endpoint parameter — category `path-traversal`

**Scenario.** A product catalogue serves photos via `?fullpath=C:\photos\1.jpg`. An attacker
asks for `?fullpath=C:\app\appsettings.json` and reads configuration and secrets.

**Why it happens.** A generic "fetch any file" helper is convenient and gets reused
everywhere; files live on the VM's disk.

**Prevention.**
- Never accept a path or file name from the request. Look files up by ID
  (`/products/1/photos/1`) so only known files can be returned.
- Better still, keep files in object storage (S3, GCS, Azure Blob) with its own access
  control, and hand out short-lived links.

**Misconception.** "One reusable retrieve-any-file helper is good engineering." It is a
traversal hole shared by every caller.

**What `pa` flags (high precision when direct).** Request-derived values (query, form,
route parameters named path/file/dir/folder) flowing into file sinks (`open`, `send_file`,
`FileResponse`, `res.sendFile`, `fs.readFile`, `new File`, `File.ReadAllBytes`,
`PhysicalFile`) without normalisation plus a base-directory check. Notes:
- `path.join(root, input)` and `Path.Combine(root, input)` do **not** sanitise; an absolute
  `input` wins.
- Safe patterns: resolve the full path and check it starts with the root; or keep only the
  file name; or a framework helper built for this (`send_from_directory`, `safe_join`).

**Fix sketch.**
```python
def photo(product_id: int, photo_id: int) -> bytes:
    record = photos.get(product_id=product_id, photo_id=photo_id)   # known file only
    return storage.read(record.object_key)                           # object storage
```

## Questions to ask

- Does every ID-taking endpoint check access to *that* resource? Where is it enforced?
- Which IDs appear on anonymous surfaces?
- Is there a cross-tenant test per resource?
- Why is each anonymous endpoint public; which ones are expensive; where is the key kept?
- Are admin, metrics, Swagger or actuator endpoints reachable from the internet?
- Does any parameter carry a path? Are files on the VM or in object storage?
