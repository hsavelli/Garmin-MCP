"""What the assistant may do, and deletion."""

import pytest
from mcp.types import ToolAnnotations

from garmin_mcp_server.config import Access

from .conftest import TODAY, Assistant, Connect, FakeGarmin, Reply, ToolFailed


def annotations(assistant: Assistant) -> dict[str, ToolAnnotations]:
    return {name: tool.annotations for name, tool in assistant.tools().items()}


def test_read_access_only_offers_lookups(connect: Connect) -> None:
    tools = annotations(connect(Access.READ))
    assert "get_daily_overview" in tools
    assert all(found.read_only_hint for found in tools.values())


def test_default_access_cannot_delete(connect: Connect) -> None:
    tools = annotations(connect(Access.WRITE))
    assert "log_weight" in tools
    assert not any(found.destructive_hint for found in tools.values())


def test_full_access_marks_what_is_destructive(connect: Connect) -> None:
    tools = annotations(connect(Access.FULL))
    destructive = {name for name, found in tools.items() if found.destructive_hint}
    assert destructive == {"delete_item", "replace_workout"}


def test_a_hidden_tool_cannot_be_called(connect: Connect, fake: FakeGarmin) -> None:
    with pytest.raises(Exception, match="log_weight"):
        connect(Access.READ).call("log_weight", weight=70)
    assert fake.requests == []


def test_no_tool_asks_for_a_password(assistant: Assistant) -> None:
    for name, tool in assistant.tools().items():
        text = str(tool.input_schema).lower()
        assert "password" not in text, name
        assert "email" not in text, name


@pytest.mark.parametrize(
    ("kind", "item_id", "path"),
    [
        ("activity", "1", "/activity-service/activity/1"),
        ("workout", "2", "/workout-service/workout/2"),
        ("scheduled_workout", "3", "/workout-service/schedule/3"),
    ],
)
def test_delete_by_id(
    assistant: Assistant, fake: FakeGarmin, kind: str, item_id: str, path: str
) -> None:
    fake.on("DELETE", path, Reply(204))
    assert assistant.call("delete_item", kind=kind, item_id=item_id) == {
        "deleted": kind,
        "id": item_id,
    }
    assert [(request.method, request.path) for request in fake.changes()] == [("DELETE", path)]


@pytest.mark.parametrize(
    ("kind", "path"),
    [
        ("weigh_in", f"/weight-service/weight/{TODAY}/byversion/9"),
        ("blood_pressure", f"/bloodpressure-service/bloodpressure/{TODAY}/9"),
    ],
)
def test_delete_by_id_and_date(
    assistant: Assistant, fake: FakeGarmin, kind: str, path: str
) -> None:
    fake.on("DELETE", path, {})
    with pytest.raises(ToolFailed, match="needs the date"):
        assistant.call("delete_item", kind=kind, item_id="9")
    assistant.call("delete_item", kind=kind, item_id="9", date="today")
    assert [request.path for request in fake.changes()] == [path]


def test_delete_food_only_if_it_is_in_the_log(assistant: Assistant, fake: FakeGarmin) -> None:
    logs = "/nutrition-service/food/logs"
    fake.on("GET", logs, {"mealDetails": [{"loggedFoods": [{"logId": "abc"}]}]})
    fake.on("DELETE", logs, Reply(204))

    with pytest.raises(ToolFailed, match="xyz"):
        assistant.call("delete_item", kind="food_log", item_id="xyz", date="today")
    assert fake.changes() == []

    assistant.call("delete_item", kind="food_log", item_id="abc", date="today")
    (request,) = fake.changes()
    assert request.body == {"logIds": ["abc"]}


@pytest.mark.parametrize("item_id", ["../../x", "1/2", "1?x=1", ""])
def test_ids_cannot_change_the_address(
    assistant: Assistant, fake: FakeGarmin, item_id: str
) -> None:
    with pytest.raises(ToolFailed, match="item_id"):
        assistant.call("delete_item", kind="activity", item_id=item_id)
    assert fake.requests == []


def test_schemas_stay_simple_enough_for_all_clients(assistant: Assistant) -> None:
    """Some clients reject long definition names and tuple schemas."""
    for name, tool in assistant.tools().items():
        assert all(len(key) < 40 for key in tool.input_schema.get("$defs", {})), name
        assert "prefixItems" not in str(tool.input_schema), name
        assert len(tool.description) > 20, name
