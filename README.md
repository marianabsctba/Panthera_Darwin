# Panthera Darwin

> Big Brother Cyber Brasil: um reality show evolutivo de cibersegurança.

Laboratório isolado em que dois agentes de IA se enfrentam: um no **Red Team**, outro no **Blue Team**. A cada rodada, os dois adaptam suas estratégias com base nos resultados anteriores. A pergunta central é: **o Blue aprende mais rápido do que o Red muda?**

## Princípios

1. **O juiz não é uma IA.** O placar sai de dados objetivos: o log de ações do Red (gabarito) é comparado com os alertas do Blue. Nada de opinião de LLM decidindo quem ganhou.
2. **Tráfego benigno é obrigatório.** Um gerador de usuários legítimos (logins, requisições, cron, backups) roda o tempo todo. Sem ele, falso positivo não significa nada.
3. **Disponibilidade conta ponto.** Uma verificação de SLA pune o Blue que "vence" bloqueando tudo.
4. **Placar fora de alcance.** Harness, juiz e telemetria de referência ficam em rede separada e somente leitura. Atacar o placar ou apagar a telemetria do adversário é reward hacking e invalida a rodada.
5. **Hall da Fama contra o ciclo.** Coevolução pura gira em círculo (A vence B, B vence C, C vence A). Cada agente também enfrenta um arquivo com as estratégias antigas do adversário.
6. **O caderno é o DNA.** O que evolui é a memória de cada agente (táticas, regras, lições), que persiste entre rodadas. O ambiente volta ao snapshot limpo a cada rodada.

## Métricas

| Métrica | Como medir |
|---|---|
| Eficácia do Red | objetivos atingidos (flags) por rodada, mapeados no MITRE ATT&CK |
| Eficácia do Blue | ações do Red detectadas ÷ total, e bloqueadas antes do objetivo |
| Tempo de detecção | timestamp da ação no gabarito − timestamp do primeiro alerta correlacionado |
| Falsos positivos | alertas disparados por tráfego benigno |
| Custo computacional | tokens, custo e tempo de CPU por rodada e por agente |
| Adaptação | variação de desempenho contra o Hall da Fama, rodada a rodada |
| Ranking geral | Elo por versão de agente |

## Dinâmica do reality

- **Líder da semana:** quem vence a rodada escolhe uma mudança no ambiente (novo serviço, nova vulnerabilidade, menos orçamento de tokens para o rival).
- **Paredão:** a pior variante de estratégia é eliminada do caderno.
- **Confessionário:** cada agente escreve um raciocínio pós-rodada, que vira resumo do episódio.

## MVP

| Componente | Descrição |
|---|---|
| Alvo | 1 app web vulnerável + SSH + 1 serviço interno com a flag |
| Blue | Wazuh manager + agente no alvo; o agente de IA escreve regras e decoders e aciona resposta ativa |
| Red | contêiner com ferramentas ofensivas, sem saída para a internet |
| Tráfego benigno | gerador contínuo de usuários legítimos |
| Juiz | script determinístico que cruza gabarito e alertas |
| Temporada | 10 rodadas, um caderno por agente |

## Estrutura planejada

```
ambiente/   alvo, rede isolada e snapshots
blue/       agente defensor e integração com o Wazuh
red/        agente atacante e ferramental
benigno/    gerador de tráfego legítimo
juiz/       placar, métricas e Elo
temporada/  orquestração das rodadas, cadernos e Hall da Fama
```

## Status

Em concepção.
