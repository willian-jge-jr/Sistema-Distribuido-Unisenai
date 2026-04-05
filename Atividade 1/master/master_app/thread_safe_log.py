from __future__ import annotations

from textual.message import Message


class ThreadSafeRichLogLine(Message):
    def __init__(self, widget_id: str, line: str) -> None:
        super().__init__()
        self.widget_id = widget_id
        self.line = line
