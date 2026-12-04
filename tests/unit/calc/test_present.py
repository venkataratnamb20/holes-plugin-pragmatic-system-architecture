"""Unit tests for the worksheet presenters (pragmatic_arch.calc.present)."""

from __future__ import annotations

from pragmatic_arch.calc.capacity import (
    estimate_rps,
    runway,
    size_instances,
    storage_growth,
    storage_worst_case,
)
from pragmatic_arch.calc.common import BOOK, PLUGIN
from pragmatic_arch.calc.economics import (
    component_share,
    license_break_even,
    payback,
    scale_vs_extract,
)
from pragmatic_arch.calc.present import (
    budget_sheet,
    component_share_sheet,
    composite_sheet,
    downtime_cost_sheet,
    downtime_sheet,
    instances_sheet,
    license_break_even_sheet,
    payback_sheet,
    rps_sheet,
    runway_sheet,
    scale_vs_extract_sheet,
    storage_sheet,
)
from pragmatic_arch.calc.sheet import Sheet
from pragmatic_arch.calc.sla import (
    OperatingWindow,
    composite,
    downtime_budget,
    downtime_cost,
    downtime_table,
)


def facts(sheet: Sheet) -> dict[str, str]:
    return {f.label: f.value for f in sheet.facts}


def sources(sheet: Sheet) -> dict[str, str]:
    return {f.label: f.source for f in sheet.facts}


def test_downtime_sheet_has_minutes_column_and_convention_source() -> None:
    sheet = downtime_sheet(downtime_table([99.9], "book"))
    table = sheet.tables[0]
    assert table.headers[:3] == ("Availability", "Year", "Year (min)")
    assert table.rows[0][:3] == ("99.9%", "8h 41m 37.75s", "521.63")
    assert sources(sheet)["Convention"] == BOOK


def test_sheets_show_the_operating_window() -> None:
    window = OperatingWindow(14, 6)
    sheet = downtime_sheet(downtime_table([99.9], window=window))
    assert facts(sheet)["Operating window"] == "14 h a day, 6 days a week (50% of the calendar)"
    assert sources(sheet)["Operating window"] == PLUGIN
    assert sheet.tables[0].headers[-1] == "Operating day"
    assert "Operating window" not in facts(downtime_sheet(downtime_table([99.9])))
    outside = budget_sheet(downtime_budget(99.9, 20, 5, window=window, deploys_outside_window=True))
    assert facts(outside)["Operating window"].startswith("14 h a day")
    assert facts(outside)["Deployments"] == (
        "20 \u00d7 5 min outside the operating window (nightly gap 600 min) = 0 min counted"
    )
    assert facts(outside)["Deployments that fit"].startswith("unlimited")
    assert facts(outside)["Operating time per month"] == "15d 5h (year / 12)"
    assert "Month length" not in facts(outside)
    inside = budget_sheet(downtime_budget(99.9, 20, 5, window=window))
    assert facts(inside)["Deployments"] == "20 \u00d7 5 min = 100 min"
    assert "Operating window" not in facts(budget_sheet(downtime_budget(99.9, 2, 5)))


def test_composite_sheet_working_and_verdicts() -> None:
    plain = composite_sheet(composite("serial(api:99.9, parallel(99.5, 99.5))"))
    assert plain.verdict == ""
    rows = plain.tables[0].rows
    assert rows[0] == ("serial", "99.9% \u00d7 99.9975%", "99.8975025%")
    assert rows[1] == ("  api", "given", "99.9%")
    assert rows[2][0] == "  parallel"
    assert rows[3] == ("    component", "given", "99.5%")
    assert "Target" not in facts(plain)
    met = composite_sheet(composite("99.99", target_pct=99.9))
    assert met.verdict == "meets the 99.9% target (+0.09 percentage points)"
    short = composite_sheet(composite("99.5", target_pct=99.9))
    assert short.verdict == "below the 99.9% target by 0.4 percentage points"


def test_budget_sheet_migrations_exceeds_and_zero_downtime() -> None:
    over = budget_sheet(
        downtime_budget(99.9, 10, 5, offline_migrations_per_year=1, downtime_per_migration_min=60)
    )
    assert facts(over)["Offline migrations"] == "1/year \u00d7 60 min ÷ 12 = 5 min"
    assert over.verdict.startswith("exceeds — planned downtime is 11.2 min over")
    assert facts(over)["Deployments that fit"] == "7"
    assert sources(over)["Tight above"] == PLUGIN
    free = budget_sheet(downtime_budget(99.9, 30, 0))
    assert "Offline migrations" not in facts(free)
    assert facts(free)["Deployments that fit"].startswith("unlimited")
    assert free.verdict == "fits — planned downtime uses 0% of the monthly budget"
    impossible = budget_sheet(downtime_budget(100, 1, 1))
    assert facts(impossible)["Budget used"] == "n/a"


def test_downtime_cost_sheet_rows() -> None:
    sheet = downtime_cost_sheet(downtime_cost([99.9, 99.99], revenue_per_hour=600_000))
    first, second = sheet.tables[0].rows
    assert first == ("99.9%", "525.6", "5,256,000", "438,000", "—")
    assert second[-1] == "4,730,400"
    assert facts(sheet)["Revenue per minute"] == "10,000"


