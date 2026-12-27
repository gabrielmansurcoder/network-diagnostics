# Diagnóstico de rede (network-diagnostics)

Ferramenta de linha de comando em Python para as três verificações
mais comuns no início de um diagnóstico de rede: resolver um nome
via DNS, testar se uma porta TCP responde e executar ping.

> **Projeto de estudo.** Este repositório foi criado para estudo e
> laboratório. Ele não é um sistema em produção e os exemplos usam
> apenas nomes e endereços reservados para documentação.

## O problema

Quando um serviço "não abre", a primeira dúvida é onde está a falha:
o nome não resolve, a porta não responde ou a máquina nem sequer
responde ao ping. Fazer essas três verificações na mão, em comandos
separados e com saídas diferentes, toma tempo e dificulta registrar
o resultado. Esta ferramenta reúne as três em uma interface única,
com saída legível para leitura imediata e saída em JSON para
guardar ou tratar depois.

## Requisitos

- Python 3.10 ou mais recente.
- Nenhuma biblioteca externa: só a biblioteca padrão.
- Para o comando `ping`, o utilitário `ping` do sistema operacional
  (presente no Windows, no Linux e no macOS).

## Uso

Resolver um nome via DNS:

```bash
python netdiag.py dns example.com
```

Testar uma porta TCP, com tempo de espera de 2 segundos:

```bash
python netdiag.py port 192.0.2.10 443 --timeout 2
```

Executar ping com 4 pacotes:

```bash
python netdiag.py ping 192.0.2.10 --count 4
```

Qualquer comando aceita `--json` para imprimir o resultado em JSON:

```bash
python netdiag.py dns example.com --json
```

```json
{
  "check": "dns",
  "target": "example.com",
  "ok": true,
  "elapsed_ms": 12.4,
  "details": {
    "addresses": ["192.0.2.10"]
  },
  "error": null
}
```

Os endereços `192.0.2.10` e o nome `example.com` são exemplos
reservados para documentação; substitua pelos valores que você
quer testar.

## Códigos de saída

| Código | Significado |
| ---: | --- |
| 0 | A verificação passou: nome resolvido, porta aberta ou ping respondido. |
| 1 | A verificação falhou: sem resolução, porta fechada ou sem resposta, ping sem resposta. |
| 2 | Erro de uso ou de validação dos argumentos. |
| 3 | Erro inesperado durante a execução. |

Com esses códigos, a ferramenta pode ser chamada de um script maior
que decide o próximo passo conforme o resultado.

## Segurança da entrada

O host informado é validado antes de qualquer chamada: só são
aceitos nomes de host e endereços IP em formato válido. Espaços e
caracteres de shell são recusados. O ping é executado como lista de
argumentos, sem shell (`shell=False`), com quantidade de pacotes e
tempos de espera limitados.

## Testes

Os testes não usam rede externa: trabalham com simulações (mocks) e
com uma porta aberta temporariamente em `127.0.0.1`.

```bash
python -m unittest discover -s tests -v
```

## Limites

- O teste de porta confirma apenas que a conexão TCP foi aceita.
  Ele não verifica se o serviço por trás da porta está respondendo
  corretamente ao protocolo dele.
- Porta sem resposta pode significar firewall descartando os
  pacotes, e não necessariamente serviço parado. O resultado
  `timeout` deve ser lido com esse cuidado.
- O ping depende do utilitário do sistema e pode ser bloqueado por
  firewall mesmo com a máquina no ar.
- A resolução DNS usa o resolvedor configurado no sistema
  operacional, sem consulta direta a um servidor específico.

## Licença

MIT. Veja o arquivo [LICENSE](LICENSE).
