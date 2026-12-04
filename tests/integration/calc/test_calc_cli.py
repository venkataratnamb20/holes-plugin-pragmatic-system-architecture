"""Integration tests: ``pa sla|capacity|economics`` through ``cli.main``."""

from __future__ import annotations

import io
import json

import pytest

from pragmatic_arch import cli

MODULES = ("pragmatic_arch.calc.cli",)


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    status = cli.main(list(argv), stdout=out, stderr=err, modules=MODULES)
    return status, out.getvalue(), err.getvalue()


def run_json(*argv: str) -> dict[str, object]:
    status, out, err = run(*argv, "--format", "json")
    assert status == 0, err
    data = json.loads(out)
    assert data["tool"] == "pragmatic-arch"
    assert data["schema_version"] == 1
    return data


# --- sla ------------------------------------------------------------------------------


def test_sla_downtime_text_default_convention() -> None:
    status, out, err = run("sla", "downtime", "--availability", "99.9")
    assert (status, err) == (0, "")
    assert "Allowed downtime" in out
    assert "8h 45m 36s" in out
    assert "43m 12s" in out
    assert "1m 26.4s" in out
    assert "[plugin default]" in out
    assert "[book]" in out


def test_sla_downtime_book_convention_json() -> None:
    data = run_json("sla", "downtime", "--availability", "99.9", "99.99%", "--convention", "book")
    assert data["command"] == "sla downtime"
    result = data["result"]
    assert isinstance(result, dict)
    assert result["convention"] == "book"
    rows = result["rows"]
    assert rows[0]["periods"][0]["downtime_seconds"] == pytest.approx(31_297.752)
    assert rows[1]["availability_pct"] == 99.99


def test_sla_downtime_markdown_and_gregorian() -> None:
    status, out, _ = run(
        "--format", "md", "sla", "downtime", "--availability", "99.9", "--convention", "365.2425"
    )
    assert status == 0
    assert out.startswith("## Allowed downtime")
    assert "| Availability |" in out
    assert "8h 45m 56.95s" in out
    assert "Jedrzejewski" in out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("sla", "downtime", "--availability", "101"), "availability must be between 0 and 100"),
        (("sla", "downtime", "--availability", "abc"), "expected a number"),
        (("sla", "downtime"), "--availability"),
        (("sla", "downtime", "--availability", "99", "--convention", "365.25"), "invalid choice"),
    ],
)
def test_sla_downtime_usage_errors_exit_2(argv: tuple[str, ...], message: str) -> None:
    status, out, err = run(*argv)
    assert status == 2
    assert out == ""
    assert message in err


def test_sla_composite_with_target_shows_working() -> None:
    status, out, _ = run(
        "sla",
        "composite",
        "--expr",
        "serial(99.9, parallel(db:99.5, replica:99.5))",
        "--target",
        "99.9",
    )
    assert status == 0
    assert "99.8975025%" in out
    assert "1 \u2212 (1 \u2212 99.5%) \u00d7 (1 \u2212 99.5%)" in out
    assert "below the 99.9% target" in out
    data = run_json("sla", "composite", "--expr", "serial(99.9, 99.5)")
    result = data["result"]
    assert isinstance(result, dict)
    assert result["exact_availability"] == "0.994005"
    assert result["tree"]["children"][0]["availability_pct"] == pytest.approx(99.9)


def test_sla_composite_meeting_target_and_bad_expression() -> None:
    status, out, _ = run("sla", "composite", "--expr", "parallel(99.5, 99.99)", "--target", "99.99")
    assert status == 0
    assert "meets the 99.99% target" in out
    status, out, err = run("sla", "composite", "--expr", "serial(99.9; 99)")
    assert status == 2
    assert out == ""
    assert "pa: error: composite expression: unexpected character ';' at column 12" in err


