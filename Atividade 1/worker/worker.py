import socket
from typing import Optional, Tuple

# Configurações do Load Balancer (omissão para get_master sem argumentos)
LB_HOST = "127.0.0.1"
LB_PORT = 5000

MasterAddr = Tuple[str, int]

# get_master: solicita ao Load Balancer qual Master usar (mensagem WORKER)
def get_master(
    lb_host: Optional[str] = None,  ## host do Load Balancer
    lb_port: Optional[int] = None,  ## porta do Load Balancer
) -> Tuple[Optional[MasterAddr], str]:
    """
    Solicita ao Load Balancer qual Master usar (mensagem WORKER).

    Devolve (master, mensagem). master é None se falhar ou NO_MASTER.
    """
    host = LB_HOST if lb_host is None else lb_host  ## host do Load Balancer
    port = LB_PORT if lb_port is None else lb_port  ## porta do Load Balancer

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try: ## tenta conectar ao Load Balancer e enviar a mensagem WORKER
        s.settimeout(30.0)
        s.connect((host, port))
        s.sendall(b"WORKER")
        raw = s.recv(4096)
        if not raw: ## se o Load Balancer fechou a conexão sem resposta
            return None, "LB fechou sem resposta"
        data = raw.decode(errors="replace").strip()
        if data == "NO_MASTER": ## se nenhum master está disponível
            return None, "Nenhum master disponível (NO_MASTER)"
        if "|" not in data: ## se a resposta não contém um pipe
            return None, f"Resposta inesperada do LB: {data!r}"
        ip, port_s = data.split("|", 1) ## separa o IP e a porta
        ip = ip.strip()
        try: ## tenta converter a porta para inteiro
            mp = int(port_s.strip())
        except ValueError:
            return None, f"Porta inválida na rota: {port_s!r}"
        return (ip, mp), "Rota do LB recebida"
    except OSError as e: ## erro ao conectar ao Load Balancer
        return None, f"Erro ao contactar LB: {e}"
    finally: ## fecha a conexão com o Load Balancer
        s.close()

# send_task: envia a tarefa diretamente ao Master (stream + SHUT_WR), lê resposta até EOF
def send_task(master: MasterAddr, text: str) -> Tuple[bool, str]:
    """
    Envia a tarefa diretamente ao Master (stream + SHUT_WR), lê resposta até EOF.

    Devolve (True, corpo) ou (False, mensagem de erro).
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try: ## tenta conectar ao Master e enviar a tarefa
        s.settimeout(60.0)
        s.connect(master) ## conecta ao Master
        s.sendall(text.encode("utf-8")) ## envia a tarefa para o Master
        s.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = [] ## lista para armazenar as partes da resposta
        while True: ## lê a resposta do Master até EOF
            part = s.recv(4096)
            if not part:
                break
            chunks.append(part)
        body = b"".join(chunks).decode("utf-8", errors="replace")
        return True, body
    except OSError as e:
        return False, f"Master falhou: {e}"
    finally: ## fecha a conexão com o Master
        try:
            s.close()
        except OSError:
            pass

# start: loop principal do Worker (consola)
def start() -> None:
    """Loop principal do Worker (consola)."""
    while True:
        text = input("\nDigite o texto (ou 'sair'): ")

        if text.lower() == "sair":
            print("Worker finalizado")
            break

        master, route_msg = get_master()
        if master is None: ## se não há Master disponível
            print(route_msg)
            continue
        ## se o Master está disponível, envia a tarefa para o Master
        print("Worker conectado ao MASTER", master, f"({route_msg})")
        ok, body = send_task(master, text)
        if ok:
            print("Resultado:", body)
            continue

        print(body)
        print("Solicitando novo master ao LoadBalancer…")
        master2, msg2 = get_master()
        if master2 is None: ## se não há Master disponível
            print(msg2)
            continue
        h2, p2 = master2 ## separa o IP e a porta do segundo Master 
        if (h2, p2) == master: ## se o segundo Master é o mesmo que o primeiro
            print("LB devolveu o mesmo master; abortar segunda tentativa.")
            continue
        print("Segunda rota:", f"{h2}:{p2}", f"({msg2})")
        ok2, body2 = send_task(master2, text)
        if ok2:
            print("Resultado (2ª tentativa):", body2)
        else:
            print("Falha na 2ª tentativa:", body2)


if __name__ == "__main__":
    start()
