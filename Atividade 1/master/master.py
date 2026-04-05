"""
Master TCP: registo MASTER| no LB, heartbeat, pedidos em stream até fecho → ``Palavras: N``.
Consola: ``python master.py [porta]``. TUI: ``master_tui.py`` usa as mesmas funções.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from datetime import datetime
from typing import Callable, Optional, Tuple

try:
    from rich.markup import escape as _rich_escape
except ImportError:
    def _rich_escape(s: str) -> str:
        return s.replace("[", "\\[")


# --- Configuração por omissão (alinhada com loadbalance na 5000) ---
LB_HOST = "127.0.0.1"
LB_PORT = 5000 ## porta do Load Balancer
HEARTBEAT_INTERVAL_SEC = 3.0 ## intervalo de heartbeat para o Load Balancer
HOST = "0.0.0.0" ## host do Master
PORT = 5001 ## porta do Master

SOCKET_CONNECT_TIMEOUT = 30.0 ## tempo de timeout para a conexão com o Load Balancer
SOCKET_READ_TIMEOUT = 120.0 ## tempo de timeout para a leitura da resposta do Load Balancer


def _ts() -> str: ## retorna a hora atual no formato HH:MM:SS
    return datetime.now().strftime("%H:%M:%S")


def _apply_delay() -> None:
    try: ## tenta aplicar um delay aleatório para simular uma resposta do Master
        d = float(os.environ.get("MASTER_RESPONSE_DELAY", "0"))
    except ValueError:
        d = 0.0 ## se não houver delay, aplica 0 segundos
    if d > 0:
        time.sleep(d)


# register_master_with_lb: registra o Master no Load Balancer
def register_master_with_lb(
    lb_host: str, ## host do Load Balancer
    lb_port: int, ## porta do Load Balancer
    announce_ip: str, ## IP anunciado para os Workers
    listen_port: int, ## porta em que o Master está a escutar
    log: Callable[[str], None], ## função para logar as mensagens
    *,
    verbose_ok: bool = True, ## flag para indicar se deve logar a mensagem de sucesso
) -> None:
    """Liga ao LB e envia ``MASTER|IP|PORTA`` (resposta típica ``OK``, só texto)."""
    msg = (
        f"MASTER|{announce_ip.strip() or '127.0.0.1'}|{listen_port}\n".encode("utf-8")
    )
    try:
        with socket.create_connection(
            (lb_host, lb_port),
            timeout=SOCKET_CONNECT_TIMEOUT,
        ) as s:
            s.settimeout(SOCKET_READ_TIMEOUT)
            s.sendall(msg)
            buf = b""
            while len(buf) < 2048: ## lê a resposta do Load Balancer até 2048 bytes
                chunk = s.recv(2048 - len(buf))
                if not chunk:
                    break
                buf += chunk
                if b"\n" in buf:
                    break
            raw = buf.strip()
            if not raw: ## se a resposta do Load Balancer está vazia
                log("[%s] [yellow]LB resposta vazia[/]" % _ts())
                return
            if raw == b"OK" or raw.upper().startswith(b"OK"): ## se a resposta é OK
                if verbose_ok:
                    log("[%s] [green]Registado no LB:[/] OK (protocolo texto)" % _ts())
                return
            if raw.startswith(b"ERR|"): ## se a resposta é um erro do Load Balancer
                log(
                    "[%s] [red]Registo LB:[/] %s"
                    % (_ts(), _rich_escape(raw.decode("utf-8", errors="replace")[:300]))
                )
                return
            log( ## se a resposta é um texto
                "[%s] [yellow]LB resposta (texto):[/] %s"
                % (
                    _ts(),
                    _rich_escape(raw.decode("utf-8", errors="replace")[:300]),
                )
            )
    except OSError as e: ## erro ao conectar ao Load Balancer
        log("[%s] [red]Registo LB:[/] %s" % (_ts(), _rich_escape(str(e))))


# handle_worker_connection: lê o stream até o cliente fechar o envio (half-close); responde ``Palavras: N``
def handle_worker_connection(
    conn: socket.socket, ## socket do Worker
    read_timeout: float, ## tempo de timeout para a leitura da resposta do Worker
    log: Callable[[str], None], ## função para logar as mensagens
) -> None:
    """Lê o stream até o cliente fechar o envio (half-close); responde ``Palavras: N``."""
    conn.settimeout(read_timeout)
    try: ## tenta obter o endereço do Worker
        peer = conn.getpeername()
    except OSError: ## se não for possível obter o endereço do Worker
        peer = ("?", 0)

    try: ## lê o stream até o Worker fechar o envio
        data = b""
        while True: ## lê o stream até o Worker fechar o envio
            part = conn.recv(8192)
            if not part:
                break
            data += part

        _apply_delay() ## aplica um delay aleatório para simular uma resposta do Master
        text = data.decode("utf-8", errors="replace")
        words = len(text.split()) if text.strip() else 0
        result = "Palavras: %d" % words ## responde com o número de palavras
        conn.sendall(result.encode("utf-8"))
        log( ## loga a resposta do Master para o console
            "[%s] [magenta]Tarefa[/] origem=%s  [bold]%s[/]"
            % (_ts(), _rich_escape(str(peer)), _rich_escape(result))
        )
    except OSError as e: ## erro ao ler o stream do Worker
        log(
            "[%s] [red]ERRO[/] origem=%s  %s"
            % (_ts(), _rich_escape(str(peer)), _rich_escape(str(e)))
        )
    finally:
        try: ## fecha a conexão com o Worker
            conn.close()
        except OSError:
            pass


# accept_loop_forever: aceita ligações até o evento stop ser acionado ou o socket ser fechado
def accept_loop_forever(
    srv: socket.socket, ## socket do servidor
    stop: threading.Event, ## evento para parar o loop
    read_timeout: float, ## tempo de timeout para a leitura da resposta do Worker
    log: Callable[[str], None], ## função para logar as mensagens
) -> None:
    """Aceita ligações até ``stop`` ou fecho do socket."""
    srv.settimeout(0.35)
    while not stop.is_set(): ## aceita ligações até o evento stop ser acionado ou o socket ser fechado
        try:
            conn, _addr = srv.accept()
        except socket.timeout: ## se o timeout for atingido
            continue
        except OSError: ## se ocorrer um erro ao aceitar a ligação
            break

        def run(c: socket.socket = conn) -> None: ## trata a ligação do Worker
            handle_worker_connection(c, read_timeout, log)

        threading.Thread(target=run, daemon=True).start() ## inicia uma nova thread para tratar a ligação do Worker

#run_master_accept_loop: inicia o loop de aceitação de ligações dos Workers
def run_master_accept_loop(
    srv: socket.socket, ## socket do servidor
    stop: threading.Event, ## evento para parar o loop
    read_timeout: float, ## tempo de timeout para a leitura da resposta do Worker
    log_fn: Callable[[str], None], ## função para logar as mensagens
    *,
    register_first: Optional[Tuple[str, int, str, int]] = None, ## opcional: (lb_host, lb_port, announce_ip, listen_port)
    heartbeat_interval: Optional[float] = None,
) -> None:
    """
    Opcional: ``register_first`` = (lb_host, lb_port, announce_ip, listen_port).
    Heartbeat periódico ao LB se ``heartbeat_interval`` > 0 e houver registo.
    Bloqueia até ``stop`` ou erro; não fecha ``srv`` (quem criou fecha ao parar).
    """
    if register_first is not None:# se houver um registo inicial, registra o Master no Load Balancer
        lb_h, lb_p, ann_ip, listen_p = register_first
        register_master_with_lb(lb_h, lb_p, ann_ip, listen_p, log_fn)

    if register_first is not None and heartbeat_interval and heartbeat_interval > 0:# se houver um registo inicial e o intervalo de heartbeat for maior que 0, inicia um thread para enviar heartbeat ao Load Balancer
        lb_h, lb_p, ann_ip, listen_p = register_first

        def hb() -> None: ## thread para enviar heartbeat ao Load Balancer  
            while True: ## envia heartbeat ao Load Balancer até o evento stop ser acionado ou o timeout ser atingido
                if stop.wait(timeout=heartbeat_interval):
                    break
                register_master_with_lb( ## registra o Master no Load Balancer
                    lb_h, lb_p, ann_ip, listen_p, log_fn, verbose_ok=False
                )

        threading.Thread(target=hb, daemon=True).start() ## inicia a thread para enviar heartbeat ao Load Balancer

    accept_loop_forever(srv, stop, read_timeout, log_fn) ## inicia o loop de aceitação de ligações dos Workers


def start() -> None: ## inicia o Master
    """Modo consola: ``python master.py [porta]``."""
    listen_port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    read_timeout = float( ## tempo de timeout para a leitura da resposta do Worker
        os.environ.get("LB_READ_TIMEOUT", str(SOCKET_READ_TIMEOUT))
    )

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM) ## cria um socket TCP
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) ## permite reutilizar a porta
    try:
        srv.bind((HOST, listen_port)) ## associa o socket a um endereço e porta
    except OSError as e:
        print("Bind falhou:", e) ## se ocorrer um erro ao associar o socket a um endereço e porta
        return
    bound = int(srv.getsockname()[1]) ## obtém a porta associada ao socket
    srv.listen(8)

    def log_print(msg: str) -> None: ## função para logar as mensagens  
        print(msg) ## loga a mensagem para o console

    print("MASTER rodando porta", bound, "| LB", LB_HOST, LB_PORT, "| heartbeat", HEARTBEAT_INTERVAL_SEC, "s") ## loga a mensagem para o console
    stop = threading.Event() ## evento para parar o loop
    run_master_accept_loop(
        srv, ## socket do servidor
        stop, ## evento para parar o loop
        read_timeout, ## tempo de timeout para a leitura da resposta do Worker
        log_print, ## função para logar as mensagens
        register_first=(LB_HOST, LB_PORT, "127.0.0.1", bound), ## (lb_host, lb_port, announce_ip, listen_port)
        heartbeat_interval=HEARTBEAT_INTERVAL_SEC, ## intervalo de heartbeat para o Load Balancer
    ) ## inicia o loop de aceitação de ligações dos Workers 


if __name__ == "__main__":
    start()
