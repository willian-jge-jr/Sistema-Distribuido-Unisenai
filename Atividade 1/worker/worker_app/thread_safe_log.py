from __future__ import annotations

from textual.message import Message


class ThreadSafeRichLogLine(Message):
    """Permite threads de fundo escreverem no RichLog via post_message."""

    def __init__(self, widget_id: str, line: str) -> None:
        super().__init__()
        self.widget_id = widget_id
        self.line = line
