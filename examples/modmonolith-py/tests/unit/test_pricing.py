import pytest

from toolshed.billing.domain.pricing import (
    LATE_FEE_CAP_CENTS,
    condition_fee_cents,
    late_fee_cents,
    rental_charge_cents,
)


@pytest.mark.parametrize(
    ("days", "expected"),
    [(1, 400), (6, 2400), (7, 2400), (8, 2800), (14, 4800)],
)
def test_every_seventh_day_is_free(days, expected):
    assert rental_charge_cents(400, days) == expected


def test_rental_needs_at_least_one_day():
    with pytest.raises(ValueError):
        rental_charge_cents(400, 0)


def test_late_fee_grows_per_day_and_is_capped():
    assert late_fee_cents(0) == 0
    assert late_fee_cents(-3) == 0
    assert late_fee_cents(2) == 300
    assert late_fee_cents(365) == LATE_FEE_CAP_CENTS


def test_only_dirty_tools_pay_cleaning():
    assert condition_fee_cents("dirty") == 500
    assert condition_fee_cents("ok") == 0
    assert condition_fee_cents("damaged") == 0
