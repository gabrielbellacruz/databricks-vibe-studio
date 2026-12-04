# Segurança e governança

Resumo para quem avalia a plataforma. A especificação completa, com os controles C1 a C9, está em
[ARCHITECTURE.md §4](ARCHITECTURE.md#4-autenticação-identidade-e-permissões).

## Princípios

1. **Nenhum segredo em repositório.** A credencial do GitHub fica no secret scope do Databricks. O deploy
   dos apps usa OIDC (workload identity federation), sem segredo de longa duração.
2. **Mínimo privilégio.** O app da plataforma não tem papel na conta Databricks nem de admin de workspace,
   e não recebe grants de dados.
3. **Cada pessoa vê só os dados que já pode ver.** Plataforma e apps leem o Unity Catalog com o token do
   usuário (OBO).
4. **Nada chega à produção sem revisão técnica e aprovação do negócio**, e quem envia não aprova.
5. **Falha segura.** Se uma proteção não pode ser aplicada, a operação para em vez de seguir sem ela.

## Identidades e permissões

| Identidade | Permissões | Não tem |
|---|---|---|
| SP do app da plataforma | `CAN_QUERY` no endpoint do Claude, `CAN_USE` no warehouse, `READ` no secret do GitHub, `CAN_CONNECT_AND_CREATE` no Lakebase, `CAN_MANAGE` na pasta das prévias; nos workspaces de staging/prod, se forem outros: `USER`, `workspace_access`, `databricks_sql_access` e `CAN_MONITOR` (ou mais) nos warehouses das áreas | Papel na conta, admin de workspace, grants de UC |
| Token do usuário (OBO) | Escopos `sql` e `catalog.*:read`, com as permissões do próprio usuário | Nunca é persistido, gravado em log nem enviado ao modelo |
| SPs do pool de deploy | `USER` nos workspaces de staging/prod, `workspace_access`, `databricks_sql_access`, `CAN_USE` no warehouse | Admin, grants de UC, segredos (autenticam só por OIDC, por repositório e Environment) |
| SP de cada app gerado | `CAN_USE` no warehouse (recurso do bundle) | Grants de UC (lê com OBO) |
| GitHub App / token | Permissões de repositório listadas em [CONFIGURACAO.md](CONFIGURACAO.md#permissões-do-github-app-ou-do-pat-fine-grained) | — |
| Identidade de admin da conta da TI | Criar federation policies (script de liberação) | Fica **fora** da plataforma |

### Identidade que libera projetos

Criar federation policies exige **admin da conta**. Dar esse papel à plataforma foi rejeitado por desenho:
comprometer a plataforma seria comprometer a conta. Por isso:

- Use uma identidade de admin da conta **dedicada** para rodar `publicar-credencial.sh`, guardada pela TI.
- Configure o **alerta de auditoria** e o **reconciliador independente** de `infra/monitoring/`. Eles
  detectam credenciais ou policies criadas fora do fluxo, ou que confiam em repositórios estranhos. O
  reconciliador roda com uma identidade de admin **diferente** da que libera projetos.

## Controles nos repositórios dos apps

| Controle | Efeito |
|---|---|
| Arquivos protegidos | O assistente não grava em workflows, CODEOWNERS, Terraform, bundle, `app.yaml`, manifestos, instruções e skills do assistente. A allowlist é fixa no backend; o repositório só pode restringi-la |
| CODEOWNERS + revisão obrigatória | PR para `release/**` exige aprovação (padrão 1) e revisão de code owner da TI |
| `protected-paths` | Bloqueia mudanças em arquivos de governança quando a revisão exigida é 0 |
| `promotion-source` | `main` só aceita PR de `release/vN` do próprio repositório, com deploy de staging bem-sucedido |
| Rulesets sem bypass | Ninguém faz push direto, force-push ou exclusão em `main`/`release/**`. Só a plataforma cria `release/*` |
| Environments | `staging` só de `release/*` e `prod` só de `main`, com `can_admins_bypass=false` |
| Anti-sobrescrita | O deploy recusa se o nome do app no bundle for diferente de `VS_APP_NAME` do Environment. Os identificadores são únicos na instalação |
| Segurança do repositório | Secret scanning e push protection (quando o plano permite), alertas do Dependabot, aprovação de PRs de fork |

## Controles na plataforma

- **Segregação de funções:** quem publicou um commit da versão não pode aprová-la (`403`). A exceção é o
  admin da área, com justificativa obrigatória, registrada na linha do tempo e no PR.
- **Papéis por área**, verificados em todas as rotas. Usuários de outras áreas recebem `403`/`404`.
- **Caminhos de arquivo** normalizados. `..`, caminhos absolutos, `\` e symlinks são recusados.
- **Redação de segredos:** padrões de token (`dapi…`, `ghp_…`, `ghs_…`, chaves privadas) digitados no chat
  são mascarados antes de chegar ao modelo, ao banco e aos logs.
- **Prompt injection:** conteúdo de tabelas e comentários de PR entra no prompt como dado, nunca como
  instrução. O assistente não tem rede, shell nem acesso a segredos.
- **Modos de desenvolvimento** (`VS_AUTH_MODE=dev`, simulação) são recusados dentro do Databricks Apps.

## Riscos tratados na revisão de segurança da v1

Achados da revisão de segurança (severidade média), corrigidos e retestados no ambiente real:

| # | Risco | Correção |
|---|---|---|
| D1 | A checagem das consultas SQL do assistente reconhecia só nomes de tabela com 3 partes | **Corrigido, validado em teste e no ambiente real.** Nomes curtos, `IDENTIFIER(...)`, `read_files(...)` e funções de rede ou de IA são recusados. Só passam tabelas da escolha de dados |
| D2 | Marcar o repositório de um app como *template*, ou desligar `PROTECTED_PATHS_ENFORCE`, fazia os checks de governança serem pulados | **Corrigido e retestado.** Os checks não dependem mais disso e falham (PR bloqueado). A plataforma registra um alerta de governança na linha do tempo |
| D3 | A pasta das prévias em `/Workspace/Shared` era legível e gravável por todos | **Corrigido e retestado.** O padrão é a pasta do SP do app; o instalador recusa `/Shared` e o `/api/health` acusa pasta exposta |
| P1 | `deploy-prod` disparado à mão em `main` sem release | **Corrigido e retestado:** o deploy é pulado |

Risco que continua valendo:

| # | Risco | Mitigação |
|---|---|---|
| D4 | Em modo token (PAT), quem tem escrita no repositório de um app pode mesclar `release/vN → main` com o ambiente de teste verde sem a aprovação do negócio | **Use o GitHub App em produção** ([CONFIGURACAO.md](CONFIGURACAO.md#1-credencial-do-github)). Em modo token, a plataforma só detecta (alerta de governança) |

## Como foi testado

A v1 passou por teste ponta a ponta real (5 etapas, GitHub e Databricks) e por uma suíte automatizada de
segurança (IDOR, escalada de papel, traversal de caminhos, prompt injection, redação de tokens), além de
varredura de segredos no código e no histórico dos repositórios de teste. O CI deste repositório roda o
**gitleaks** em todo o histórico a cada push e PR, e falha se encontrar um segredo ou uma referência a
registro interno de pacotes. As lacunas de validação estão em
[Problemas conhecidos](TROUBLESHOOTING.md#problemas-conhecidos).

## Reportar uma vulnerabilidade

Veja [SECURITY.md](../SECURITY.md): use o reporte privado do GitHub (aba **Security → Report a
vulnerability**), nunca uma issue pública.
