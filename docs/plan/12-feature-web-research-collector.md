# Feature: coleta de pesquisa na internet (raspagem responsável)

- **Status**: casca feita em 2026-11-14; importação no `discovery` (D5, tela Sinais) em 2026-11-15 (serviço `collector` em [`services/collector`](../../services/collector)). Faz parte da trilha B do [Discovery](11-feature-startup-toolkit-discovery.md) (B1: coletor com arquivo de entrada).
- **Objetivo**: reunir sinais públicos (relatos, discussões, páginas de concorrentes) para alimentar hipóteses e candidatos a entrevista, **sem dar rede ao app que guarda as fichas**.

## Decisões

1. **Serviço separado em Python**: extração de texto e, depois, PLN têm o melhor ecossistema. Node fica para o gateway de IA; Java para eventos.
2. **Arquivo de entrada (`inbox.json`)**: o coletor só deposita; o mini-app importa por clique. Nenhum app combina dados sensíveis com saída de rede ([ADR-011](04-adrs/ADR-011-miniapp-network.md)).
3. **Lista de domínios obrigatória**: `COLLECTOR_ALLOWED_HOSTS` vazio nega tudo. Cada domínio é uma decisão consciente.
4. **Interação fica manual**: o coletor lê; nunca posta, convida, loga nem envia mensagem. Reddit, LinkedIn e WhatsApp têm termos próprios (ver pesquisa): usar meios oficiais ou nada.

## Regras implementadas (todas com teste)

| Regra | Como |
|---|---|
| Só `https`, porta 443, sem credenciais na URL, sem IP literal | `policy.parse_url` |
| Domínio exato ou `*.x.com` (um nível) | `policy.host_allowed` |
| Anti-SSRF: todos os IPs resolvidos precisam ser públicos (loopback, privados, metadata, CGNAT, ULA, IPv4-mapped, NAT64, 6to4, Teredo) | `policy.ip_public` + `fetch.GuardedFetcher` |
| Conexão fixada no IP validado, com SNI/certificado do nome do site (anti-rebinding) | `fetch.GuardedFetcher` |
| Redirecionamentos revalidados a cada salto (máx. 3) | `collector._get` |
| Respeita `robots.txt`; falha do servidor em `robots.txt` bloqueia | `collector._robots_ok` |
| Intervalo mínimo por domínio (1 s), requisições em série, máx. 20 URLs por chamada | `collector._pace`, `main` |
| Resposta ≤ 1 MiB, só `text/html`/`text/plain`, timeout 10 s | `fetch`, `extract` |
| `User-Agent` identificável, sem cookies, sem proxy do sistema | `fetch` |
| E-mails e telefones mascarados (LGPD); guarda URL e data, não contato | `extract.redact` |
| Conteúdo marcado `trust: "untrusted"`: é dado, nunca instrução; script/estilo descartados | `extract`, `collector` |
| Deduplicação por hash e escrita atômica; teto de 500 itens | `inbox` |

Verificado também contra um site real (TLS com IP fixado) e com URLs barradas (fora da lista, `http`, IP de metadata).

## Limites conhecidos (próximos passos)

- Sem renderização de JavaScript (páginas dinâmicas): avaliar Playwright num contêiner à parte, só se um caso real exigir.
- Fontes oficiais (feitas em 2026-11-15, `POST /v1/search`): **Hacker News** (API pública de busca, domínio `hn.algolia.com`) e **feeds RSS/Atom** (domínio do feed), com filtro por palavras. Preferíveis a raspar HTML. Feeds com DTD são recusados (`defusedxml`: sem entidades externas nem bomba de entidades); links precisam ser `https`; o `robots.txt` continua valendo (o feed do próprio HN, por exemplo, é recusado por ele). Falta: busca própria (ex.: SearXNG), Reddit só por API oficial com acordo, e mais fontes (Lobsters, Stack Exchange API).
- Sem execução periódica (`Tick`): rodar sob demanda; agendador depois do uso real.
- Sem extração por LLM nem classificação de "relato de dor": entra com o `ai-gateway` (schema fixo, revisão humana antes de virar candidato).
- Importação **por colagem** (feita, D5): o coletor exporta texto em `GET /v1/inbox/export`, e a tela **Sinais** do `discovery` importa, evita repetidos e deixa "Virar evidência" (força 1). Importar por arquivo/clique direto exige uma permissão nova do host (diálogo de arquivo para mini-app): fica para depois, se a colagem incomodar. Sinais **não** viram candidatos a entrevista sozinhos: a decisão é humana.
- Sem autenticação entre serviços; portas só em `127.0.0.1`.

## Responsabilidade

Disponibilidade técnica não é autorização. Antes de incluir um domínio na lista, leia os termos do site; respeitar `robots.txt` é o mínimo, não a garantia. Dados pessoais de pessoas identificáveis não devem ser guardados.
