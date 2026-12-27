import json
from samer.state_store import StateStore, StateError

def test_creates_and_roundtrips_state(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(path)
    state = store.load()
    assert state["schema_version"] == 1
    assert state["engine"]["kill_switch"] is True
    state["learning"]["updates"] = 3
    store.save(state)
    assert store.load()["learning"]["updates"] == 3
    assert json.loads(path.read_text())["schema_version"] == 1

def test_rejects_corrupt_state(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{bad", encoding="utf-8")
    try:
        StateStore(path).load()
        assert False
    except StateError:
        pass

def test_rejects_unknown_schema(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"schema_version":99}', encoding="utf-8")
    try:
        StateStore(path).load()
        assert False
    except StateError:
        pass
