# Enforcing module boundaries per stack

The book calls them architecture tests (the author prefers "solution structure tests"):
unit tests that enforce structural rules, one test per rule, run in CI. They are critical
when everything lives in one project, because the compiler does not stop cross-module
imports. Use a library where one exists; otherwise build the checks on the unit-test
framework. Typical rules: module A must not reference module B's internals; no cycles;
Building Blocks depend on no module; naming conventions; selected implementations sealed.

Run the plugin scan as well (`sh "${CLAUDE_PLUGIN_ROOT}/scripts/pa" scan modules database
--path . --fail-on high` in CI); it reads the same module map from `.pragmatic-arch.json`.

## Python — import-linter

`pyproject.toml`:

```toml
[tool.importlinter]
root_package = "app"

# One per module: only the module itself may import its internals;
# other modules can reach only app.modules.invoicing.api / .contracts.
[[tool.importlinter.contracts]]
name = "Invoicing internals are private"
type = "protected"
protected_modules = ["app.modules.invoicing.domain", "app.modules.invoicing.infrastructure",
                     "app.modules.invoicing.issue_invoice"]
allowed_importers = ["app.modules.invoicing"]

[[tool.importlinter.contracts]]
name = "No cycles between modules"
type = "acyclic_siblings"
ancestors = ["app.modules"]
depth = 1

[[tool.importlinter.contracts]]
name = "Building blocks know no module"
type = "forbidden"
source_modules = ["app.building_blocks"]
forbidden_modules = ["app.modules"]
```

Run `lint-imports` in CI. `protected` and `acyclic_siblings` are newer contract types; on
an older import-linter, write one `forbidden` contract per module pair listing the
internal packages, and rely on `MOD-CYCLE` from the plugin scan for cycles. A `layers`
contract can express "Main above modules above Building Blocks".

## TypeScript — dependency-cruiser

`.dependency-cruiser.cjs`:

```js
module.exports = {
  forbidden: [
    {
      name: "no-deep-imports-into-other-modules",
      severity: "error",
      from: { path: "^src/modules/([^/]+)/" },
      to: {
        path: "^src/modules/([^/]+)/",
        pathNot: ["^src/modules/$1/", "^src/modules/[^/]+/(index\\.ts|contracts/)"],
      },
    },
    { name: "no-cycles", severity: "error", from: {}, to: { circular: true } },
    {
      name: "building-blocks-know-no-module",
      severity: "error",
      from: { path: "^src/building-blocks/" },
      to: { path: "^src/modules/" },
    },
  ],
};
```

Run `npx depcruise src --config .dependency-cruiser.cjs`. Lighter alternative: ESLint
`no-restricted-imports` with `patterns` that forbid importing other modules' internal
folders (for example `**/modules/*/internal/**`), which works when internals live under
one predictable folder name.

## TypeScript — Nx tags

`libs/patient-treatment/project.json`: `"tags": ["scope:patient-treatment", "type:feature"]`.
ESLint (`@nx/enforce-module-boundaries`):

```json
{
  "depConstraints": [
    {"sourceTag": "scope:patient-treatment",
     "onlyDependOnLibsWithTags": ["scope:patient-treatment", "scope:medical-records-contracts",
                                  "type:building-blocks"]},
    {"sourceTag": "type:building-blocks", "onlyDependOnLibsWithTags": ["type:building-blocks"]}
  ]
}
```

Also give each lib an `exports` map in `package.json` so only the barrel is importable.

## Java — ArchUnit

```java
@AnalyzeClasses(packages = "com.acme.clinic")
class ModuleBoundaryTest {
  @ArchTest
  static final ArchRule appointmentsDoNotReachIntoInvoicingInternals =
      noClasses().that().resideInAPackage("..appointmentscheduling..")
          .should().dependOnClassesThat().resideInAPackage("..invoicing.internal..");

  @ArchTest
  static final ArchRule noCyclesBetweenModules =
      slices().matching("com.acme.clinic.(*)..").should().beFreeOfCycles();

  @ArchTest
  static final ArchRule buildingBlocksKnowNoModule =
      noClasses().that().resideInAPackage("..buildingblocks..")
          .should().dependOnClassesThat().resideInAnyPackage(
              "..appointmentscheduling..", "..patienttreatment..", "..invoicing..");
}
```

## Java — Spring Modulith

Top-level packages under the application class are modules; sub-packages are internal by
default; expose extra types with `@NamedInterface`; restrict dependencies with
`@ApplicationModule(allowedDependencies = {"medicalrecords"})` in `package-info.java`.

```java
class ModularityTest {
  @Test
  void verifiesModuleStructure() {
    ApplicationModules.of(ClinicApplication.class).verify();
  }
}
```

`verify()` fails on cycles and on access to another module's internals. Spring Modulith
also offers in-process event publication with a persistent registry, an outbox-like
mechanism.

## .NET — NetArchTest

```csharp
[Fact]
public void AppointmentScheduling_does_not_use_Invoicing_internals()
{
    var result = Types.InAssembly(typeof(AppointmentSchedulingModule).Assembly)
        .That().ResideInNamespace("Clinic.Modules.AppointmentScheduling")
        .ShouldNot().HaveDependencyOnAny(
            "Clinic.Modules.Invoicing.Domain", "Clinic.Modules.Invoicing.Infrastructure")
        .GetResult();
    Assert.True(result.IsSuccessful);
}
```

## .NET — ArchUnitNET

```csharp
private static readonly Architecture Architecture =
    new ArchLoader().LoadAssemblies(typeof(Program).Assembly).Build();

[Fact]
public void Building_blocks_know_no_module() =>
    Types().That().ResideInNamespace("Clinic.BuildingBlocks")
        .Should().NotDependOnAny(Types().That().ResideInNamespace("Clinic.Modules.Invoicing"))
        .Check(Architecture);
```

Namespace matching (exact, prefix or regular expression) differs between ArchUnitNET
versions; check your version's guide and, if in doubt, write one rule per module
namespace.

Project-level guard: reference only `*.Contracts` projects across modules; keep internals
`internal`; never grant `InternalsVisibleTo` to a sibling module. .NET forbids project
reference cycles, but namespace cycles inside one project still need a test.

## CI wiring

- Run the architecture tests with the unit tests on every change.
- Fail the build on new boundary findings; baseline existing ones
  (`--baseline write` once, then `--baseline use`) and burn them down.
- An intentional exception gets an inline `pa-ignore[MOD-INTERNAL-IMPORT]: reason` and an
  ADR, never a silent disable.
