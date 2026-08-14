from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ConversationMemory:
    max_messages: int = 20
    messages: list[str] = field(default_factory=list)

    def add(self, message: str) -> None:
        self.messages.append(message)
        del self.messages[:-self.max_messages]

    def recent(self) -> list[str]:
        return list(self.messages)


@dataclass
class WorkingMemory:
    values: dict[str, str] = field(default_factory=dict)


class PersistentMemory(ABC):
    @abstractmethod
    def remember(self, key: str, value: str) -> None: ...

    @abstractmethod
    def recall(self, key: str) -> str | None: ...

    @abstractmethod
    def search(self, query: str, limit: int = 10) -> list[tuple[str, str]]: ...

    @abstractmethod
    def forget(self, key: str) -> bool: ...
