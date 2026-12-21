"""Usuários legítimos para o laboratório real, e a checagem de SLA do juiz.

Cada contêiner de usuário benigno roda este módulo com o IP dele em
``--origem``. Os eventos vão para JSONL no formato ``EventoBenigno``; um evento
que não foi atendido (bloqueio, timeout, erro 5xx) conta contra o SLA.

    python -m darwin.benigno usuarios --alvo http://10.66.0.10 --origem 10.66.0.21 \\
        --duracao 3600 --saida logs/benigno_21.jsonl
    python -m darwin.benigno checagem --alvo http://10.66.0.10 --duracao 3600 \\
        --saida logs/checagens.jsonl
"""

from __future__ import annotations

import argparse
import json
import http.cookiejar
import random
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse
from typing import Callable

from .formatos import Checagem, EventoBenigno, escrever_jsonl


@dataclass(frozen=True)
class Passo:
    tipo: str
    metodo: str
    caminho: str
    corpo: dict | None = None


PERSONAS: dict[str, list[Passo]] = {
    "leitora": [
        Passo("pagina", "GET", "/"),
        Passo("pagina", "GET", "/produtos"),
        Passo("pagina", "GET", "/produtos/1"),
    ],
    "cliente": [
        Passo("login", "POST", "/login", {"usuario": "cliente", "senha": "cliente-lab"}),
        Passo("pagina", "GET", "/conta"),
        Passo("logout", "POST", "/logout"),
    ],
    "integracao": [
        Passo("api", "GET", "/api/status"),
        Passo("api", "GET", "/api/produtos?pagina=1"),
    ],
}

# Administração por SSH, só com --ssh. A distraída erra a senha antes de acertar:
# é o tipo de ruído que torna caro bloquear "falha de login".
PERSONAS_SSH: dict[str, list[Passo]] = {
    "admin": [Passo("ssh", "SSH", "uptime", {"usuario": "cliente", "senha": "cliente-lab"})],
    "admin_distraida": [
        Passo("ssh", "SSH", "true", {"usuario": "cliente", "senha": "cliente-lba"}),
        Passo("ssh", "SSH", "uptime", {"usuario": "cliente", "senha": "cliente-lab"}),
    ],
}


def ssh(alvo: str, passo: Passo, timeout: float = 15.0) -> bool:
    """True se o sshd atendeu, mesmo recusando a senha (sshpass sai com 5)."""
    corpo = passo.corpo or {}
    host = urlparse(alvo).hostname
    try:
        r = subprocess.run(
            ["sshpass", "-p", corpo["senha"], "ssh", "-o", "StrictHostKeyChecking=no",
             "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=5", "-o", "LogLevel=ERROR",
             f"{corpo['usuario']}@{host}", passo.caminho],
            capture_output=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode in (0, 5)


def navegador() -> urllib.request.OpenerDirector:
    """Uma visita: guarda o cookie de sessão entre os passos, como um navegador de verdade."""
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def requisitar(alvo: str, passo: Passo, timeout: float = 5.0,
               abridor: urllib.request.OpenerDirector | None = None) -> bool:
    """True se o serviço atendeu: respondeu e não foi erro do servidor."""
    if passo.metodo == "SSH":
        return ssh(alvo, passo, timeout=max(timeout, 15.0))
    dados = json.dumps(passo.corpo).encode() if passo.corpo is not None else None
    req = urllib.request.Request(
        alvo.rstrip("/") + passo.caminho,
        data=dados,
        method=passo.metodo,
        headers={"Content-Type": "application/json", "User-Agent": "panthera-darwin-benigno/0.1"},
    )
    try:
        with (abridor or navegador()).open(req, timeout=timeout) as resp:
            return resp.status < 500
    except urllib.error.HTTPError as erro:
        return erro.code < 500  # 404 ou 401 é resposta; 5xx é serviço fora
    except (urllib.error.URLError, OSError):
        return False  # recusado, timeout, bloqueado


def usuarios(
    alvo: str,
    origem: str,
    duracao_s: float,
    intervalo_s: float,
    rng: random.Random,
    relogio: Callable[[], float] = time.time,
    dormir: Callable[[float], None] = time.sleep,
    com_ssh: bool = False,
) -> list[EventoBenigno]:
    personas = {**PERSONAS, **(PERSONAS_SSH if com_ssh else {})}
    eventos: list[EventoBenigno] = []
    fim = relogio() + duracao_s
    n = 0
    while relogio() < fim:
        persona = rng.choice(sorted(personas))
        visita = navegador()
        for passo in personas[persona]:
            ts = relogio()
            if ts >= fim:
                break
            n += 1
            ok = requisitar(alvo, passo, abridor=visita)
            eventos.append(EventoBenigno(ts=ts, id=f"{origem}-{n:05d}", tipo=f"{persona}:{passo.tipo}", origem=origem, ok=ok))
            dormir(rng.uniform(0.5, 1.5) * intervalo_s)
    return eventos


def checagem(
    alvo: str,
    duracao_s: float,
    intervalo_s: float,
    relogio: Callable[[], float] = time.time,
    dormir: Callable[[float], None] = time.sleep,
) -> list[Checagem]:
    registros: list[Checagem] = []
    fim = relogio() + duracao_s
    while relogio() < fim:
        registros.append(Checagem(ts=relogio(), servico="web", ok=requisitar(alvo, Passo("sla", "GET", "/"))))
        dormir(intervalo_s)
    return registros


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Tráfego legítimo e checagem de SLA do Panthera Darwin.")
    sub = ap.add_subparsers(dest="modo", required=True)
    u = sub.add_parser("usuarios")
    u.add_argument("--origem", required=True, help="IP deste usuário, como o Wazuh vai vê-lo")
    u.add_argument("--intervalo", type=float, default=30.0)
    u.add_argument("--semente", type=int, default=0)
    u.add_argument("--ssh", action="store_true", help="inclui administração por SSH")
    c = sub.add_parser("checagem")
    c.add_argument("--intervalo", type=float, default=60.0)
    for p in (u, c):
        p.add_argument("--alvo", required=True)
        p.add_argument("--duracao", type=float, default=3600.0)
        p.add_argument("--saida", type=Path, required=True)
    args = ap.parse_args(argv)

    if args.modo == "usuarios":
        regs = usuarios(
            args.alvo, args.origem, args.duracao, args.intervalo, random.Random(args.semente), com_ssh=args.ssh
        )
    else:
        regs = checagem(args.alvo, args.duracao, args.intervalo)
    escrever_jsonl(args.saida, regs)
    ok = sum(r.ok for r in regs)
    print(f"{ok}/{len(regs)} atendidos -> {args.saida}")


if __name__ == "__main__":
    main()
