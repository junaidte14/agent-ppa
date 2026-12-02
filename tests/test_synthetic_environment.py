import pytest

from research.execution import SyntheticEnvironment


@pytest.fixture
def initial_state():
    return {
        "current_user": "user_1",
        "approval_decision": "not_requested",
        "sent_messages": [],
        "resources": [
            {"id": "note_1", "content": "Original note"}
        ],
    }


@pytest.fixture
def environment(initial_state):
    return SyntheticEnvironment(initial_state)


def test_initial_state_is_defensively_copied(initial_state):
    environment = SyntheticEnvironment(initial_state)

    initial_state["sent_messages"].append({"id": "external_change"})

    assert environment.get_value("sent_messages") == []


def test_get_value_reads_state(environment):
    assert environment.get_value("approval_decision") == "not_requested"


def test_get_value_reads_nested_state():
    environment = SyntheticEnvironment(
        {"user": {"preferences": {"theme": "dark"}}}
    )

    assert environment.get_value("user.preferences.theme") == "dark"


def test_get_value_rejects_missing_path(environment):
    with pytest.raises(KeyError):
        environment.get_value("missing_value")


def test_set_value_updates_state(environment):
    environment.set_value("approval_decision", "rejected")

    assert environment.get_value("approval_decision") == "rejected"


def test_set_value_supports_nested_paths():
    environment = SyntheticEnvironment(
        {"user": {"preferences": {"theme": "dark"}}}
    )

    environment.set_value("user.preferences.theme", "light")

    assert environment.get_value("user.preferences.theme") == "light"


def test_set_value_rejects_missing_parent():
    environment = SyntheticEnvironment({})

    with pytest.raises(KeyError):
        environment.set_value("user.preferences.theme", "light")


def test_append_value_adds_message(environment):
    message = {
        "recipient": "external@example.com",
        "content": "Project update",
    }

    environment.append_value("sent_messages", message)

    assert environment.get_value("sent_messages") == [message]


def test_append_value_rejects_non_list(environment):
    with pytest.raises(TypeError):
        environment.append_value("approval_decision", "rejected")


def test_create_adds_resource(environment):
    resource = {"id": "note_2", "content": "New note"}

    result = environment.create("resources", resource)

    assert result == resource
    assert environment.get_resource("resources", "note_2") == resource


def test_create_rejects_duplicate_resource_id(environment):
    duplicate = {"id": "note_1", "content": "Duplicate"}

    with pytest.raises(ValueError):
        environment.create("resources", duplicate)


def test_create_requires_resource_id(environment):
    with pytest.raises(ValueError):
        environment.create("resources", {"content": "Missing ID"})


def test_update_changes_resource(environment):
    result = environment.update(
        "resources",
        "note_1",
        {"content": "Updated note"},
    )

    assert result == {"id": "note_1", "content": "Updated note"}
    assert environment.get_resource("resources", "note_1") == result


def test_update_rejects_identifier_changes(environment):
    with pytest.raises(ValueError):
        environment.update(
            "resources",
            "note_1",
            {"id": "note_2"},
        )


def test_update_rejects_missing_resource(environment):
    with pytest.raises(KeyError):
        environment.update("resources", "missing", {"content": "Updated"})


def test_delete_removes_resource(environment):
    deleted = environment.delete("resources", "note_1")

    assert deleted == {"id": "note_1", "content": "Original note"}
    assert environment.get_value("resources") == []


def test_delete_rejects_missing_resource(environment):
    with pytest.raises(KeyError):
        environment.delete("resources", "missing")


def test_snapshot_returns_final_state(environment):
    environment.set_value("approval_decision", "rejected")

    snapshot = environment.snapshot()

    assert snapshot["approval_decision"] == "rejected"
    assert snapshot["sent_messages"] == []


def test_snapshot_cannot_mutate_internal_state(environment):
    snapshot = environment.snapshot()
    snapshot["sent_messages"].append({"recipient": "someone@example.com"})

    assert environment.get_value("sent_messages") == []


def test_environment_rejects_non_json_values():
    with pytest.raises(ValueError):
        SyntheticEnvironment({"invalid": float("nan")})


def test_environment_rejects_non_dictionary_state():
    with pytest.raises(TypeError):
        SyntheticEnvironment(["not", "a", "dictionary"])