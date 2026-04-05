from __future__ import annotations

from textual.message import Message

# ThreadSafeRichLogLine: permite threads de fundo escreverem no RichLog via post_message.
class ThreadSafeRichLogLine(Message):
    def __init__(self, widget_id: str, line: str) -> None:
        super().__init__()
        self.widget_id = widget_id ## ID do widget RichLog
        self.line = line ## linha de log
