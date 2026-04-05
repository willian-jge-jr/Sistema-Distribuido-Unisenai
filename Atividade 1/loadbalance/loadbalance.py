"""
Load Balancer TCP: MASTER| / HEARTBEAT| e WORKER (round-robin entre masters vivos).
Pode correr em consola (bloqueante) ou em thread via start_server() / stop_server() para a TUI.
"""

from __future__ import annotations

import socket
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

# Ficheiro de log ao lado deste módulo (append, UTF-8)
LOG_FILE = Path(__file__).resolve().parent / "log.log"
_log_file_lock = threading.Lock()

# Configurações 
HOST = "0.0.0.0"
PORT = 5000

HEARTBEAT_STALE_SEC = 10.0 ## tempo de vida do master
CLEANUP_INTERVAL_SEC = 2.0 ## intervalo de limpeza dos masters

lock = threading.Lock() ## lock para acesso concorrente ao estado do LB
master_last_seen: dict[tuple[str, int], float] = {} ## último heartbeat de cada master
master_order: list[tuple[str, int]] = [] ## ordem de registo dos masters (RR)
rr_index = 0 ## índice para o round-robin

_log_hooks: list[Callable[[str], None]] = [] ## callbacks para cada linha de log
_cleanup_started = False ## flag para indicar que a thread de limpeza dos masters está a correr
_cleanup_lock = threading.Lock() ## lock para acesso concorrente à thread de limpeza dos masters

_server_socket: Optional[socket.socket] = None ## socket do servidor TCP
_server_thread: Optional[threading.Thread] = None ## thread do servidor TCP
_stop_server = threading.Event() ## evento para parar o servidor TCP

# add_log_hook: registra um callback para cada linha de log (útil para RichLog na TUI)
def add_log_hook(fn: Callable[[str], None]) -> None:
    """Regista callback para cada linha de log (útil para RichLog na TUI)."""
    _log_hooks.append(fn)

# clear_log_hooks: limpa os callbacks de log
def clear_log_hooks() -> None:
    _log_hooks.clear()
# _append_log_file: grava uma linha em log.log (texto plano; markup Rich não é usado aqui)
def _append_log_file(msg: str) -> None:
    """Grava uma linha em log.log (texto plano; markup Rich não é usado aqui)."""
    line = "%s %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg.replace("\n", " "))
    with _log_file_lock:
        try:
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass


# _emit_log: emite o log para o console, log.log e hooks
def _emit_log(msg: str) -> None:
    print(msg)
    _append_log_file(msg)
    for h in list(_log_hooks):
        try:
            h(msg)
        except Exception:
            pass

# touch_master: atualiza o último heartbeat do master
def touch_master(ip: str, port: int) -> None:
    key = (ip, port)
    now = time.time()
    with lock:
        if key not in master_last_seen:
            master_order.append(key)
            _emit_log(f"[LB] MASTER registado -> {ip}:{port}")
        master_last_seen[key] = now

# _alive_keys: retorna os masters que enviaram heartbeat
def _alive_keys(now: float) -> list[tuple[str, int]]:
    return [
        k
        for k in master_order
        if k in master_last_seen
        and (now - master_last_seen[k] <= HEARTBEAT_STALE_SEC)
    ]

# round-robin é um algoritmo de balanceamento de carga que distribui as solicitações entre os servidores de forma equitativa
# get_master: retorna o master para o round-robin
def get_master():
    global rr_index
    now = time.time()
    with lock:
        alive = _alive_keys(now) ## retorna os masters que enviaram heartbeat
        if not alive:
            return None ## se não houver masters vivos, retorna None
        pick = alive[rr_index % len(alive)] ## seleciona o master para o round-robin
        rr_index += 1 ## incrementa o índice para o próximo master
    return pick ## retorna o master para o round-robin

