# Guia da equipe de tecnologia

Para quem administra áreas, revisa versões no GitHub, libera a publicação de projetos e opera a
plataforma. Para instalar, veja [INSTALACAO.md](INSTALACAO.md).

## Pessoas e papéis da área

Na área, clique em **"Pessoas da área"** (botão visível só para quem administra a área):

1. Adicione cada pessoa pelo **e-mail** (o mesmo do login no Databricks).
2. Marque os papéis:

   | Papel na tela | Código | Faz |
   |---|---|---|
   | Cria apps | `maker` | Conversa com o assistente, escolhe os dados e envia versões para revisão |
   | Revisa (tecnologia) | `tech_reviewer` | Acompanha os detalhes técnicos. A revisão do código é feita no GitHub |
   | Aprova (negócio) | `business_approver` | Valida a versão no ambiente de teste e aprova a publicação oficial |
   | Administra | `admin` | Gerencia as pessoas e as configurações da área. Pode aprovar como exceção, com justificativa |

3. Clique em **"Salvar alterações"**. Os papéis valem na hora para todos os projetos da área.

Regras:
- A área precisa de pelo menos uma pessoa que administra.
- **Segregação de funções:** quem enviou uma versão não pode aprová-la. Garanta que cada área tenha, para
  aprovar, pelo menos uma pessoa diferente de quem cria os apps.
- Quem cria a área vira admin dela. Só os e-mails de `VS_PLATFORM_ADMINS` criam áreas.
- Os papéis da plataforma **não dão acesso a dados**. Acesso a tabelas continua no Unity Catalog.
- Quem revisa no GitHub é o **time de revisão técnica** da área (CODEOWNERS), não o papel da plataforma.
  Inclua no time do GitHub as pessoas que vão aprovar os PRs.

