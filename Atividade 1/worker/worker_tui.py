"""
Layout Textual do Worker: toda a lógica de rede vem de worker.py (get_master, send_task).
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional, Tuple

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, Header, Input, Label, RichLog

import worker
from worker_app.thread_safe_log import ThreadSafeRichLogLine


def _parse_port(raw: str) -> Optional[int]:
    raw = raw.strip()
    if not raw:
        return None
    try:
        p = int(raw)
        if 1 <= p <= 65535:
            return p
    except ValueError:
        pass
    return None


class LbWorkerTuiApp(App[None]):
    TITLE = "Worker"
    SUB_TITLE = "WORKER → LB, tarefa direta ao Master (stream) — lógica em worker.py"
    CSS_PATH = Path(__file__).resolve().with_name("worker_app.tcss")

    BINDINGS = [Binding("q", "quit", "Sair")]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with VerticalScroll(id="main_worker"):
            yield Label("Load Balancer (só para obter rota)", classes="section_title")
            yield Label(
                "Envia [bold]WORKER[/] ao frontal; resposta [bold]host|porta[/] ou NO_MASTER. "
                "A tarefa vai [bold]direto[/] ao master (não passa pelo LB).",
                classes="hint",
            )
            with Horizontal(id="row_lb_worker"):
                yield Input(worker.LB_HOST, id="input_lb_host", placeholder="host LB")
                yield Input(str(worker.LB_PORT), id="input_lb_port", placeholder="porta")
            yield Label("Texto da tarefa (stream para o master)", classes="section_title")
            yield Input("ola mundo distribuido", id="input_worker_text")
            with Horizontal(id="toolbar_worker"):
                yield Button("Enviar tarefa", id="btn_send_task", variant="primary")
                yield Button("Só pedir rota", id="btn_route_only", variant="default")
                yield Button("Limpar log", id="btn_clear_worker", variant="default")
        yield Label("Log", id="lbl_log_worker")
        yield RichLog(id="event_log_worker", highlight=True, markup=True, max_lines=80, wrap=True)
        yield Footer()

    def _log(self, msg: str) -> None:
        self.query_one("#event_log_worker", RichLog).write(msg, scroll_end=True)

    @on(ThreadSafeRichLogLine)
    def on_thread_safe_rich_log_line(self, event: ThreadSafeRichLogLine) -> None:
        if event.widget_id != "#event_log_worker":
            return
        self._log(event.line)

    def _lb_endpoint(self) -> Optional[Tuple[str, int]]:
        h = self.query_one("#input_lb_host", Input).value.strip() or worker.LB_HOST
        p = _parse_port(self.query_one("#input_lb_port", Input).value)
        if p is None:
            self._log("[red]Porta do LB inválida.[/]")
            return None
        return h, p

    @on(Button.Pressed, "#btn_clear_worker")
    def clear_log(self) -> None:
        self.query_one("#event_log_worker", RichLog).clear()

    @on(Button.Pressed, "#btn_route_only")
    def route_only(self) -> None:
        ep = self._lb_endpoint()
        if not ep:
            return
        host, port = ep

        def run() -> None:
            m, msg = worker.get_master(host, port)
            if m is None:
                line = "[yellow]%s[/]" % msg
            else:
                line = "[green]%s[/] → [bold]%s:%s[/]" % (msg, m[0], m[1])
            self.post_message(ThreadSafeRichLogLine("#event_log_worker", line))

        threading.Thread(target=run, daemon=True).start()

    @on(Button.Pressed, "#btn_send_task")
    def on_send_task_pressed(self) -> None:
        ep = self._lb_endpoint()
        if not ep:
            return
        lb_h, lb_p = ep
        text = self.query_one("#input_worker_text", Input).value

        def run() -> None:
            def post(line: str) -> None:
                self.post_message(ThreadSafeRichLogLine("#event_log_worker", line))

            master, route_msg = worker.get_master(lb_h, lb_p)
            if master is None:
                post("[red]%s[/]" % route_msg)
                return
            mh, mp = master
            post("[cyan]Passo 1:[/] %s" % route_msg)
            post("[cyan]Passo 2:[/] enviar stream a [bold]%s:%s[/]" % (mh, mp))
            ok, body = worker.send_task(master, text)
            if ok:
                post("[green]Resultado:[/]\n%s" % body)
                return
            post("[yellow]%s[/]" % body)
            post("[orange3]Failover:[/] novo pedido ao LB…")
            master2, msg2 = worker.get_master(lb_h, lb_p)
            if master2 is None:
                post("[red]%s[/]" % msg2)
                return
            h2, p2 = master2
            if (h2, p2) == (mh, mp):
                post("[yellow]LB devolveu o mesmo master; abortar segunda tentativa.[/]")
                return
            post("[cyan]Segunda rota:[/] %s:%s" % (h2, p2))
            ok2, body2 = worker.send_task(master2, text)
            if ok2:
                post("[green]Resultado (2ª tentativa):[/]\n%s" % body2)
            else:
                post("[red]Falha na 2ª tentativa:[/] %s" % body2)

        threading.Thread(target=run, daemon=True).start()


def main() -> None:
    LbWorkerTuiApp().run()


if __name__ == "__main__":
    main()
