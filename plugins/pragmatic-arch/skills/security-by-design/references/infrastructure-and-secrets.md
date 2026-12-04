# Infrastructure misconfiguration and secret leakage

## 10. Infrastructure misconfiguration — category `infra-misconfiguration`

**Scenario.** A cloud-drive startup creates storage by clicking through the console; the
provider default leaves it publicly reachable. An access key leaks through a chat message
and someone looking over a shoulder; attackers use it for mass uploads. Separately, an
internal VM has RDP open to the whole internet.

**Why it happens.** Manual changes, insecure provider defaults (they favour convenience),
no analyzer in the pipeline, and small teams owning infrastructure on the side.

**Prevention.**
- **Fully automated (infrastructure as code)**: add an IaC analyzer to the pipeline that
  **breaks the build** on insecure configuration, and re-check over time because
  configuration drifts.
- **Manual or semi-automated**: plan step-by-step automation; until then, every change is
  made or reviewed by two people (four-eyes).
- Never assume provider defaults are secure; override them explicitly in code.

**Misconception.** "The cloud provider's defaults are secure." Defaults optimise for getting
started, not for production.

**What `pa` flags (mostly high precision).**
- Public storage: public ACLs, public-access blocks set to false, `allUsers`, public blob
  containers, `allowBlobPublicAccess: true`.
- Committed storage account keys or SAS signatures (high); key-based storage access left
  enabled (medium).
- Management or database ports (22, 3389, 1433, 3306, 5432, 27017, 6379, 9200) open to
  `0.0.0.0/0`; publicly accessible databases.
- Kubernetes: privileged containers, host network/PID/IPC, `cluster-admin` bindings (high);
  privilege escalation, root user, `hostPath`, `:latest`, no resource limits (medium).
- Dockerfile: secrets in `ENV`/`ARG` (high); no `USER` or a final `USER root`, `ADD` from a
  URL, `COPY . .` without `.dockerignore`, `EXPOSE 22` (medium).
- App config: `app.run(debug=True)` (high), production `DEBUG = True` or wildcard allowed
  hosts, developer exception pages outside a development guard, CORS wildcard with
  credentials (high).
- Plugin addition: TLS verification disabled (`verify=False`, `rejectUnauthorized: false`,
  trust-all certificate callbacks) — high.
- Process: IaC present but no IaC analyzer in CI (`checkov`, `tfsec`, `trivy config`,
  `kics`, `kube-linter`, `hadolint`, `conftest`, …) — high; scanners made non-blocking
  (`continue-on-error`, `soft_fail`, `|| true`) — medium.

**Infra security baseline (template for `security.md`).**

| Item | Value |
|---|---|
| IaC coverage (what is in code, what is still clicked) | |
| Analyzer and rule set; blocking? | |
| Four-eyes rule for manual changes | |
| Provider defaults explicitly overridden | |
| Drift check cadence | |

## Secret leakage — category `exposed-secret` (plugin addition)

The book covers leaked access keys inside its misconfiguration scenario and its technical
debt examples (hard-coded secrets let a stolen repository open the database). The plugin
adds dedicated detection because a committed secret is the cheapest attack there is.

**Scenario.** A developer commits a cloud access key, a private key or a database URL with
a password. The repository is cloned by a contractor, mirrored, or leaked; the key opens
production.

**Why it happens.** Convenience during setup, copy-pasted sample config, `.env` files not
ignored, secrets passed in chat.

**Prevention.**
- Keep secrets in a vault or the deployment platform's secret store; inject them as
  environment variables at runtime.
- Ignore `.env` files; commit only `.env.example` with placeholders.
- Turn on secret scanning in CI and in the hosting platform.
- **On a leak, rotate first**, then remove the secret from history; deleting the line does
  not un-leak it.

**Misconception.** "The repository is private, so secrets in it are fine." Private repos
are cloned to laptops, CI runners and backups, and are shared with contractors.

**What `pa` flags (high).** Cloud key prefixes (AWS `AKIA…`), private key headers, GitHub,
Slack and Stripe live tokens, Google API keys, credentials inside connection URLs, and a
tracked `.env` file. Generic `password = "…"` assignments are medium and downgraded for
placeholders (`changeme`, `example`, `dummy`, `xxx`, `${VAR}`, `<placeholder>`) and for
test, fixture and compose paths.

**Hook behaviour.** The pre-write hook denies writes that add secret material (default
`security_block: secrets`); allowlisted: `.env.example`, `*.sample`, `**/fixtures/**`,
`**/testdata/**` and placeholder values. The bash guard denies `git add` of `.env`,
`*.pem`, `*.key`, `id_rsa`. Explain the denial, propose the vault or environment-variable
version, and never echo the secret.

## Questions to ask

- Is all infrastructure in IaC, with a blocking analyzer in CI?
- Are there public buckets, open RDP/SSH, or public databases? Who reviews manual changes?
- Where do secrets live; who can read them; when were they last rotated?
- Is secret scanning on in CI and the hosting platform?

## ADR candidates

- "IaC analyzer gates the build"
- "Secrets live in the vault; `.env` files are never committed"