# masters_snapshot: estado atual para painel (ordem de registo RR)
def masters_snapshot() -> list[dict[str, Any]]:
    """Estado atual para painel (ordem de registo RR)."""
    now = time.time()
    with lock:# obtém o estado atual dos masters
        rows: list[dict[str, Any]] = []
        for i, k in enumerate(master_order):
            if k not in master_last_seen: ## se o master não está registrado, continua para o próximo master
                continue
            ip, port = k ## obtém o IP e a porta do master
            seen = master_last_seen[k]
            age = now - seen ## calcula a idade do master
            alive = age <= HEARTBEAT_STALE_SEC ## verifica se o master está vivo
            rows.append(
                {
                    "id": i + 1, ## id do master
                    "host": ip,
                    "port": port,
                    "registered": True, ## indica se o master está registrado
                    "healthy": alive,
                    "process_alive": True, ## indica se o processo do master está vivo
                    "last_hb": f"{age:.1f}s atrás",
                    "status": "vivo" if alive else "sem heartbeat", ## indica o status do master
                }
            )
        return rows ## retorna o estado atual dos masters

# reset_state: limpa o estado do LB
def reset_state() -> tuple[bool, str]:
    """Limpa masters (útil para demonstração na TUI)."""
    with lock: ## limpa o estado dos masters
        master_last_seen.clear()
        master_order.clear()
    global rr_index ## reinicia o índice para o round-robin     
    rr_index = 0 ## reinicia o índice para o round-robin 
    return True, "[green]Estado do LB reposto (lista de masters limpa).[/]"

# _cleanup_stale_masters: limpa os masters que não enviaram heartbeat
def _cleanup_stale_masters() -> None:
    while True:
        time.sleep(CLEANUP_INTERVAL_SEC)
        now = time.time()
        with lock: ## limpa os masters que não enviaram heartbeat
            stale = [
                k
                for k, seen in list(master_last_seen.items())
                if now - seen > HEARTBEAT_STALE_SEC
            ] ## retorna os masters que não enviaram heartbeat
            for k in stale: ## limpa os masters que não enviaram heartbeat
                ip, port = k ## obtém o IP e a porta do master
                del master_last_seen[k] ## remove o master da lista de masters
                if k in master_order: ## remove o master da lista de masters
                    master_order.remove(k) ## remove o master da lista de masters
                _emit_log(f"[LB] Master {ip}:{port} removido por timeout (sem heartbeat)") ## loga a mensagem para o console

# _ensure_cleanup_thread: garante que a thread de limpeza dos masters está a correr
def _ensure_cleanup_thread() -> None:
    global _cleanup_started ## indica se a thread de limpeza dos masters está a correr  
    with _cleanup_lock: ## garante que a thread de limpeza dos masters está a correr
        if _cleanup_started: ## se a thread de limpeza dos masters está a correr, retorna
            return
        threading.Thread(target=_cleanup_stale_masters, daemon=True).start() ## inicia a thread de limpeza dos masters
        _cleanup_started = True ## indica que a thread de limpeza dos masters está a correr

# handle_client: lida com as mensagens dos clients
def handle_client(conn: socket.socket, addr: Any) -> None:  ## trata as mensagens dos clients
    try:
        raw = conn.recv(1024) ## recebe a mensagem do client
        if not raw:
            return ## se não receber a mensagem, retorna
        msg = raw.decode(errors="replace").strip() ## decodifica a mensagem
        parts = msg.split("|") ## separa a mensagem em partes

        if len(parts) >= 3 and parts[0] in ("MASTER", "HEARTBEAT"):# se a mensagem é MASTER ou HEARTBEAT
            ip = parts[1].strip() ## obtém o IP do master
            port = int(parts[2].strip()) ## obtém a porta do master
            touch_master(ip, port) ## atualiza o último heartbeat do master
            conn.sendall(b"OK") ## envia a resposta para o client

        elif parts and parts[0] == "WORKER": # se a mensagem é WORKER
            master = get_master()
            if master is None: ## se não houver master, envia a resposta para o client
                conn.sendall(b"NO_MASTER") ## envia a resposta para o client
            else: ## se houver master, envia a resposta para o client
                ip, port = master ## obtém o IP e a porta do master
                _emit_log(f"[LB] Worker {addr} → MASTER {ip}:{port}") ## loga a mensagem para o console
                conn.sendall(f"{ip}|{port}".encode()) ## envia a resposta para o client

    except Exception as e: ## se ocorrer um erro, loga a mensagem para o console
        _emit_log(f"[LB] Erro ao atender {addr}: {e}")
    finally:
        conn.close()

