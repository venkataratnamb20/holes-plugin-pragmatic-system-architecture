"""Unit tests for the user-prompt hook (one pragmatism nudge per topic per session)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pragmatic_arch.hooks import io as hio
from pragmatic_arch.hooks import user_prompt as up

MakeRepo = Callable[..., Path]


@pytest.fixture
def project(make_repo: MakeRepo) -> Path:
    return make_repo({".pragmatic-arch.json": "{}"})


def _prompt(text: object, cwd: Path, session: str = "s1") -> hio.HookInput:
    return hio.HookInput.from_payload(
        {
            "hook_event_name": "UserPromptSubmit",
            "session_id": session,
            "cwd": str(cwd),
            "prompt": text,
        }
    )


BROKER_TEXT = (
    "pragmatic-arch note (message broker): the pragmatic method adopts such a change only "
    "when a named driver with a measurable target needs it, simpler options fall short and "
    "the team can run it; the decision goes in an ADR. Related: skill messaging-reliability, "
    "/pragmatic-arch:deployment, /pragmatic-arch:adr."
)


def test_decision_about_a_broker_gets_the_exact_nudge(project: Path, make_env) -> None:
    output = up.handle(
        _prompt("Should we add Kafka between orders and billing?", project), make_env()
    )
    assert json.loads(hio.serialise(output)) == {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": BROKER_TEXT,
        }
    }
    assert len(BROKER_TEXT) <= up.MAX_CHARS


def test_each_topic_is_nudged_once_per_session(project: Path, make_env) -> None:
    env = make_env()
    assert up.handle(_prompt("let's add redis caching", project), env) is not None
    assert up.handle(_prompt("should we adopt Redis after all?", project), env) is None
    assert up.handle(_prompt("should we adopt Redis after all?", project, "s2"), env) is not None
    assert up.handle(_prompt("should we move to Kubernetes?", project), env) is not None


def test_several_topics_share_one_nudge(project: Path, make_env) -> None:
    output = up.handle(
        _prompt("Should we split into microservices and add RabbitMQ?", project), make_env()
    )
    assert isinstance(output, hio.AdditionalContext)
    assert output.text.startswith("pragmatic-arch note (microservices, message broker):")
    assert "skill deployment-strategy" in output.text
    assert output.text.count("/pragmatic-arch:deployment") == 1


@pytest.mark.parametrize(
    "text",
    [
        "/pragmatic-arch:deployment should we add kafka",
        "   /review add a cache",
        "clear the cache and rerun the tests",
        "convert the image to grayscale",
        "add a unit test for the parser" + " " * 200 + "the kafka topic name",
        "rewrite this function to be clearer",
        "",
    ],
)
def test_prompts_without_an_architecture_decision_are_ignored(
    project: Path, make_env, text: str
) -> None:
    assert up.handle(_prompt(text, project), make_env()) is None


def test_non_string_prompts_and_other_events_are_ignored(project: Path, make_env) -> None:
    assert up.handle(_prompt({"x": 1}, project), make_env()) is None
    other = hio.HookInput("Stop", cwd=str(project), prompt="should we add kafka")
    assert up.handle(other, make_env()) is None


def test_only_opted_in_projects_get_nudges(make_repo: MakeRepo, make_env) -> None:
    plain = make_repo({"a.py": ""})
    assert up.handle(_prompt("should we add kafka?", plain), make_env()) is None


@pytest.mark.parametrize(
    ("config", "environ"),
    [
        ({"hooks": {"prompt_nudges": False}}, {}),
        ({}, {"CLAUDE_PLUGIN_OPTION_HOOK_PROFILE": "minimal"}),
        ({}, {"CLAUDE_PLUGIN_OPTION_HOOKS_ENABLED": "false"}),
    ],
)
def test_switches_silence_nudges(
    make_repo: MakeRepo, make_env, config: dict, environ: dict
) -> None:
    root = make_repo({".pragmatic-arch.json": json.dumps(config)})
    assert up.handle(_prompt("should we add kafka?", root), make_env(environ=environ)) is None


def test_topics_found_needs_a_verb_near_the_term() -> None:
    assert [t.key for t in up.topics_in("Should we shard the orders table?")] == ["scale"]
    assert [t.key for t in up.topics_in("we could introduce event sourcing")] == ["event-sourcing"]
    assert [t.key for t in up.topics_in("should we rewrite billing from scratch")] == ["rewrite"]
    assert up.topics_in("kafka " + "x" * 200 + " should we") == ()


def test_nudge_text_is_capped() -> None:
    text = up.nudge_text(up.TOPICS)
    assert len(text) <= up.MAX_CHARS
    assert text.endswith("…")
