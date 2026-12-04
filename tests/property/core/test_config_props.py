"""Property tests for pragmatic_arch.core.config (round-trip and robustness)."""

from __future__ import annotations

import contextlib
import json
import string
from types import MappingProxyType

from hypothesis import given
from hypothesis import strategies as st

from pragmatic_arch.core.config import (
    BOUNDARY_MODES,
    COMPLEXITIES,
    DEFAULT_THRESHOLDS,
    SECURITY_BLOCK_MODES,
    Config,
    ConfigError,
    HookSettings,
    ModuleSpec,
    config_to_dict,
    parse_config,
)

_segment = st.text(alphabet=string.ascii_lowercase + string.digits + "_-*", min_size=1, max_size=8)
_glob = st.lists(_segment, min_size=1, max_size=4).map("/".join)
_name = st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=8)
_number = st.integers(0, 10_000) | st.floats(0, 1e6, allow_nan=False, allow_infinity=False)


@st.composite
def _modules(draw: st.DrawFn) -> tuple[ModuleSpec, ...]:
    names = draw(st.lists(_name, unique=True, max_size=4))
    return tuple(
        ModuleSpec(
            name=n,
            paths=tuple(draw(st.lists(_glob, min_size=1, max_size=3))),
            public=tuple(draw(st.lists(_glob, max_size=2))),
            allowed_deps=draw(st.none() | st.frozensets(st.sampled_from(names or ["x"]))),
            complexity=draw(st.none() | st.sampled_from(COMPLEXITIES)),
        )
        for n in names
    )


@st.composite
def _configs(draw: st.DrawFn) -> Config:
    overrides = draw(
        st.dictionaries(st.sampled_from(sorted(DEFAULT_THRESHOLDS)) | _name, _number, max_size=4)
    )
    return Config(
        docs_dir=draw(_glob),
        adr_dir=draw(st.none() | _glob),
        modules=draw(_modules()),
        ignore_paths=tuple(draw(st.lists(_glob, max_size=3))),
        disabled_rules=frozenset(draw(st.lists(_name.map(str.upper), max_size=3))),
        thresholds=MappingProxyType({**DEFAULT_THRESHOLDS, **overrides}),
        hooks=HookSettings(
            enabled=draw(st.booleans()),
            security_block=draw(st.sampled_from(SECURITY_BLOCK_MODES)),
            boundary=draw(st.sampled_from(BOUNDARY_MODES)),
            reminders=draw(st.booleans()),
            prompt_nudges=draw(st.booleans()),
        ),
    )


@given(cfg=_configs())
def test_config_round_trips_through_json(cfg: Config) -> None:
    data = json.loads(json.dumps(config_to_dict(cfg)))
    assert parse_config(data) == cfg


_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=10),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=12), children, max_size=4)
    ),
    max_leaves=20,
)
_keys = st.sampled_from(
    ["docs_dir", "adr_dir", "modules", "ignore_paths", "disabled_rules", "thresholds", "hooks"]
)


@given(data=st.dictionaries(_keys, _json, max_size=7) | _json)
def test_parse_config_only_raises_config_error(data: object) -> None:
    with contextlib.suppress(ConfigError):
        parse_config(data)
