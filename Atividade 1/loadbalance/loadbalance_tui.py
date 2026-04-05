"""
TUI Textual do Load Balancer: só layout e controlos; lógica em loadbalance.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, Header, Input, Label, RichLog, Static

import loadbalance
from lb_app.thread_safe_log import ThreadSafeRichLogLine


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


class LoadBalancerTuiApp(App[None]):
    TITLE = "Load Balancer"
    SUB_TITLE = "Frontal TCP — MASTER| / HEARTBEAT| e WORKER (lógica em loadbalance.py)"
    CSS_PATH = Path(__file__).resolve().with_name("lb_app.tcss")

    BINDINGS = [
        Binding("q", "quit", "Sair"),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with VerticalScroll(id="main"):
            yield Label("Porta do balanceador (clientes ligam aqui)", classes="section_title")
            yield Label(
                "Bind [bold]host:porta[/] ([bold]0.0.0.0[/] = todas as interfaces). "
                "Protocolo texto: [bold]MASTER|ip|porta[/] ou [bold]HEARTBEAT|…[/], "
                "workers enviam [bold]WORKER[/]. Masters devem enviar heartbeat antes do stale.",
                classes="hint",
            )
            with Horizontal(id="row_lb"):
                yield Input(loadbalance.HOST, id="input_lb_host", placeholder="0.0.0.0")
                yield Input(str(loadbalance.PORT), id="input_lb_port", placeholder="porta")
                yield Button("Reiniciar frontal", id="btn_front_restart", variant="warning")
            yield Label("Masters registados (heartbeat)", classes="section_title")
            yield Label(
                "Os masters registem-se ao conectar ao LB (como no [bold]master.py[/] com thread de heartbeat). "
                "Não é necessário script externo de registo.",
                classes="hint",
            )
            with Horizontal(id="toolbar_lb"):
                yield Button("Resetar estado", id="btn_reset_lb", variant="error")
            yield Static("", id="status_block")
        yield Label("Log", id="lbl_log_lb")
        yield RichLog(id="event_log_lb", highlight=True, markup=True, max_lines=80, wrap=True)
        yield Footer()

    def _log(self, msg: str) -> None:
        self.query_one("#event_log_lb", RichLog).write(msg, scroll_end=True)

    @on(ThreadSafeRichLogLine)
    def on_thread_safe_rich_log_line(self, event: ThreadSafeRichLogLine) -> None:
        if event.widget_id != "#event_log_lb":
            return
        self._log(event.line)

    def _start_frontal(self) -> None:
        loadbalance.stop_server()
        host = self.query_one("#input_lb_host", Input).value.strip() or loadbalance.HOST
        p = _parse_port(self.query_one("#input_lb_port", Input).value)
        if p is None:
            self._log("[red]Porta do LB inválida.[/]")
            return
        ok, msg = loadbalance.start_server(bind_host=host, bind_port=p)
        if not ok:
            self._log("[yellow]%s[/]" % msg)
        # sucesso: loadbalance._emit_log já notificou os hooks → RichLog

    def on_mount(self) -> None:
        self._log(
            "[bold]LB[/]: [bold]loadbalance.py[/] — arranque do frontal; masters via MASTER| + heartbeat."
        )

        def _lb_hook(msg: str) -> None:
            self.post_message(ThreadSafeRichLogLine("#event_log_lb", msg))

        loadbalance.add_log_hook(_lb_hook)
        self._start_frontal()
        self.set_interval(1.2, self._refresh_status)

    def on_unmount(self) -> None:
        loadbalance.stop_server()
        loadbalance.clear_log_hooks()

    def _refresh_status(self) -> None:
        try:
            rows = loadbalance.masters_snapshot()
            if not rows:
                self.query_one("#status_block", Static).update("(nenhum master registado)")
                return
            lines = []
            for r in rows:
                ok = r.get("healthy")
                st = "OK" if ok else "X"
                lines.append(
                    "M%s %s:%s [%s] %s %s"
                    % (
                        r["id"],
                        r.get("host", "?"),
                        r.get("port"),
                        st,
                        r.get("last_hb") or "-",
                        (r.get("status") or "")[:28],
                    )
                )
            self.query_one("#status_block", Static).update("\n".join(lines))
        except Exception:
            pass

    @on(Button.Pressed, "#btn_front_restart")
    def restart_front(self) -> None:
        self._start_frontal()

    @on(Button.Pressed, "#btn_reset_lb")
    def reset_lb(self) -> None:
        ok, msg = loadbalance.reset_state()
        self._log(msg)
        self._refresh_status()


def main() -> None:
    LoadBalancerTuiApp().run()


if __name__ == "__main__":
    main()
