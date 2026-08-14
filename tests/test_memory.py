from jarvis.memory.memory import ConversationMemory
from jarvis.storage.sqlite import SQLiteStore


def test_conversation_and_sqlite_memory(tmp_path) -> None:
    conversation = ConversationMemory(max_messages=2)
    conversation.add("one")
    conversation.add("two")
    conversation.add("three")
    assert conversation.recent() == ["two", "three"]
    store = SQLiteStore(tmp_path / "memory.sqlite3")
    store.remember("name", "Ada")
    assert store.recall("name") == "Ada"
    store.close()
