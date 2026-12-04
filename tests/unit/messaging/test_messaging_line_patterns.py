"""Line-anchored messaging patterns: CloudFormation queues and call receivers.

The patterns were rewritten from ``\\s*`` spanning newlines (quadratic on blank-line runs)
to same-line ``[ \\t]*`` pieces that consume blank lines one newline at a time.
"""

from __future__ import annotations

from pragmatic_arch.analyzers.messaging import call_sites, queue_declarations


def test_cloudformation_queue_is_found_across_a_blank_line() -> None:
    text = (
        "Resources:\n  OrdersQueue:\n\n    Type: AWS::SQS::Queue\n    Properties:\n"
        "      VisibilityTimeout: 30\n  Other:\n    Type: AWS::SNS::Topic\n"
    )
    assert [(s.line, s.name) for s in queue_declarations("template.yaml", text, "yaml")] == [
        (2, "OrdersQueue")
    ]


def test_cloudformation_queue_block_ends_at_its_sibling_in_a_crlf_template() -> None:
    text = (
        "Resources:\r\n  OrdersQueue:\r\n    Type: AWS::SQS::Queue\r\n    Properties:\r\n"
        "      RedrivePolicy: {a: b}\r\n  Pay:\r\n    Type: 'AWS::SQS::Queue'\r\n"
    )
    assert [(s.line, s.name) for s in queue_declarations("template.yaml", text, "yaml")] == [
        (6, "Pay")
    ]


def test_call_receiver_is_the_whole_identifier_even_across_lines() -> None:
    text = "bus.publish(x)\nmybus . publish(y)\nfoo\n  .publish(z)\n"
    assert [(c.line, c.receiver) for c in call_sites(text, "ts", "publish")] == [
        (1, "bus"),
        (2, "mybus"),
        (4, "foo"),
    ]