# accept_loop: aceita novas conexões e as trata em threads separadas
def _accept_loop(sock: socket.socket) -> None:
    sock.settimeout(0.5)
    while not _stop_server.is_set():# aceita novas conexões e as trata em threads separadas
        try:
            conn, addr = sock.accept()
        except socket.timeout: ## se o timeout for atingido, continua para a próxima conexão
            continue
        except OSError: ## se ocorrer um erro, termina o loop
            break
        if _stop_server.is_set(): ## se o evento de parar o servidor está acionado, termina o loop
            try:
                conn.close() ## fecha a conexão com o client
            except OSError:
                pass
            break
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start() ## inicia uma nova thread para tratar a conexão do client

# start_server: inicia o servidor TCP e inicia o loop de aceitação
def start_server(
    bind_host: Optional[str] = None, ## host do servidor
    bind_port: Optional[int] = None, ## porta do servidor
) -> tuple[bool, str]:
    """
    Arranca o frontal TCP numa thread em background.
    Devolve (ok, mensagem para o log).
    """
    global _server_socket, _server_thread ## globaliza as variáveis do servidor
    
    bind_host = HOST if bind_host is None else bind_host.strip() or HOST
    bind_port = PORT if bind_port is None else bind_port ## define o host e a porta do servidor

    stop_server() ## para o servidor

    _ensure_cleanup_thread() ## garante que a thread de limpeza dos masters está a correr   

    try:# tenta criar o socket do servidor
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM) ## cria o socket do servidor
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) ## permite reutilizar a porta
        srv.bind((bind_host, bind_port)) ## associa o socket a um endereço e porta
        srv.listen() ## inicia a escuta por conexões
    except OSError as e:
        return False, f"Bind falhou: {e}" ## se ocorrer um erro, retorna False e a mensagem de erro

    _stop_server.clear() ## limpa o evento de parar o servidor
    _server_socket = srv
    _server_thread = threading.Thread(target=_accept_loop, args=(srv,), daemon=True) ## inicia uma nova thread para tratar as conexões do servidor  
    _server_thread.start() ## inicia a thread do servidor

    msg = ( ## mensagem de log
        f"[LB] Escutando {bind_host}:{bind_port} " ## mensagem de log
        f"(stale={HEARTBEAT_STALE_SEC}s, cleanup {CLEANUP_INTERVAL_SEC}s)" ## mensagem de log
    )
    _emit_log(msg) ## emite o log para o console, log.log e hooks
    return True, msg ## retorna True e a mensagem de log

# stop_server: para o servidor TCP
def stop_server() -> None:
    """Para o frontal TCP (desbloqueia o accept)."""
    global _server_socket, _server_thread ## globaliza as variáveis do servidor

    _stop_server.set() ## define o evento de parar o servidor
    if _server_socket is not None:
        try:
            _server_socket.close() ## fecha o socket do servidor
        except OSError:
            pass
        _server_socket = None ## define o socket do servidor como None
    _server_thread = None ## define a thread do servidor como None

# start_console: inicia o servidor TCP e inicia o loop de aceitação
def start_console() -> None:
    """Modo consola: bloqueia a thread atual (comportamento clássico)."""
    _ensure_cleanup_thread() ## garante que a thread de limpeza dos masters está a correr   

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM) ## cria o socket do servidor
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) ## permite reutilizar a porta
    server.bind((HOST, PORT)) ## associa o socket a um endereço e porta
    server.listen() ## inicia a escuta por conexões
    _emit_log( ## emite o log para o console, log.log e hooks
        f"[LB] Escutando {HOST}:{PORT} "
        f"(heartbeat/stale={HEARTBEAT_STALE_SEC}s, cleanup a cada {CLEANUP_INTERVAL_SEC}s)" ## mensagem de log
    )

    while True:# aceita novas conexões e as trata em threads separadas
        conn, addr = server.accept() ## aceita uma nova conexão
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start() ## inicia uma nova thread para tratar a conexão do client        


# start: inicia o servidor TCP e inicia o loop de aceitação
def start() -> None:
    """Ponto de entrada consola: `python loadbalance.py`."""
    start_console() ## inicia o servidor TCP e inicia o loop de aceitação


if __name__ == "__main__":
    start() ## inicia o servidor TCP e inicia o loop de aceitação