def test_rps_sheet_variants() -> None:
    daily = rps_sheet(estimate_rps("day", requests=1_000_000))
    assert facts(daily)["Volume"] == "1,000,000 requests per day"
    assert facts(daily)["Active window"] == "24 h \u00d7 3,600 = 86,400 s"
    assert facts(daily)["Peak basis"].startswith("average")
    assert "In flight (average / peak)" not in facts(daily)
    assert daily.tables[0].rows[1] == ("3\u00d7", "34.72 req/s", "34.72 req/s", "book default")
    monthly = rps_sheet(
        estimate_rps(
            "month",
            users=100,
            requests_per_user=86_400,
            active_days=20,
            active_hours=12,
            peak_share=0.8,
            peak_hours=1,
            headroom=0.25,
            latency_ms=100,
        )
    )
    values = facts(monthly)
    assert values["Volume"] == "100 users \u00d7 86,400 requests per month = 8,640,000"
    assert values["Active window"] == "20 days \u00d7 12 h \u00d7 3,600 = 864,000 s"
    assert values["Peak basis"] == "80% of 432,000 daily requests in 1 h"
    assert values["In flight (average / peak)"] == "1 / 9.6 at 100 ms"
    assert values["Load-test target (peak + 25%)"] == "120 req/s"


def test_instances_sheet_with_and_without_p95() -> None:
    book = instances_sheet(size_instances(730, 100, threads_per_instance=4))
    assert facts(book)["Instances"] == "ceil(73 ÷ 4) = 19"
    assert sources(book)["Target utilization"] == BOOK
    assert "Instances at p95" not in facts(book)
    assert book.verdict == "19 instance(s) of 4 thread(s)"
    p95 = instances_sheet(
        size_instances(730, 100, threads_per_instance=4, target_utilization=0.5, p95_latency_ms=200)
    )
    assert facts(p95)["Instances at p95"] == "73"
    assert sources(p95)["Target utilization"] == ""


def test_storage_sheets() -> None:
    worst = storage_sheet(storage_worst_case(10_000, 10, 3_000_000, cost_per_gb_month=0.02))
    assert worst.title == "Storage (worst case)"
    assert facts(worst)["Worst case"] == "10,000 users \u00d7 10 items \u00d7 3 MB"
    assert facts(worst)["Monthly cost"] == "6"
    assert worst.tables == ()
    growth = storage_sheet(storage_growth(100_000, 2_500_000, 2, days_per_year=300))
    assert growth.title == "Storage growth"
    assert facts(growth)["Total (logical)"] == "150 TB"
    assert facts(growth)["Monthly cost"] == "—"
    assert growth.tables[0].rows[1][3] == "150 TB"


def test_runway_sheets() -> None:
    linear = runway_sheet(runway(30_000, 10_000, monthly_growth_users=1_000))
    assert facts(linear)["Runway"] == "20 months"
    assert facts(linear)["Planning trigger"] == "23,100\u201324,900 users (77\u201383%)"
    assert linear.verdict.startswith("ok — plan the upgrade within 13.1 months")
    assert linear.tables[0].rows[0] == ("5\u00d7", "+5,000 users/month", "4 months")
    compound = runway_sheet(runway(30_000, 29_000, monthly_growth_rate=0.05))
    assert facts(compound)["Growth"] == "+5%/month (compound)"
    assert sources(compound)["Growth"] == PLUGIN
    assert compound.tables == ()
    assert compound.verdict.startswith("plan-now")
    over = runway_sheet(runway(30_000, 30_000, monthly_growth_users=10))
    assert over.verdict.startswith("at-breaking-point")


def test_payback_sheets() -> None:
    book = payback_sheet(payback(30_000, 15_000, 500_000))
    assert facts(book)["Payback (M ÷ (S \u2212 A))"] == (
        "500,000 ÷ 15,000 = 33.33 months (≈ 2.78 years)"
    )
    assert book.verdict.startswith("long-payback")
    never = payback_sheet(payback(1, 2, 3))
    assert facts(never)["Payback (M ÷ (S \u2212 A))"] == "never"
    assert facts(never)["Break-even month"] == "—"
    assert never.verdict.startswith("never-pays-back")


def test_economics_sheets() -> None:
    lic = license_break_even_sheet(license_break_even(1_050, 100))
    assert facts(lic)["Licences to break even"] == "ceil(1,050 ÷ 100) = 11"
    share = component_share_sheet(component_share(100, 10_000))
    assert facts(share)["Share"] == "1%"
    assert sources(share)["Band"] == PLUGIN
    assert share.verdict.startswith("moderate — ")
    extract = scale_vs_extract_sheet(scale_vs_extract(200, 50, 5, 10_000))
    assert facts(extract)["Monthly saving"] == "200 \u00d7 (50 \u2212 5) = 9,000"
    assert extract.verdict.startswith("extract — extraction pays back within a year")
    keep = scale_vs_extract_sheet(scale_vs_extract(2, 50, 5, 10_000, extra_monthly=10))
    assert facts(keep)["Monthly saving"] == "2 \u00d7 (50 \u2212 5) \u2212 10 = 80"
    assert keep.verdict.startswith("keep-scaling")
    never = scale_vs_extract_sheet(scale_vs_extract(2, 5, 50, 10))
    assert facts(never)["Break-even month"] == "—"
