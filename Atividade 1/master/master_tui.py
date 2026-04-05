"""
TUI Textual do Master: só layout e controlos; lógica em master.py.
"""

from __future__ import annotations

import os
import socket
import threading
from pathlib import Path
from typing import Optional

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, RichLog

import master
from master_app.thread_safe_log import ThreadSafeRichLogLine


def _parse_port_field(raw: str) -> Optional[int]:
    raw = raw.strip()
    try:
        p = int(raw)
        if 1 <= p <= 65535:
            return p
    except ValueError:
        pass
    return None


class MasterTuiApp(App[None]):
    TITLE = "Master"
    SUB_TITLE = "Worker TCP + registo MASTER| no LB (lógica em master.py)"
    CSS_PATH = Path(__file__).resolve().with_name("master_app.tcss")

    BINDINGS = [Binding("q", "quit", "Sair")]

    def __init__(self, default_port: int) -> None:
        super().__init__()
        self._default_port = default_port
        self._stop: Optional[threading.Event] = None
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with VerticalScroll(id="main_master"):
            yield Label(
                "Servidor Master (thread por cliente, registo no LB, stream até half-close).",
                classes="section_title",
            )
            yield Label(
                "Workers enviam [bold]texto em stream[/]; resposta ``Palavras: N``. "
                "LB: ``MASTER|ip|porta`` + heartbeat.",
                classes="hint",
            )
            yield Label("Escuta", classes="section_title")
            with Horizontal(id="row_master_listen"):
                yield Label("Host:")
                yield Input(master.HOST, id="input_bind_host", placeholder="0.0.0.0")
                yield Label("Porta:")
                yield Input(str(self._default_port), id="input_listen_port", placeholder="5001")
                yield Button("Iniciar", id="btn_master_start", variant="success")
                yield Button("Parar", id="btn_master_stop", variant="error", disabled=True)
            yield Label("Registo automático no Load Balancer", classes="section_title")
            yield Checkbox(
                "Ao iniciar, enviar MASTER|IP|PORTA ao LB (e heartbeat)",
                value=True,
                id="chk_register_lb",
            )
            with Horizontal(id="row_lb_register"):
                yield Label("LB host:")
                yield Input(master.LB_HOST, id="input_lb_host", placeholder="127.0.0.1")
                yield Label("LB porta:")
                yield Input(str(master.LB_PORT), id="input_lb_port", placeholder="5000")
            yield Label(
                "IP anunciado (o LB usa para os workers se ligarem; máquina única: 127.0.0.1).",
                classes="hint",
            )
            yield Input("127.0.0.1", id="input_announce_ip", placeholder="127.0.0.1")
        with Vertical(id="panel_log_pedidos"):
            yield Label("LOG DOS PEDIDOS", id="lbl_log_master", classes="log_panel_title")
            yield Label(
                "Stream (Palavras: N), registo no LB.",
                classes="log_panel_hint",
            )
            yield RichLog(
                id="event_log_master",
                highlight=True,
                markup=True,
                max_lines=200,
                wrap=True,
            )
        yield Footer()

    def _log(self, msg: str) -> None:
        self.query_one("#event_log_master", RichLog).write(msg, scroll_end=True)

    @on(ThreadSafeRichLogLine)
    def on_thread_safe_rich_log_line(self, event: ThreadSafeRichLogLine) -> None:
        if event.widget_id != "#event_log_master":
            return
        self._log(event.line)

    def on_unmount(self) -> None:
        self._stop_server()

    def _stop_server(self) -> None:
        with self._lock:
            stop = self._stop
            sock = self._sock
            self._stop = None
            self._sock = None
            th = self._thread
            self._thread = None
        if stop is not None:
            stop.set()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        if th is not None:
            th.join(timeout=2)

    @on(Button.Pressed, "#btn_master_start")
    def start_server(self) -> None:
        with self._lock:
            if self._sock is not None:
                self._log("[yellow]Já a escutar — pare primeiro.[/]")
                return
        bind_host = self.query_one("#input_bind_host", Input).value.strip() or master.HOST
        port = _parse_port_field(self.query_one("#input_listen_port", Input).value)
        if port is None:
            self._log("[red]Porta inválida.[/]")
            return
        lb_port = _parse_port_field(self.query_one("#input_lb_port", Input).value)
        if lb_port is None:
            self._log("[red]Porta do LB inválida.[/]")
            return
        lb_host = self.query_one("#input_lb_host", Input).value.strip() or master.LB_HOST
        announce_ip = (
            self.query_one("#input_announce_ip", Input).value.strip() or "127.0.0.1"
        )
        do_register = self.query_one("#chk_register_lb", Checkbox).value
        try:
            read_timeout = float(
                os.environ.get("LB_READ_TIMEOUT", str(master.SOCKET_READ_TIMEOUT))
            )
        except ValueError:
            read_timeout = master.SOCKET_READ_TIMEOUT

        stop = threading.Event()
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((bind_host, port))
            bound = int(srv.getsockname()[1])
            srv.listen(8)
        except OSError as e:
            self._log("[red]Bind falhou:[/] %s" % e)
            return

        def log_fn(msg: str) -> None:
            self.post_message(ThreadSafeRichLogLine("#event_log_master", msg))

        reg_tuple: Optional[tuple[str, int, str, int]] = None
        if do_register:
            reg_tuple = (lb_host, lb_port, announce_ip, bound)

        hb_interval = master.HEARTBEAT_INTERVAL_SEC if do_register else None

        def runner() -> None:
            master.run_master_accept_loop(
                srv,
                stop,
                read_timeout,
                log_fn,
                register_first=reg_tuple,
                heartbeat_interval=hb_interval,
            )

        th = threading.Thread(target=runner, daemon=True)
        with self._lock:
            self._stop = stop
            self._sock = srv
            self._thread = th
        th.start()
        self._log(
            "[bold green]MASTER[/] a escutar [bold]%s:%s[/] — log abaixo."
            % (bind_host, bound)
        )
        self.query_one("#btn_master_start", Button).disabled = True
        self.query_one("#btn_master_stop", Button).disabled = False
        self.query_one("#input_listen_port", Input).disabled = True
        self.query_one("#input_bind_host", Input).disabled = True
        self.query_one("#input_lb_host", Input).disabled = True
        self.query_one("#input_lb_port", Input).disabled = True
        self.query_one("#input_announce_ip", Input).disabled = True
        self.query_one("#chk_register_lb", Checkbox).disabled = True

    @on(Button.Pressed, "#btn_master_stop")
    def stop_pressed(self) -> None:
        self._stop_server()
        self._log("[yellow]Servidor parado.[/]")
        self.query_one("#btn_master_start", Button).disabled = False
        self.query_one("#btn_master_stop", Button).disabled = True
        self.query_one("#input_listen_port", Input).disabled = False
        self.query_one("#input_bind_host", Input).disabled = False
        self.query_one("#input_lb_host", Input).disabled = False
        self.query_one("#input_lb_port", Input).disabled = False
        self.query_one("#input_announce_ip", Input).disabled = False
        self.query_one("#chk_register_lb", Checkbox).disabled = False


def main(default_port: int | None = None) -> None:
    dp = default_port if default_port is not None else master.PORT
    MasterTuiApp(default_port=dp).run()


if __name__ == "__main__":
    main()
