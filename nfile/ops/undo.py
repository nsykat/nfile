"""Undo/Redo stack for reversible file operations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class UndoRecord:
    kind: str  # "rename", "mkdir", "new_file", "copy", "move", "trash"
    label: str
    # List of (src_uri, dst_uri) pairs describing the forward operation
    pairs: List[Tuple[str, str]] = field(default_factory=list)


class UndoStack:
    def __init__(self, max_items: int = 40) -> None:
        self._max = max_items
        self._undo: List[UndoRecord] = []
        self._redo: List[UndoRecord] = []

    def push(self, record: UndoRecord) -> None:
        self._undo.append(record)
        if len(self._undo) > self._max:
            self._undo.pop(0)
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def peek_undo_label(self) -> Optional[str]:
        return self._undo[-1].label if self._undo else None

    def peek_redo_label(self) -> Optional[str]:
        return self._redo[-1].label if self._redo else None

    def pop_undo(self) -> Optional[UndoRecord]:
        if not self._undo:
            return None
        rec = self._undo.pop()
        self._redo.append(rec)
        return rec

    def pop_redo(self) -> Optional[UndoRecord]:
        if not self._redo:
            return None
        rec = self._redo.pop()
        self._undo.append(rec)
        return rec
