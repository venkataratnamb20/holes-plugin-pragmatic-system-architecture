# Data protection: encryption at rest, sensitive logs, password storage

## The sensitive-data test

Encrypt a piece of data when its leak would **harm users**, **reveal confidential
information**, or **have a financial impact**. Typical answers: names, medical history,
diagnoses, card numbers, account numbers, financial transactions, national IDs. Passwords
are not the only sensitive data.

Plugin lexicon used by the scanner (identifiers split into words, so "classname" never
matches "ssn"):
- Tier A: password, secret, api key, access/refresh/auth token, authorization, card number,
  PAN, CVV, SSN, IBAN, account/routing number, private key, tax id, passport, national id,
  medical, diagnosis, treatment, patient record.
- Tier B (PII): email, phone, address, date of birth, first/last name, salary, IP address.

## 5. Unencrypted sensitive data — category `unencrypted-sensitive-data`

**Scenario.** A medical-clinic app keeps patient data in plain text. A database copy is
stolen (backup, misconfigured access, an exposed DB port) and every record is readable.

**Why it happens.** The team assumes secured endpoints keep the database safe, and
encrypts only passwords.

**Prevention.**
1. Classify fields with the sensitive-data test.
2. Use symmetric AES (128/192/256-bit keys; the book's example uses 256) for data at rest;
   asymmetric (RSA) only when a key cannot be shared, at a speed cost.
3. Keep keys in a vault, never next to the data.
4. Encrypt in one place: an ORM converter, attribute or entity-builder configuration that
   encrypts on write and decrypts on read — not scattered through business code.
5. Turn on storage-level encryption too, and make sure decrypted values never reach logs.

**Misconception.** "Our API is secured, so the database needs no encryption." Hosting
holes, wrong access controls or a database exposed online leak the data anyway.

**What `pa` flags.** Model fields or SQL columns named with Tier-A words, typed as plain
strings, with no encryption marker (medium; Tier B low); storage encryption explicitly
disabled in IaC (high). Plugin additions (high): ECB mode, Java `Cipher.getInstance("AES")`
(defaults to ECB), DES/RC4, hard-coded keys. Plugin addition (medium): TLS off in
connection strings outside development config.

## 6. Sensitive data in logs — category `sensitive-data-in-logs`

**Scenario.** Under production pressure a developer adds "temporary" debug logging of a
decrypted payment payload, card number and CVV included. The log archive sits on a poorly
secured server and is stolen.

**Why it happens.** Logs are treated as a developer or audit tool rather than an attack
target; nobody reviews new log lines.

**Prevention.**
- Never log sensitive data. If it truly cannot be avoided, mask or encrypt it first.
- Every new log statement gets a second pair of eyes (pair programming or code review).
- Protect log storage like a database; keep retention short.
- Prefer structured logging with redaction (pino `redact`, Serilog masking, structlog
  processors) so whole objects never leak.

**Misconception.** "Logs are internal, so anything goes." Logs are copied, shipped,
archived and read by many people and tools.

**What `pa` flags.** Logger calls whose arguments contain Tier-A identifiers or whole
request headers (high); whole request, DTO or payment objects (medium); production configs
at debug/trace level or SQL bind-value logging (medium, high in production).

## 11. Password storage (the book's bonus issue) — category `password-storage`

**Scenario.** Two users, John and Anna, pick the same password. The database stores
unsalted SHA-256 hashes, so their hashes are identical; one cracked hash reveals both, and
precomputed (rainbow) tables crack common passwords instantly. Worse legacy variants store
plain text or Base64.

**Why it happens.** Encoding, encryption and hashing get confused; legacy code was never
revisited.

**Prevention.**
1. Prefer an off-the-shelf identity provider (Auth0, a cloud provider's identity service,
   Keycloak, …) that owns registration and login.
2. Otherwise: give every user their own random salt and hash with an algorithm still
   regarded as secure **today**; that verdict shifts as attacks improve, so plan upgrades.
   Store hash and salt.
3. Plugin guidance (OWASP): prefer slow, adaptive functions — Argon2id, scrypt, bcrypt, or
   PBKDF2 with many iterations. A fast hash such as SHA-256 is flagged even when salted
   (warning) and unsalted (error). The book's own illustration uses SHA-256 plus salt.
4. Migrate legacy storage: re-hash on next login, or force a reset.

**Misconception.** "Base64 (or reversible encryption) protects passwords." Encoding is
reversible without any key; encryption is reversible by anyone who gets the key.

**What `pa` flags.** Plaintext password comparisons or SQL `WHERE password =` (high);
Base64 applied to passwords (high); fast hashes (`md5`, `sha1`, `sha256`) on passwords —
high without a salt, medium with one; a static salt literal (high); Spring
`NoOpPasswordEncoder` or `{noop}` (high). bcrypt, Argon2, scrypt, PBKDF2 and IdP SDKs
suppress these.

## Sensitive-data inventory (template for `security.md`)

| Entity.field | Class (credential/financial/medical/PII) | Harm users? | Confidential? | Financial? | At rest (field/storage/none) | Key location | Logging (never/masked/encrypted) | Retention | Owner |
|---|---|---|---|---|---|---|---|---|---|

## Questions to ask

- Which fields pass the sensitive-data test, and are they encrypted at field and/or storage
  level? Where are the keys?
- What would a stolen database or backup expose?
- Do logs, traces or error reports include bodies, headers, card data, tokens or decrypted
  fields? Who reviews new log lines? How is log storage protected?
- Are passwords hashed with a current algorithm and a per-user salt, with an upgrade plan?
  Could an identity provider take over authentication entirely?

## ADR candidates

- "Delegate authentication to an identity provider"
- "Field-level encryption through ORM converters, keys in the vault"
- "Logging policy: no sensitive fields; redaction processor; second reviewer for log lines"
