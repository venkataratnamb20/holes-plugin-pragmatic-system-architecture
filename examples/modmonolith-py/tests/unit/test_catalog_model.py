import pytest

from toolshed.catalog.domain.model import CatalogRuleViolation, Tool, ToolCondition


def make_tool(**overrides):
    fields = dict(id=1, name="Hammer drill", category="drills", daily_fee_cents=400, deposit_cents=2000)
    fields.update(overrides)
    return Tool(**fields)


def test_new_tool_is_lendable():
    assert make_tool().is_lendable


def test_tool_needs_a_name():
    with pytest.raises(CatalogRuleViolation):
        make_tool(name="  ")


def test_fee_cannot_be_negative():
    with pytest.raises(CatalogRuleViolation):
        make_tool(daily_fee_cents=-1)


def test_tool_in_service_is_not_lendable_until_it_is_back():
    tool = make_tool()
    tool.send_to_service()
    assert tool.condition is ToolCondition.IN_SERVICE
    assert not tool.is_lendable
    tool.back_from_service()
    assert tool.is_lendable


def test_retired_tool_cannot_be_serviced_or_retired_again():
    tool = make_tool()
    tool.retire()
    with pytest.raises(CatalogRuleViolation):
        tool.send_to_service()
    with pytest.raises(CatalogRuleViolation):
        tool.retire()


def test_back_from_service_requires_being_in_service():
    with pytest.raises(CatalogRuleViolation):
        make_tool().back_from_service()


def test_change_fee():
    tool = make_tool()
    tool.change_fee(550)
    assert tool.daily_fee_cents == 550
    with pytest.raises(CatalogRuleViolation):
        tool.change_fee(-5)
