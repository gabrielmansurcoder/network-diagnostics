#!/usr/bin/env python3
"""Diagnóstico básico de rede: DNS, porta TCP e ping.

Usa somente a biblioteca padrão do Python. Projeto de estudo.

Códigos de saída:
    0  a verificação passou (nome resolvido, porta aberta ou ping respondido)
    1  a verificação falhou (sem resolução, porta fechada/sem resposta,
       ping sem resposta)
    2  erro de uso ou de validação dos argumentos
    3  erro inesperado durante a execução
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import platform
import re
import socket
import subprocess
import sys
import time

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_USAGE = 2
EXIT_INTERNAL = 3

# Nome de host válido: letras, números, hífen e pontos. Sem espaços,
# sem caracteres de shell e sem começar ou terminar com hífen/ponto.
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def validate_host(host: str) -> str:
    """Valida um nome de host ou endereço IP e devolve o valor limpo.

    Levanta ValueError para qualquer entrada fora do formato esperado.
    A validação é feita antes de qualquer chamada de rede ou subprocesso.
    """
    if not isinstance(host, str):
        raise ValueError("host deve ser um texto")
    host = host.strip()
    if not host:
        raise ValueError("host vazio")
    # Endereço IP (v4 ou v6) válido passa direto.
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if not _HOSTNAME_RE.match(host):
        raise ValueError(f"host inválido: {host!r}")
    return host


def validate_port(port: int) -> int:
    if not isinstance(port, int) or isinstance(port, bool):
        raise ValueError("porta deve ser um número inteiro")
    if not 1 <= port <= 65535:
        raise ValueError("porta deve estar entre 1 e 65535")
    return port


def validate_timeout(timeout: float) -> float:
    if timeout is None or not (0 < float(timeout) <= 30):
        raise ValueError("timeout deve ser maior que 0 e no máximo 30 segundos")
    return float(timeout)


def validate_count(count: int) -> int:
    if not isinstance(count, int) or isinstance(count, bool):
        raise ValueError("quantidade deve ser um número inteiro")
    if not 1 <= count <= 10:
        raise ValueError("quantidade deve estar entre 1 e 10")
    return count


def _result(check, target, ok, elapsed_ms, details, error=None):
    return {
        "check": check,
        "target": target,
        "ok": ok,
        "elapsed_ms": round(elapsed_ms, 2),
        "details": details,
        "error": error,
    }


def resolve_dns(host: str, resolver=None) -> dict:
    """Resolve um nome para endereços IP usando getaddrinfo."""
    host = validate_host(host)
    resolver = resolver or socket.getaddrinfo
    start = time.monotonic()
    try:
        infos = resolver(host, None)
    except (socket.gaierror, UnicodeError) as exc:
        elapsed = (time.monotonic() - start) * 1000
        return _result("dns", host, False, elapsed, {"addresses": []}, str(exc))
    elapsed = (time.monotonic() - start) * 1000
    addresses = []
    for info in infos:
        sockaddr = info[4]
        address = sockaddr[0]
        if address not in addresses:
            addresses.append(address)
    return _result(
        "dns", host, bool(addresses), elapsed, {"addresses": addresses},
        None if addresses else "nenhum endereço retornado",
    )


def check_tcp_port(host: str, port: int, timeout: float = 3.0,
                   connector=None) -> dict:
    """Tenta abrir uma conexão TCP e informa se a porta respondeu."""
    host = validate_host(host)
    port = validate_port(port)
    timeout = validate_timeout(timeout)
    connector = connector or socket.create_connection
    start = time.monotonic()
    try:
        connection = connector((host, port), timeout=timeout)
    except ConnectionRefusedError as exc:
        elapsed = (time.monotonic() - start) * 1000
        return _result("tcp-port", host, False, elapsed,
                       {"port": port, "state": "closed"}, str(exc))
    except (socket.timeout, TimeoutError) as exc:
        elapsed = (time.monotonic() - start) * 1000
        return _result("tcp-port", host, False, elapsed,
                       {"port": port, "state": "timeout"},
                       str(exc) or "tempo esgotado")
    except OSError as exc:
        elapsed = (time.monotonic() - start) * 1000
        return _result("tcp-port", host, False, elapsed,
                       {"port": port, "state": "error"}, str(exc))
    elapsed = (time.monotonic() - start) * 1000
    try:
        connection.close()
    except Exception:
        pass
    return _result("tcp-port", host, True, elapsed,
                   {"port": port, "state": "open"})


def build_ping_command(host: str, count: int = 4, timeout: float = 2.0,
                       system: str | None = None) -> list[str]:
    """Monta o comando de ping como lista de argumentos (sem shell)."""
    host = validate_host(host)
    count = validate_count(count)
    timeout = validate_timeout(timeout)
    system = (system or platform.system()).lower()
    if system == "windows":
        # -n: quantidade; -w: espera por resposta, em milissegundos.
        return ["ping", "-n", str(count), "-w", str(int(timeout * 1000)), host]
    if system == "darwin":
        # No macOS, -W é em milissegundos.
        return ["ping", "-c", str(count), "-W", str(int(timeout * 1000)), host]
    # Linux e demais sistemas com ping do iputils: -W em segundos.
    wait = max(1, int(round(timeout)))
    return ["ping", "-c", str(count), "-W", str(wait), host]


def run_ping(host: str, count: int = 4, timeout: float = 2.0,
             runner=None, system: str | None = None) -> dict:
    """Executa o ping do sistema sem shell e com argumentos validados."""
    host = validate_host(host)
    command = build_ping_command(host, count=count, timeout=timeout,
                                 system=system)
    runner = runner or subprocess.run
    # Tempo total máximo: espera por resposta de cada pacote, mais folga.
    total_timeout = timeout * count + 5
    start = time.monotonic()
    try:
        completed = runner(
            command,
            shell=False,
            capture_output=True,
            text=True,
            timeout=total_timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        elapsed = (time.monotonic() - start) * 1000
        return _result("ping", host, False, elapsed,
                       {"command": command, "returncode": None},
                       f"comando ping não encontrado: {exc}")
    except subprocess.TimeoutExpired:
        elapsed = (time.monotonic() - start) * 1000
        return _result("ping", host, False, elapsed,
                       {"command": command, "returncode": None},
                       "ping excedeu o tempo total permitido")
    elapsed = (time.monotonic() - start) * 1000
    output = (completed.stdout or "").strip()
    if not output:
        # Alguns sistemas escrevem o motivo da falha no stderr.
        output = (completed.stderr or "").strip()
    ok = completed.returncode == 0
    return _result(
        "ping", host, ok, elapsed,
        {"command": command, "returncode": completed.returncode,
         "output": output},
        None if ok else "sem resposta ao ping",
    )


def format_text(result: dict) -> str:
    status = "OK" if result["ok"] else "FALHA"
    lines = [
        f"[{status}] {result['check']} -> {result['target']} "
        f"({result['elapsed_ms']:.2f} ms)"
    ]
    details = result["details"]
    if result["check"] == "dns" and details.get("addresses"):
        for address in details["addresses"]:
            lines.append(f"  endereço: {address}")
    if result["check"] == "tcp-port":
        lines.append(f"  porta {details['port']}: {details['state']}")
    if result["check"] == "ping" and details.get("output"):
        for line in details["output"].splitlines():
            lines.append(f"  {line}")
    if result["error"]:
        lines.append(f"  erro: {result['error']}")
    return "\n".join(lines)


def _add_common(parser):
    parser.add_argument("host", help="nome de host ou endereço IP")
    parser.add_argument("--json", action="store_true",
                        help="imprime o resultado em JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netdiag",
        description="Diagnóstico básico de rede: DNS, porta TCP e ping.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    dns = subparsers.add_parser("dns", help="resolve um nome via DNS")
    _add_common(dns)

    port = subparsers.add_parser("port", help="testa uma porta TCP")
    _add_common(port)
    port.add_argument("port", type=int, help="porta TCP (1 a 65535)")
    port.add_argument("--timeout", type=float, default=3.0,
                      help="tempo de espera em segundos (padrão: 3)")

    ping = subparsers.add_parser("ping", help="executa ping sem shell")
    _add_common(ping)
    ping.add_argument("--count", type=int, default=4,
                      help="quantidade de pacotes (1 a 10, padrão: 4)")
    ping.add_argument("--timeout", type=float, default=2.0,
                      help="espera por resposta em segundos (padrão: 2)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "dns":
            result = resolve_dns(args.host)
        elif args.command == "port":
            result = check_tcp_port(args.host, args.port,
                                    timeout=args.timeout)
        elif args.command == "ping":
            result = run_ping(args.host, count=args.count,
                              timeout=args.timeout)
        else:  # pragma: no cover - argparse já limita os comandos
            parser.error(f"comando desconhecido: {args.command}")
            return EXIT_USAGE
    except ValueError as exc:
        print(f"erro de validação: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:  # erro não previsto
        print(f"erro inesperado: {exc}", file=sys.stderr)
        return EXIT_INTERNAL

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_text(result))
    return EXIT_OK if result["ok"] else EXIT_CHECK_FAILED


if __name__ == "__main__":
    sys.exit(main())
