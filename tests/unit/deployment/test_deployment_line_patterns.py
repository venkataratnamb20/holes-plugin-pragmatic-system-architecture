"""Line-anchored deployment patterns report the line of the key, not of blank lines above it.

``^\\s*image:`` used to start its match at the first of any blank lines before the key
(and was quadratic on long blank runs); ``^[ \\t]*`` keeps the match on the key's line.
"""

from __future__ import annotations

import pytest

from pragmatic_arch.analyzers.deployment import component_hits

K8S = (
    "apiVersion: apps/v1\nkind: Deployment\nspec:\n  template:\n    spec:\n      containers:\n"
    '      - name: c\n        image:\n          redis\n\n\n\n      - image: "postgres:16"\r\n'
)


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("docker-compose.yml", "services:\n  cache:\n\n\n    image: redis:7\n", (("redis", 5),)),
        # The value must be on the key's line: a bare ``image:`` names no image.
        ("k8s/app.yaml", K8S, (("postgres", 13),)),
        (
            "go.mod",
            "module x\n\nrequire (\n\n\n\tgithub.com/redis/go-redis/v9 v9.0.0\n)\n",
            (("redis", 6),),
        ),
        ("pyproject.toml", '[project]\n\n\n  redis = "5"\n', (("redis", 4),)),
    ],
)
def test_component_is_reported_on_the_line_that_declares_it(
    path: str, text: str, expected: tuple[tuple[str, int], ...]
) -> None:
    assert component_hits(path, text) == expected
