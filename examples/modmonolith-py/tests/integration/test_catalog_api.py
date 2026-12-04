import pytest

from toolshed.catalog.api import CatalogApi, ToolNotFound, ToolNotLendable
from toolshed.catalog.events import ToolRetired

pytestmark = pytest.mark.integration


@pytest.fixture
def catalog(conn, bus):
    return CatalogApi(conn, bus)


def test_add_and_list_lendable_tools(catalog):
    saw = catalog.add_tool("Tile saw", "cutting", 900, 5000)
    catalog.add_tool("Ladder 3m", "access", 200)
    retired = catalog.add_tool("Old sander", "sanding", 100)
    catalog.retire(retired.id)
    assert [t.name for t in catalog.lendable_tools()] == ["Ladder 3m", "Tile saw"]
    assert [t.id for t in catalog.lendable_tools("cutting")] == [saw.id]


def test_ensure_lendable_rejects_tools_in_service(catalog):
    drill = catalog.add_tool("Hammer drill", "drills", 400)
    catalog.send_to_service(drill.id)
    with pytest.raises(ToolNotLendable):
        catalog.ensure_lendable(drill.id)
    catalog.back_from_service(drill.id)
    assert catalog.ensure_lendable(drill.id).condition == "good"


def test_retire_publishes_event(catalog, bus):
    seen = []
    bus.subscribe(ToolRetired, seen.append)
    drill = catalog.add_tool("Hammer drill", "drills", 400)
    catalog.retire(drill.id)
    assert seen == [ToolRetired(tool_id=drill.id, name="Hammer drill")]


def test_unknown_tool(catalog):
    with pytest.raises(ToolNotFound):
        catalog.get_tool(999)
