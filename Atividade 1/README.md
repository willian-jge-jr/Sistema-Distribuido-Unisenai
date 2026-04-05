# Sistemas Distribuídos — Load Balancer, Master e Worker

Projeto didático em Python: um **Load Balancer** TCP distribui workers entre **masters** com **round-robin**; só entram na rotação masters que enviam **heartbeat** (`MASTER|…`) dentro do tempo limite.

## Requisitos

- Python 3.10+ (testado com 3.14)
- Dependências (raiz do projeto):

```bash
pip install -r requirements.txt
```

`textual` e `rich` são necessários para as interfaces TUI (`*_tui.py`). O modo consola dos serviços principais usa sobretudo a biblioteca padrão.

## Ordem recomendada ao correr

1. **Load Balancer** — escuta na porta **5000** por omissão.
2. **Master** — escolhe uma porta livre (ex.: **7001**); regista-se no LB e envia heartbeat periódico.
3. **Worker** — contacta o LB para obter `host|porta` do master e envia a tarefa **em stream** diretamente ao master.

## Load Balancer (`loadbalance/`)

| Modo | Comando | Notas |
|------|---------|--------|
| Consola | `cd loadbalance` → `python loadbalance.py` | Bloqueia no terminal; bind `0.0.0.0:5000` por omissão. |
| TUI | `cd loadbalance` → `python loadbalance_tui.py` | Interface Textual; host/porta configuráveis; botão para reiniciar o frontal e repor estado. |

**Protocolo (texto):**

- `MASTER|IP|PORTA` ou `HEARTBEAT|IP|PORTA` — atualiza o master na lista e o instante do último sinal.
- `WORKER` — resposta `IP|PORTA` do próximo master (round-robin entre **vivos**) ou `NO_MASTER`.

**Log em ficheiro:** todas as linhas emitidas pelo balanceador (via `_emit_log`) são também acrescentadas a `loadbalance/log.log` (UTF-8, uma linha por evento com data/hora).

## Master (`master/`)

| Modo | Comando | Notas |
|------|---------|--------|
| Consola | `cd master` → `python master.py [porta]` | Porta por omissão **5001** se não passar argumento. |
| TUI | `cd master` → `python master_tui.py` | Arranque/paragem, registo no LB e heartbeat opcionais na interface. |

Por omissão o master regista-se em `127.0.0.1:5000` (LB) e anuncia `127.0.0.1` com a porta em que escuta. O **heartbeat** (intervalo ~3 s) é necessário para o LB não remover o master após ~10 s sem sinal.

**Trabalho do worker:** o master lê o **stream** até o cliente fechar o envio (`SHUT_WR`) e responde com texto `Palavras: N`.

## Worker (`worker/`)

| Modo | Comando | Notas |
|------|---------|--------|
| Consola | `cd worker` → `python worker.py` | Pedido de texto interativo; `sair` termina. |
| TUI | `cd worker` → `python worker_tui.py` | Campos para LB, texto da tarefa; failover com segundo pedido ao LB se o master falhar. |

Por omissão o worker usa LB em `127.0.0.1:5000`. A lógica de rede está em `worker/worker.py`; a TUI só apresenta o layout e chama essas funções.

## Exemplo rápido (três terminais + um quarto opcional)

**Terminal 1 — LB**

```bash
cd loadbalance
python loadbalance.py
```

**Terminal 2 — Master na porta 7001**

```bash
cd master
python master.py 7001
```

**Terminal 3 — Worker (consola)**

```bash
cd worker
python worker.py
```

Digite um texto quando pedido; o worker obtém a rota no LB, liga ao master e mostra `Palavras: …`.

Se usar **vários masters**, arranque cada um noutra porta (ex.: 7001, 7002); o LB faz round-robin entre os que estão **com heartbeat válido**.

## Variáveis de ambiente úteis

- **`MASTER_RESPONSE_DELAY`** — atraso em segundos antes do master responder (útil para testes).
- **`LB_READ_TIMEOUT`** — timeout de leitura em sockets no master (consola/TUI).

## Estrutura resumida

```
Atividade 1/
├── requirements.txt
├── loadbalance/
│   ├── loadbalance.py      # núcleo do LB
│   ├── loadbalance_tui.py
│   ├── log.log             # gerado em runtime
│   └── lb_app/
├── master/
│   ├── master.py
│   ├── master_tui.py
│   └── master_app/
└── worker/
    ├── worker.py
    ├── worker_tui.py
    └── worker_app/
```

Em cada pasta `loadbalance/`, `master/` e `worker/` pode existir um `requirements.txt` local; para instalar tudo a partir da raiz, use o `requirements.txt` do projeto.