def test_sla_budget() -> None:
    status, out, _ = run(
        "sla",
        "budget",
        "--availability",
        "99.9",
        "--deploys-per-month",
        "8",
        "--downtime-per-deploy-min",
        "5",
    )
    assert status == 0
    assert "tight" in out
    assert "43.8" in out
    data = run_json(
        "sla",
        "budget",
        "--availability",
        "99.5",
        "--deploys-per-month",
        "4",
        "--downtime-per-deploy-min",
        "2",
        "--offline-migrations-per-year",
        "6",
        "--downtime-per-migration-min",
        "60",
        "--convention",
        "book",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["verdict"] == "fits"
    assert result["convention"] == "book"


def test_sla_downtime_and_budget_with_an_operating_window() -> None:
    window = ("--hours-per-day", "14", "--days-per-week", "6")
    status, out, _ = run("sla", "downtime", "--availability", "99.9", *window)
    assert status == 0
    assert "14 h a day, 6 days a week (50% of the calendar)" in out
    assert "4h 22m 48s" in out  # half of the 24/7 year's 8h 45m 36s
    assert "Operating day" in out
    data = run_json("sla", "downtime", "--availability", "99.9", "--hours-per-day", "10")
    result = data["result"]
    assert isinstance(result, dict)
    assert result["window"] == {"hours_per_day": 10.0, "days_per_week": 7.0}
    budget = (
        *("sla", "budget", "--availability", "99.9", "--deploys-per-month", "20"),
        *("--downtime-per-deploy-min", "5", *window),
    )
    status, out, _ = run(*budget)
    assert status == 0
    assert "exceeds" in out
    status, out, _ = run(*budget, "--deploys-outside-window")
    assert status == 0
    assert "outside the operating window" in out
    assert "fits" in out
    data = run_json(*budget, "--deploys-outside-window")
    result = data["result"]
    assert isinstance(result, dict)
    assert (result["deploy_minutes"], result["deploys_outside_window"]) == (0, True)


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("sla", "downtime", "--availability", "99.9", "--hours-per-day", "25"), "hours-per-day"),
        (("sla", "downtime", "--availability", "99.9", "--days-per-week", "0"), "days-per-week"),
        (
            ("sla", "budget", "--availability", "99.9", "--deploys-per-month", "2",
             "--downtime-per-deploy-min", "5", "--deploys-outside-window"),
            "outside the operating window",
        ),
    ],
)  # fmt: skip
def test_sla_operating_window_usage_errors_exit_2(argv: tuple[str, ...], message: str) -> None:
    status, out, err = run(*argv)
    assert (status, out) == (2, "")
    assert message in err


def test_sla_help_documents_the_operating_window() -> None:
    for name in ("downtime", "budget"):
        status, out, _ = run("sla", name, "--help")
        assert status == 0
        assert "--hours-per-day" in out
        assert "--days-per-week" in out
    assert "--deploys-outside-window" in run("sla", "budget", "--help")[1]


def test_sla_downtime_cost_per_hour_and_per_minute() -> None:
    status, out, _ = run(
        "sla", "downtime-cost", "--availability", "99.9", "99.99", "--revenue-per-hour", "600000"
    )
    assert status == 0
    assert "5,256,000" in out
    assert "4,730,400" in out
    data = run_json(
        "sla",
        "downtime-cost",
        "--availability",
        "99.9",
        "--revenue-per-minute",
        "10000",
        "--convention",
        "book",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["rows"][0]["cost_per_year"] == pytest.approx(5_216_292)
    status, _, err = run(
        "sla",
        "downtime-cost",
        "--availability",
        "99.9",
        "--revenue-per-hour",
        "1",
        "--revenue-per-minute",
        "1",
    )
    assert status == 2
    assert "not allowed with" in err


def test_sla_without_calculation_prints_help() -> None:
    status, _, err = run("sla")
    assert status == 2
    assert "downtime" in err


def test_help_texts_have_examples() -> None:
    for argv in (
        ("sla", "downtime"),
        ("sla", "composite"),
        ("capacity", "rps"),
        ("capacity", "instances"),
        ("economics", "payback"),
        ("economics", "scale-vs-extract"),
    ):
        status, out, _ = run(*argv, "--help")
        assert status == 0
        assert "Examples:" in out
        assert "pa " in out


# --- capacity -------------------------------------------------------------------------


def test_capacity_rps_daily_prints_average_peak_and_3x() -> None:
    status, out, _ = run("capacity", "rps", "--requests-per-day", "1,000,000")
    assert status == 0
    assert "11.57" in out
    assert "34.72" in out
    assert "Peak" in out
    status, out, _ = run(
        "capacity", "rps", "--users", "10000", "--requests-per-user", "100", "--per", "day"
    )
    assert status == 0
    assert "11.57" in out


def test_capacity_rps_monthly_with_peak_window_json() -> None:
    data = run_json(
        "capacity",
        "rps",
        "--requests-per-month",
        "2150000",
        "--active-days",
        "20",
        "--active-hours",
        "12",
        "--peak-share",
        "0.8",
        "--peak-hours",
        "1",
        "--latency-ms",
        "100",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["average_rps"] == pytest.approx(2.488, abs=1e-3)
    assert result["peak_rps"] == pytest.approx(23.89, abs=1e-2)
    assert result["per"] == "month"
    status, out, _ = run(
        "capacity",
        "rps",
        "--users",
        "100000",
        "--requests-per-user",
        "300",
        "--per",
        "month",
        "--headroom",
        "0.25",
    )
    assert status == 0
    assert "Load-test target" in out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("capacity", "rps"), "give one of"),
        (("capacity", "rps", "--users", "10"), "--requests-per-user"),
        (("capacity", "rps", "--users", "10", "--requests-per-user", "1"), "--per"),
        (("capacity", "rps", "--requests-per-day", "5", "--per", "day"), "--per only"),
        (
            (
                "capacity",
                "rps",
                "--requests-per-day",
                "5",
                "--users",
                "1",
                "--requests-per-user",
                "1",
                "--per",
                "day",
            ),
            "give one of",
        ),
        (("capacity", "rps", "--requests-per-day", "-5"), "requests must be greater than 0"),
        (("capacity", "rps", "--requests-per-day", "5", "--active-days", "20"), "active-days only"),
        (("capacity", "rps", "--requests-per-day", "5", "--peak-fact", "2"), "unrecognized"),
    ],
)
def test_capacity_rps_usage_errors(argv: tuple[str, ...], message: str) -> None:
    status, out, err = run(*argv)
    assert status == 2
    assert out == ""
    assert message in err


