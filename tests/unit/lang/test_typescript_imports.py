"""Unit tests for the TypeScript/JavaScript import strategy."""

from __future__ import annotations

import json

from pragmatic_arch.lang.imports import typescript as ts
from pragmatic_arch.lang.imports.resolve import ParsedFile, RawImport, RepoIndex, TsPaths


def _parsed(text: str) -> list[tuple[str, int, str]]:
    return [(r.target, r.line, r.kind) for r in ts.parse("a.ts", text).imports]


def test_parse_recognises_every_statement_form() -> None:
    text = (
        'import x from "./a";\n'
        "import {\n  b,\n  c,\n} from '../b';\n"
        'import type { T } from "./types";\n'
        'import "./side-effect";\n'
        'export * from "./barrel";\n'
        'export { d } from "./d";\n'
        'const e = require("./e");\n'
        'const f = await import("./f");\n'
        '// import g from "./g";\n'
        ' * import h from "./h"\n'
        'export const value = "x";\n'
    )
    assert _parsed(text) == [
        ("./a", 1, "import"),
        ("../b", 2, "import"),
        ("./types", 6, "import"),
        ("./side-effect", 7, "import"),
        ("./barrel", 8, "export"),
        ("./d", 9, "export"),
        ("./e", 10, "require"),
        ("./f", 11, "dynamic-import"),
    ]


def test_parse_skips_files_without_needles_and_commented_require() -> None:
    assert ts.parse("a.js", "const x = 1;\n") == ParsedFile()
    assert _parsed('// require("./x")\n/* import("./y") */\n') == []


def test_parse_jsonc_tolerates_comments_and_trailing_commas() -> None:
    text = '{\n  // c\n  "a": "x // not a comment", /* block */ "b": [1, 2,],\n  "c": "q\\"",\n}'
    assert ts.parse_jsonc(text) == {"a": "x // not a comment", "b": [1, 2], "c": 'q"'}
    assert ts.parse_jsonc("/* unterminated") is None
    assert ts.parse_jsonc("// only a comment") is None
    assert ts.parse_jsonc("{nope}") is None


def _reader(files: dict[str, str]):
    return lambda path: files.get(path, "")


def test_load_ts_configs_follows_extends_and_paths() -> None:
    files = {
        "tsconfig.base.json": json.dumps(
            {"compilerOptions": {"baseUrl": ".", "paths": {"@lib/*": ["libs/*/src"]}}}
        ),
        "apps/web/tsconfig.json": json.dumps({"extends": "../../tsconfig.base"}),
        "apps/web/tsconfig.app.json": "{}",
        "apps/api/jsconfig.json": json.dumps(
            {"extends": ["./missing.json", 3, "/abs.json", "../../../outside"]}
        ),
        "apps/x/tsconfig.spec.json": "not json",
        "apps/y/tsconfig.json": json.dumps({"compilerOptions": {"paths": {"~/*": ["./src/*"]}}}),
        "apps/z/tsconfig.json": json.dumps(
            {"compilerOptions": {"baseUrl": 5, "paths": {"a": "bad"}}}
        ),
    }
    files["apps/w/tsconfig.json"] = json.dumps({"compilerOptions": {"paths": []}})
    configs = ts.load_ts_configs(files, _reader(files))
    assert configs["apps/w"] == TsPaths("apps/w", None, (), "apps/w")
    assert configs["apps/web"] == TsPaths("apps/web", "", (("@lib/*", ("libs/*/src",)),), "")
    assert configs[""].base_url == ""
    assert configs["apps/api"] == TsPaths("apps/api", None, (), "apps/api")
    assert configs["apps/x"] == TsPaths("apps/x", None, (), "apps/x")
    assert configs["apps/y"] == TsPaths("apps/y", None, (("~/*", ("./src/*",)),), "apps/y")
    assert configs["apps/z"].paths == ()


def test_load_ts_configs_limits_extends_depth() -> None:
    files = {"tsconfig.json": json.dumps({"extends": "./tsconfig.json"})}
    assert ts.load_ts_configs(files, _reader(files))[""] == TsPaths("", None, (), "")


def test_load_packages_reads_entries_and_exports() -> None:
    files = {
        "packages/a/package.json": json.dumps(
            {"name": "@s/a", "main": "dist/index.js", "types": "dist/index.d.ts"}
        ),
        "packages/b/package.json": json.dumps(
            {"name": "@s/a-b", "exports": {".": {"import": "./src/main.ts", "x": 1}}}
        ),
        "packages/c/package.json": json.dumps({"name": "c", "exports": "./lib/c.js"}),
        "packages/d/package.json": json.dumps({"name": "d", "exports": {"import": "./d.mjs"}}),
        "packages/e/package.json": json.dumps({"name": "e", "exports": {"./sub": "./s.js"}}),
        "packages/f/package.json": json.dumps({"name": "f", "exports": {".": "./f.js"}}),
        "packages/g/package.json": json.dumps({"name": "g", "exports": 5}),
        "packages/h/package.json": json.dumps({"private": True}),
        "packages/i/package.json": "[]",
        "README.md": "",
    }
    packages = {p.name: p for p in ts.load_packages(files, _reader(files))}
    assert [p.name for p in ts.load_packages(files, _reader(files))][:2] == ["@s/a-b", "@s/a"]
    assert packages["@s/a"].entries == ("dist/index.d.ts", "dist/index.js")
    assert packages["@s/a-b"].entries == ("./src/main.ts",)
    assert packages["c"].entries == ("./lib/c.js",)
    assert packages["d"].entries == ("./d.mjs",)
    assert packages["e"].entries == ()
    assert packages["f"].entries == ("./f.js",)
    assert packages["g"].entries == ()
    assert set(packages) == {"@s/a", "@s/a-b", "c", "d", "e", "f", "g"}


