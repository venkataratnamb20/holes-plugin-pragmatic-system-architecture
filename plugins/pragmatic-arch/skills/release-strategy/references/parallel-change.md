# Parallel change (expand/contract) plans

Needed whenever two versions run at the same time: blue-green, canary, rolling, or simply a
rollback to the previous version. The fixed point is that **adjacent versions stay
compatible**; the exact steps below are one valid plan each, not the only one. The name comes
from Fowler's ParallelChange; expand/contract is a common synonym.

General recipe:

1. Define the target change.
2. Plan every step as its own version (deployed and verified before the next).
3. Give every step a rollback plan.
4. Back up before any irreversible step.
5. Never stop writing a column and drop it in the same version.

Book lengths: drop a column = 3 versions; move a column = 4; change a type = 3.

## Plan table (one per breaking change)

| Version | Schema change | Write path | Read path | Data migration | Rollback | Irreversible? backup | Exit criteria |
|---|---|---|---|---|---|---|---|

Store the table in the ADR or in `docs/architecture/release.md` under "Compatibility plans".

## Drop a column (book: `Drugs.Manufacturer`)

Naive: drop it in one release. With even 5% of traffic on the new version, the OLD version
starts failing because it still reads the column.

| Version | Schema | Writes | Reads | Rollback |
|---|---|---|---|---|
| v1.1 | make the column nullable | stop writing it | keep reading (tolerate null) | redeploy v1.0; column still present |
| v1.2 | — | — | remove every read and reference in code | redeploy v1.1 |
| v1.3 | back up, then drop the column | — | — | irreversible: restore from backup |

## Move a required column to another table (book: `Customers.Address`)

| Version | Schema | Writes | Reads | Data |
|---|---|---|---|---|
| v1.1 | add a nullable column in the new table | write to both | read both (prefer new, fall back to old) | — |
| v1.2 | make the old column nullable | stop writing the old one | still read both | — |
| v1.3 | make the new column required | new only | stop reading the old one | migrate remaining data before the constraint |
| v1.4 | drop the old column (after a backup) | — | — | irreversible |

## Change a type (book: `Patients.AssignedCode`, number → text, required)

| Version | Schema | Writes | Reads | Data |
|---|---|---|---|---|
| v1.1 | old column nullable; add nullable `AssignedTextCode` | write only the new column | read both | — |
| v1.2 | new column required | new only | stop reading the old one | migrate data first |
| v1.3 | drop the old column (after a backup) | — | — | irreversible |

## Rename a column or table (plugin plan, same principle)

| Version | Step |
|---|---|
| v1.1 | add the new column (or a view/synonym for a table); write both; read old, fall back to new |
| v1.2 | backfill; read new, fall back to old |
| v1.3 | stop writing the old one |
| v1.4 | back up, drop the old column or table |

## Add a required (NOT NULL) column (plugin plan)

| Version | Step |
|---|---|
| v1.1 | add it nullable (or with a default); new code writes it |
| v1.2 | backfill existing rows; add the NOT NULL constraint once every running version writes it |

## Breaking API change (book Step 7 practice)

1. Introduce versioning before the first breaking change (path `api/v1/...` is obvious but
   gets messy beyond two versions; a header keeps URLs clean but is less visible).
2. Run v2 beside v1.
3. Announce a removal date to client owners (the book's example gives 90 days; large or slow
   organisations may need more than a year).
4. Keep v1 until clients have migrated, then retire it.
5. Bump the SemVer major version (patch = compatible fix, minor = compatible feature, major =
   breaking).

Message contracts follow the same idea: add fields compatibly, publish a `.v2` event beside
`.v1` for breaking changes, retire `.v1` once no consumer reads it.

## What the scanner flags

`REL-BREAKING-MIGRATION` (and the post-write hook) looks in migration files for one-step
destructive operations: raw SQL `DROP COLUMN`, `DROP TABLE`, `RENAME COLUMN`,
`ALTER TABLE … RENAME TO`, `ALTER COLUMN … TYPE`, `SET NOT NULL`, `ADD COLUMN … NOT NULL`
without a default; Alembic `op.drop_column`, `op.alter_column(..., nullable=False | type_= |
new_column_name=)`, `op.rename_table`; Django `RemoveField`, `RenameField`, `DeleteModel`,
`RenameModel`, `AlterField` to non-null; Rails `remove_column`, `rename_column`,
`change_column`, `change_column_null … false`; EF Core `DropColumn`, `RenameColumn`,
`AlterColumn(nullable: false)`; Liquibase `dropColumn`, `renameColumn`, `modifyDataType`,
`addNotNullConstraint`; Flyway and Prisma SQL files. The strongest signal: the same change
removes code references and drops the column, or the dropped name still appears in app code.
The fix is a plan from this page, not a suppression.

```sh
sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan release --format json
```

## Questions per change

- Which running versions read or write this column, table, endpoint or event?
- What does each version do with null, a missing field or an unknown field?
- Where is the backup taken, and how long does a restore take?
- What signal proves a step is done (no reads of the old column in logs, all clients on v2)?