def test_capacity_instances() -> None:
    status, out, _ = run(
        "capacity",
        "instances",
        "--rps",
        "730",
        "--latency-ms",
        "100",
        "--threads-per-instance",
        "4",
    )
    assert status == 0
    assert "73" in out
    assert "19" in out
    data = run_json(
        "capacity",
        "instances",
        "--rps",
        "730",
        "--latency-ms",
        "100",
        "--p95-latency-ms",
        "250",
        "--threads-per-instance",
        "4",
        "--target-utilization",
        "0.7",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert (result["instances"], result["p95_instances"]) == (27, 66)
    status, _, err = run("capacity", "instances", "--rps", "-1", "--latency-ms", "100")
    assert status == 2
    assert "rps must be greater than 0" in err
    status, _, err = run(
        "capacity", "instances", "--rps", "1", "--latency-ms", "1", "--threads-per-instance", "2.5"
    )
    assert status == 2
    assert "whole number" in err


def test_capacity_storage_growth_and_worst_case() -> None:
    status, out, _ = run(
        "capacity",
        "storage",
        "--records-per-day",
        "100000",
        "--bytes-per-record",
        "2.5MB",
        "--years",
        "3",
        "--days-per-year",
        "300",
    )
    assert status == 0
    assert "225 TB" in out
    assert "75 TB" in out
    data = run_json(
        "capacity",
        "storage",
        "--users",
        "10000",
        "--items-per-user",
        "10",
        "--max-item-bytes",
        "3MB",
        "--replicas",
        "2",
        "--cost-per-gb-month",
        "0.02",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["form"] == "worst-case"
    assert result["monthly_cost"] == pytest.approx(12)
    status, out, _ = run(
        "capacity",
        "storage",
        "--records-per-day",
        "1000",
        "--bytes-per-record",
        "1KB",
        "--years",
        "2",
        "--yearly-growth",
        "0.5",
        "--cost-per-gb-month",
        "0.1",
        "--format",
        "md",
    )
    assert status == 0
    assert "| Year |" in out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (("capacity", "storage", "--replicas", "2"), "choose one form"),
        (
            (
                "capacity",
                "storage",
                "--users",
                "1",
                "--items-per-user",
                "1",
                "--max-item-bytes",
                "1",
                "--records-per-day",
                "1",
            ),
            "not both",
        ),
        (("capacity", "storage", "--records-per-day", "1", "--years", "1"), "--bytes-per-record"),
        (("capacity", "storage", "--users", "1", "--max-item-bytes", "1"), "--items-per-user"),
        (
            (
                "capacity",
                "storage",
                "--users",
                "1",
                "--items-per-user",
                "1",
                "--max-item-bytes",
                "1",
                "--years",
                "2",
            ),
            "only apply to the growth form",
        ),
        (
            (
                "capacity",
                "storage",
                "--records-per-day",
                "1",
                "--bytes-per-record",
                "5XB",
                "--years",
                "1",
            ),
            "invalid byte size",
        ),
    ],
)
def test_capacity_storage_usage_errors(argv: tuple[str, ...], message: str) -> None:
    status, out, err = run(*argv)
    assert status == 2
    assert out == ""
    assert message in err