def _index(files: dict[str, str]) -> RepoIndex:
    read = _reader(files)
    return RepoIndex(
        frozenset(files),
        ts_configs=ts.load_ts_configs(files, read),
        packages=ts.load_packages(files, read),
    )


def test_resolve_relative_paths_with_probing() -> None:
    index = _index(
        {
            "src/a.ts": "",
            "src/b/index.tsx": "",
            "src/c.ts": "",
            "src/d.mts": "",
            "index.js": "",
            "src/styles.css": "",
        }
    )
    assert ts.resolve(index, "src/x.ts", "./a") == "src/a.ts"
    assert ts.resolve(index, "src/x.ts", "./b") == "src/b/index.tsx"
    assert ts.resolve(index, "src/x.ts", "./c.js") == "src/c.ts"
    assert ts.resolve(index, "src/x.ts", "./d.mjs") == "src/d.mts"
    assert ts.resolve(index, "src/x.ts", "..") == "index.js"
    assert ts.resolve(index, "src/x.ts", "./styles.css") == "src/styles.css"
    assert ts.resolve(index, "src/x.ts", "../../x") is None
    assert ts.resolve(index, "src/x.ts", "./missing") is None


def test_resolve_aliases_base_url_and_workspaces() -> None:
    files = {
        "tsconfig.json": json.dumps(
            {
                "compilerOptions": {
                    "baseUrl": "src",
                    "paths": {
                        "@app/*": ["app/*", "../fallback/*"],
                        "@app/core/*": ["core/*"],
                        "exact": ["exact.ts"],
                        "@bad/*": ["../../outside/*"],
                    },
                }
            }
        ),
        "src/app/a.ts": "",
        "fallback/z.ts": "",
        "src/core/k.ts": "",
        "src/exact.ts": "",
        "src/utils/u.ts": "",
        "packages/models/package.json": json.dumps(
            {"name": "@shop/models", "main": "dist/index.js"}
        ),
        "packages/models/src/index.ts": "",
        "packages/models/src/order.ts": "",
        "packages/ui/package.json": json.dumps({"name": "@shop/ui"}),
        "packages/ui/index.jsx": "",
        "packages/none/package.json": json.dumps({"name": "@shop/none"}),
        "rootpkg/package.json": "{}",
        "package.json": json.dumps({"name": "root-pkg", "main": "main.js"}),
        "main.js": "",
    }
    index = _index(files)
    assert ts.resolve(index, "src/x.ts", "@app/a") == "src/app/a.ts"
    assert ts.resolve(index, "src/x.ts", "@app/z") == "fallback/z.ts"
    assert ts.resolve(index, "src/x.ts", "@app/core/k") == "src/core/k.ts"
    assert ts.resolve(index, "src/x.ts", "exact") == "src/exact.ts"
    assert ts.resolve(index, "src/x.ts", "@bad/q") is None
    assert ts.resolve(index, "src/x.ts", "utils/u") == "src/utils/u.ts"
    assert ts.resolve(index, "src/x.ts", "@shop/models") == "packages/models/src/index.ts"
    assert ts.resolve(index, "src/x.ts", "@shop/models/order") == "packages/models/src/order.ts"
    assert ts.resolve(index, "src/x.ts", "@shop/models/nope") is None
    assert ts.resolve(index, "src/x.ts", "@shop/ui") == "packages/ui/index.jsx"
    assert ts.resolve(index, "src/x.ts", "@shop/none") is None
    assert ts.resolve(index, "src/x.ts", "root-pkg") == "main.js"
    assert ts.resolve(index, "src/x.ts", "react") is None


def test_unresolved_alias_without_base_url_falls_back_to_packages() -> None:
    files = {
        "tsconfig.json": json.dumps({"compilerOptions": {"paths": {"@x/*": ["./nope/*"]}}}),
        "node_pkg/package.json": json.dumps({"name": "@x/y"}),
        "node_pkg/index.ts": "",
    }
    assert ts.resolve(_index(files), "src/a.ts", "@x/y") == "node_pkg/index.ts"


def test_resolve_without_config_uses_packages_only() -> None:
    index = _index({"lib/package.json": json.dumps({"name": "lib"}), "lib/index.ts": ""})
    assert ts.resolve(index, "app/x.ts", "lib") == "lib/index.ts"
    assert ts.resolve(index, "app/x.ts", "other") is None


def test_resolve_file_and_guess() -> None:
    index = _index({"src/a.ts": "", "src/x.ts": ""})
    parsed = ts.parse("src/x.ts", 'import a from "./a";\nimport r from "react";\n')
    edges = ts.resolve_file("src/x.ts", parsed, index)
    assert [(e.target, e.resolved) for e in edges] == [("./a", "src/a.ts"), ("react", None)]
    target, candidates = ts.guess("src/x.ts", RawImport("../billing", 1, "import"), ())
    assert target == "../billing"
    assert candidates[0] == "billing"
    assert "billing/index.ts" in candidates
    assert ts.guess("src/x.ts", RawImport("react", 1, "import"), ()) == ("react", ())
    assert ts.guess("x.ts", RawImport("../../x", 1, "import"), ()) == ("../../x", ())
    assert "index.ts" in ts.guess("x.ts", RawImport(".", 1, "import"), ())[1]