Pela API (automação), veja o [apêndice](#apêndice-gerenciar-pessoas-pela-api).

## Configurar e remover áreas

- **Editar:** na página da área, **"Configurações da área"** (só quem administra a área). Dá para mudar nome,
  descrição, catálogo e schema padrão, workspaces e warehouses de teste e oficial e o time de revisão
  técnica. O identificador não muda. Mudanças de host ou warehouse são aplicadas automaticamente aos
  projetos ativos da área em cerca de 30 s.
- **Remover:** na mesma tela, em **"Zona de perigo" → "Excluir área"** (só quem está em `VS_PLATFORM_ADMINS`),
  confirmando com o identificador da área. A área precisa estar sem projetos ativos: arquive-os antes.

## Liberar a publicação de um projeto novo

**Quando:** a cada projeto criado. A plataforma mostra "Aguardando a equipe de tecnologia liberar a
publicação deste projeto". **Quem:** um admin da conta Databricks, com a identidade dedicada a essa
tarefa (veja [SEGURANCA.md](SEGURANCA.md#identidade-que-libera-projetos)).

```bash
infra/scripts/publicar-credencial.sh \
  --repo <org>/<slug> \
  --account-profile <perfil-conta> \
  --installation-id <VS_INSTALLATION_ID> \
  --pool-staging "<VS_STAGING_DEPLOY_CLIENT_IDS>" \
  --pool-prod "<VS_PROD_DEPLOY_CLIENT_IDS>" \
  --allowed-owners "<org1,org2>" \
  --platform-url https://<app-da-plataforma>.databricksapps.com \
  --platform-profile <perfil> \
  --dry-run                 # confira a saída; depois rode de novo sem --dry-run
```

| Flag | Valor |
|---|---|
| `--repo` | Repositório do projeto (`owner/nome`), mostrado em "Detalhes técnicos" no projeto |
| `--account-profile` | Perfil de **admin da conta**, com `account_id` em `~/.databrickscfg` |
| `--installation-id` | O `VS_INSTALLATION_ID` da instalação |
| `--pool-staging`, `--pool-prod` | Os pools da instalação (`applicationId:idNumérico,...`) |
| `--allowed-owners` | Contas/organizações GitHub aceitas (as das áreas) |
| `--platform-url`, `--platform-profile` | URL da plataforma e perfil do workspace dela, para conferir o projeto |
| `--dry-run` | Mostra o que faria, sem criar nada |

O script **recusa** (e não cria nada) se:
- o owner não estiver em `--allowed-owners`;
- o repositório não tiver o topic `vibe-studio-<VS_INSTALLATION_ID>`;
- `repo.id`, owner ou `VS_PROJECT_ID` não baterem com o que a plataforma registrou;
- o SP do Environment não pertencer ao pool daquele ambiente;
- um mesmo SP estiver nos dois pools.

Se tudo conferir, ele cria duas federation policies (`vs-<installId>-<slug>-stg` e `-prod`) e grava
`DATABRICKS_TOKEN_AUDIENCE` e `VS_DEPLOY_CREDENTIALS=ready` nos Environments. Pode rodar de novo sem
problema: policies já existentes não são recriadas.

**Depois, nada a fazer na interface.** A plataforma percebe a liberação, tira o aviso e, se a instalação
no ambiente de teste já tinha falhado por falta de credencial, roda de novo sozinha (uma vez). O maker
também pode usar "Tentar instalar no teste de novo".

> Um job agendado que faça a liberação e a limpeza automaticamente está previsto, mas **não implementado
> na v1**. Por enquanto, a TI roda o script por projeto.

## Revisão técnica no GitHub (etapa 3)

Quando o maker clica em "Enviar para revisão", a plataforma faz um commit na branch `feature/vN` e abre
(ou atualiza) o PR **`feature/vN → release/vN`**. A descrição traz o resumo de negócio, as tabelas usadas e
um checklist de revisão.

| Check | O que verifica |
|---|---|
| `ci` | Lint, tipos, build, testes, CODEOWNERS e validação do bundle e do Terraform |
| `protected-paths` | Bloqueia mudanças em arquivos de governança (obrigatório quando a revisão exigida é 0) |

O que revisar: consultas SQL (`config/queries/*.obo.sql`), tabelas em `config/data-sources.json`, telas
em `client/src/` e se nada sensível foi exposto.

- **Pedir ajustes:** use *Request changes* no GitHub com um comentário claro. O comentário aparece para o
  maker na plataforma ("A tecnologia pediu ajustes").
- **Aprovar:** aprove e faça o merge do PR. O `deploy-staging` implanta `<slug>-stg` (alguns minutos) e o
  projeto vai para a validação do negócio.
- **Fechar sem merge:** o projeto volta para "Construir".
- **Corrigir você mesmo:** pode fazer commits em `feature/vN`. Na próxima publicação, a plataforma importa
  essas mudanças antes de aplicar as do rascunho. Se o mesmo arquivo mudou dos dois lados, o maker vê
  "A tecnologia alterou os mesmos arquivos" e precisa combinar com você.

## Promoção para produção (etapa 5)

Depois que o negócio aprova, a plataforma abre o PR **`release/vN → main`** e faz o merge sozinha. Não há
bypass: o PR precisa passar em `ci` e `promotion-source`, que só aceita `release/vN` deste repositório com
deploy de staging bem-sucedido. O `deploy-prod` implanta `<slug>` no workspace oficial e cria a tag `vN`.
A aprovação fica registrada na plataforma e num comentário no PR.

Ninguém, nem admin, faz push direto em `main` ou em `release/**`, nem implanta prod a partir de outra
branch: os Environments têm `can_admins_bypass=false`.

## Arquivos protegidos e mudanças de governança

O assistente **nunca** altera `.github/**`, `CODEOWNERS`, `terraform/**`, `databricks.yml`, `app.yaml`,
`vibe.project.json`, `config/data-sources.json`, `AGENTS.md`, `CLAUDE.md` nem `skills/**`. Para mudar
algo nesses arquivos num app:

1. Crie uma branch `feature/<descrição>` a partir de `release/vN` (ou de `main`) e abra PR para a
   `release/vN` atual. Só a plataforma cria branches `release/*`.
2. O PR passa pela revisão de code owner (o time de revisão técnica) e pelos checks como qualquer outro.

Com `VS_RELEASE_REQUIRED_REVIEWS=0` (só testes), o check `protected-paths` **bloqueia qualquer PR** que
toque esses arquivos, inclusive os da TI. Nesse modo, mudanças de governança exigem que um admin do
repositório desligue temporariamente `PROTECTED_PATHS_ENFORCE`, o que fica registrado no GitHub. É mais
um motivo para usar 1 revisão em produção.

**Não rode o `terraform/` do repositório de um app** criado pela plataforma: ele é só para apps usados sem a
plataforma e duplicaria as federation policies do pool (veja [CONFIGURACAO.md](CONFIGURACAO.md#2-repositório-template)).

Para mudar o padrão de **todos os apps novos**, altere o [repositório template](CONFIGURACAO.md#2-repositório-template).

## Atualizar as regras de proteção de projetos existentes

Quando o template muda os workflows de governança (`.github/workflows/ci.yml`, `deploy-staging.yml`,
`deploy-prod.yml`, `protected-paths.yml`, `promotion-source.yml`) ou a action `.github/actions/databricks-deploy`,
os repositórios de projeto já criados **não** são atualizados sozinhos.
Na v1, a TI atualiza cada repositório pelo fluxo normal, **nunca direto em `main`**:

1. Faça o commit dos workflows novos numa branch `feature/vN` do projeto, partindo da `release/vN` atual.
2. Abra o PR para `release/vN`. Ele passa pela revisão de code owner (time de revisão técnica) e pelos checks.
3. O merge implanta no ambiente de teste. O negócio aprova na plataforma, e a promoção para `main` e produção
   segue como qualquer versão.

Se não houver um ciclo aberto, peça ao maker para enviar uma versão para revisão (isso cria `feature/vN` e
`release/vN`) e inclua os workflows nesse PR. Com `VS_RELEASE_REQUIRED_REVIEWS=0` (só testes), o
`protected-paths` bloqueia esse PR ([arquivos protegidos](#arquivos-protegidos-e-mudanças-de-governança)).

A plataforma detecta quando algum desses arquivos do repositório difere do template e mostra no projeto o
aviso **"Regras de proteção desatualizadas — peça à TI para atualizar pelo fluxo normal"**.

## Correções automáticas em projetos existentes

Quando o modelo padrão recebe uma correção em arquivos que o assistente também pode editar (`client/src/**`,
`server/**`, `config/queries/**`), a plataforma leva essa correção aos projetos já criados. Ela **não** vai direto ao
GitHub: entra no rascunho do projeto e segue o fluxo normal (prévia → enviar para revisão → PR → revisão da TI).
Arquivos protegidos (workflows, Terraform etc.) continuam no fluxo da TI
([acima](#atualizar-as-regras-de-proteção-de-projetos-existentes)).

**Como funciona**

- A plataforma verifica cada projeto a cada 10 minutos, só quando ele está em **Construir** (ou com ajustes pedidos
  pela TI) e sem o assistente trabalhando nem publicação em andamento. Projetos em revisão ou no ar recebem a
  correção quando voltarem a construir.
- Todas as correções pendentes de um projeto entram numa **única versão** do rascunho, com uma mensagem no chat
  e o link "Versão N · ver mudanças".
- A correção só é aplicada se o arquivo ainda tiver a estrutura do modelo antigo. A cor principal do app
  (`--brand-primary`) é preservada.
- **Arquivo já correto:** nada acontece. **Arquivo personalizado de outro jeito:** a plataforma não sobrescreve. Ela
  só deixa um aviso no chat, com a frase para pedir ao assistente.
- Cada correção roda uma vez por projeto e fica na linha do tempo.

**Correções da v1**

| Correção | Arquivo | O que muda | Se o arquivo foi personalizado, o aviso pede ao assistente |
|---|---|---|---|
| `theme-chart-cat-v1` | `client/src/theme.css` | "Os gráficos passam a usar a cor principal do app, e a cor também aparece no modo escuro." Inclui a correção do modo escuro abaixo, numa versão só | "faça os gráficos usarem a cor principal" |
| `theme-dark-mode-v1` | `client/src/theme.css` | "A cor principal do app passa a aparecer também no modo escuro." Só roda sozinha em projetos que já tinham recebido parte da correção do tema | "ajuste o tema para a cor funcionar no modo escuro" |
| `format-numbers-v1` | `client/src/lib/format.ts` | "Os indicadores somam os números corretamente (antes, valores como a Receita podiam aparecer como um número gigante)." | "confira se as somas dos indicadores convertem os valores para número" |

**O que o usuário vê no chat**

- Correção aplicada: "Atualizamos o app com correções do modelo padrão:", uma linha por correção e "Veja as
  mudanças na versão e confira a prévia. Elas entram na próxima publicação, como qualquer outra."
- Arquivo personalizado: "Aviso: não atualizamos automaticamente …", com o arquivo e a frase para o assistente.
- Projetos que receberam a primeira correção de tema em versões anteriores podem mostrar a mensagem antiga
  "Atualizamos as cores do tema para funcionar no modo escuro…".

**Na revisão técnica**, a versão da correção aparece como "Vibe Studio" no histórico e o PR mostra o diff do arquivo
como qualquer outra mudança. Não há ação especial da TI.

## Dependências e Dependabot

- Os repositórios dos apps têm **alertas** do Dependabot ligados e **nenhum PR automático**: as
  atualizações de versão estão desligadas no template, e a plataforma desliga os PRs automáticos de
  segurança ao criar o repositório e ao reaplicar a proteção.
- Um PR aberto direto para `main` (pelo Dependabot ou por alguém) é **bloqueado** pelo check
  `promotion-source` e deve ser **fechado**, não mesclado.
- Para corrigir uma dependência vulnerável num app: peça ao maker para pedir ao assistente no chat, ou
  abra você um PR `feature/* → release/vN`. A correção segue o fluxo normal (revisão, teste, aprovação).
- Para atualizar a base de todos os apps novos, atualize o template.
- Defesa adicional (opcional): desligue "Dependabot security updates" como padrão para repositórios novos
  nas configurações da organização GitHub.

## Operação do dia a dia

| Tarefa | Como |
|---|---|
| Ver logs da plataforma | `databricks apps logs <VS_APP_NAME> -p <perfil>` (logs em JSON, sem tokens) |
| Saúde | `GET /api/health` (veja [INSTALACAO.md](INSTALACAO.md#10-conferir-a-instalação)) |
| Atualizar a plataforma | `make deploy PROFILE=<perfil> TARGET=prod CONFIG=scripts/instalacao.env` |
| Trocar a credencial do GitHub | `databricks secrets put-secret vibe-studio github-token -p <perfil>` e reiniciar o app |
| Mais projetos que o pool comporta | Aumente `pool_size` em `infra/terraform`, `terraform apply` e atualize os pools em `scripts/instalacao.env`; depois `make deploy` |
| Custo das prévias | As prévias `<slug>-dev` param sozinhas após `VS_PREVIEW_IDLE_HOURS` (padrão 2 h) sem uso |
| Arquivar um projeto | `DELETE /api/projects/{id}` (só admin). Para o app de prévia. **Não** apaga o repositório nem os apps de teste e oficial: remova-os à mão se quiser |
| Auditoria das credenciais de deploy | Alerta SQL e reconciliador em `infra/monitoring/` (veja o README de lá) |

Evite reimplantar a plataforma enquanto o assistente está trabalhando ou uma publicação está em
andamento: essas operações são interrompidas ("a plataforma reiniciou") e o usuário precisa repetir a ação.

## Apêndice: gerenciar pessoas pela API

Útil para automação. O `PUT` **substitui a lista inteira**: envie sempre todas as pessoas da área, senão
as que faltarem perdem o acesso.

```bash
TOKEN=$(databricks auth token -p <perfil> | jq -r .access_token)
URL=https://<app-da-plataforma>.databricksapps.com
AREA=<id-da-área>

# Lista atual
curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/areas/$AREA/members"

# Substitui a lista (precisa ter pelo menos um admin)
curl -s -X PUT -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$URL/api/areas/$AREA/members" --data '{"items": [
    {"email": "ana@empresa.com",    "roles": ["admin"]},
    {"email": "bruno@empresa.com",  "roles": ["maker"]},
    {"email": "carla@empresa.com",  "roles": ["business_approver"]},
    {"email": "diego@empresa.com",  "roles": ["tech_reviewer"]}
  ]}'
```

Quem chama precisa ser admin da área. O token identifica o usuário (o próprio Databricks Apps faz a
autenticação).

## Apêndice: editar e remover uma área pela API

Pela interface, use **"Configurações da área"** (veja [Configurar e remover áreas](#configurar-e-remover-áreas)).
Pela API, útil para automação, quem administra a área pode editá-la assim:

Envie **só os campos que vão mudar**. Os outros ficam como estão.

```bash
TOKEN=$(databricks auth token -p <perfil> | jq -r .access_token)
URL=https://<app-da-plataforma>.databricksapps.com
AREA=<id-da-área>    # aparece no endereço da área: /areas/<id>

curl -s -X PATCH -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$URL/api/areas/$AREA" --data '{
    "prodWorkspaceHost": "https://<nome>.cloud.databricks.com",
    "prodWarehouseId": "<id-do-warehouse-no-workspace-oficial>"
  }'
```

| Campo | Para quê |
|---|---|
| `name`, `description` | Identificação da área |
| `defaultCatalog`, `defaultSchema` | Ponto de partida do seletor de dados |
| `defaultWarehouseId` | Warehouse padrão da área |
| `stagingWorkspaceHost`, `stagingWarehouseId` | Workspace e warehouse do ambiente de teste (o warehouse é obrigatório se o workspace for outro) |
| `prodWorkspaceHost`, `prodWarehouseId` | Workspace e warehouse do ambiente oficial (idem) |
| `techReviewTeam` | Time de revisão técnica (`@org/time`) |

A resposta traz a área atualizada e, se houver, `warnings` (por exemplo, o aviso de endereço que não pôde
ser verificado). As validações são as mesmas da criação: formato do host, warehouse por ambiente e time
de revisão.

Mudanças de host ou warehouse também valem para os **projetos ativos** da área: a plataforma atualiza
as variáveis `DATABRICKS_HOST` e `DATABRICKS_WAREHOUSE_ID` dos GitHub Environments deles automaticamente,
em até um ciclo de sincronização (cerca de 30 s). A atualização aparece na linha do tempo de cada projeto.

### Remover uma área

Só quem está em `VS_PLATFORM_ADMINS` remove áreas, e só áreas **sem projetos ativos**: arquive os projetos
antes. Se houver algum, a API responde `409` (`area_not_empty`). A remoção é lógica: a área some da
plataforma, mas os registros continuam no banco para auditoria.

```bash
curl -s -X DELETE -H "Authorization: Bearer $TOKEN" "$URL/api/areas/$AREA"   # 204 = removida
```