def test_capacity_runway() -> None:
    status, out, _ = run(
        "capacity",
        "runway",
        "--breaking-point-users",
        "30000",
        "--current-users",
        "10000",
        "--monthly-growth-users",
        "1000",
    )
    assert status == 0
    assert "20 months" in out
    assert "23,100" in out
    assert "24,900" in out
    data = run_json(
        "capacity",
        "runway",
        "--breaking-point-users",
        "30000",
        "--current-users",
        "10000",
        "--monthly-growth-rate",
        "0.05",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["growth_model"] == "compound"
    # The pre-v1.1 compounding flag is not silently abbreviated to the linear one.
    status, _, err = run(
        "capacity",
        "runway",
        "--breaking-point-users",
        "30000",
        "--current-users",
        "10000",
        "--monthly-growth",
        "0.05",
    )
    assert status == 2
    assert "--monthly-growth-users --monthly-growth-rate is required" in err


# --- economics ------------------------------------------------------------------------


def test_economics_payback_book_case() -> None:
    status, out, _ = run(
        "economics",
        "payback",
        "--current-monthly",
        "30000",
        "--new-monthly",
        "15000",
        "--migration-cost",
        "500000",
    )
    assert status == 0
    assert "33.33" in out
    assert "long-payback" in out
    data = run_json(
        "economics",
        "payback",
        "--current-monthly",
        "10000",
        "--new-monthly",
        "12000",
        "--migration-cost",
        "5",
        "--extra-monthly",
        "0",
    )
    result = data["result"]
    assert isinstance(result, dict)
    assert result["verdict"] == "never-pays-back"
    assert result["payback_months"] is None


def test_economics_license_share_and_scale() -> None:
    status, out, _ = run(
        "economics", "license", "--component-monthly", "1000", "--license-price", "100"
    )
    assert status == 0
    assert "10" in out
    status, out, _ = run(
        "economics",
        "component-share",
        "--component-monthly",
        "100",
        "--running-monthly",
        "100000",
    )
    assert status == 0
    assert "0.1%" in out
    assert "just-add-it" in out
    status, out, _ = run(
        "economics",
        "scale-vs-extract",
        "--instances",
        "200",
        "--whole-app-monthly",
        "50",
        "--module-monthly",
        "5",
        "--extraction-cost",
        "10000",
    )
    assert status == 0
    assert "98,000" in out
    assert "extract" in out
    status, _, err = run(
        "economics", "license", "--component-monthly", "1000", "--license-price", "0"
    )
    assert status == 2
    assert "license-price must be greater than 0" in err


@pytest.mark.parametrize(
    "argv",
    [
        (
            "sla",
            "budget",
            "--availability",
            "99.9",
            "--deploys-per-month",
            "2",
            "--downtime-per-deploy-min",
            "5",
        ),
        ("sla", "downtime-cost", "--availability", "99.9", "--revenue-per-hour", "60"),
        (
            "capacity",
            "runway",
            "--breaking-point-users",
            "30000",
            "--current-users",
            "29000",
            "--monthly-growth-users",
            "100",
        ),
        ("economics", "license", "--component-monthly", "1000", "--license-price", "100"),
        ("economics", "component-share", "--component-monthly", "1", "--running-monthly", "10"),
        (
            "economics",
            "scale-vs-extract",
            "--instances",
            "2",
            "--whole-app-monthly",
            "50",
            "--module-monthly",
            "5",
            "--extraction-cost",
            "10000",
            "--extra-monthly",
            "1",
        ),
        (
            "economics",
            "payback",
            "--current-monthly",
            "3",
            "--new-monthly",
            "1",
            "--migration-cost",
            "1",
        ),
    ],
)
def test_every_calculation_renders_all_formats(argv: tuple[str, ...]) -> None:
    for fmt in ("text", "md", "json"):
        status, out, err = run(*argv, "--format", fmt)
        assert (status, err) == (0, "")
        assert out.strip()
        if fmt == "json":
            assert json.loads(out)["command"] == " ".join(argv[:2])
        if fmt == "md":
            assert out.startswith("## ")
