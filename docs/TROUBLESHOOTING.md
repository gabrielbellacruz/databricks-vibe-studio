# Troubleshooting e problemas conhecidos

Procure pela mensagem que aparece na tela ou no terminal. Cada linha traz a causa provável e o que fazer.

- [Instalação](#instalação)
- [Criação de área e de projeto](#criação-de-área-e-de-projeto)
- [Assistente, prévia e dados](#assistente-prévia-e-dados)
- [Revisão, teste e produção](#revisão-teste-e-produção)
- [Para quem usa a plataforma](#para-quem-usa-a-plataforma)
- [Problemas conhecidos](#problemas-conhecidos)

Para investigar qualquer caso, comece pelos logs: `databricks apps logs <VS_APP_NAME> -p <perfil>`. No
projeto, "Detalhes técnicos" traz o repositório, os PRs e os links das execuções do GitHub Actions.

## Instalação

| Mensagem | Causa | O que fazer |
|---|---|---|
| `Pré-requisito ausente: <bin>` | Falta `databricks`, `jq`, `uv` ou `npm` | Instale ([PRE-REQUISITOS.md](PRE-REQUISITOS.md#4-máquina-de-quem-instala)) |
| `Não autenticado no perfil <p>` | Perfil do CLI sem login ou expirado | `databricks auth login --profile <p>` |
| `Workspace sem metastore do Unity Catalog` | Workspace não atribuído a um metastore | Atribua no console da conta (Catalog → Metastores) |
| `enable_obo_user_apps desligado` | Autorização do usuário em apps desabilitada | Habilite ([PRE-REQUISITOS.md](PRE-REQUISITOS.md#2-databricks)) e aguarde cerca de 5 min |
| `API de Databricks Apps indisponível` | Apps não habilitado no workspace (região ou plano) | Habilite o Databricks Apps ou use outro workspace |
| `Endpoint ... não encontrado ou não READY` | Nome do endpoint do Claude diferente no seu workspace | `databricks serving-endpoints list -p <p> \| grep -i claude` e ajuste `VS_LLM_ENDPOINT` |
| `SQL Warehouse não encontrado` | `VS_WAREHOUSE_ID` vazio e nenhum serverless, ou ID errado | Defina `VS_WAREHOUSE_ID` |
| `VS_..._DEPLOY_CLIENT_IDS não definido` | Pool de deploy ainda não criado | Normal na 1ª rodada do preflight. Siga o [passo 7](INSTALACAO.md#7-criar-o-pool-de-service-principals-de-deploy-admin-da-conta) |
| `fora do formato applicationId:idNumérico` | Pool sem o ID numérico | Use `terraform output -raw VS_STAGING_DEPLOY_CLIENT_IDS` |
| `VS_INSTALLATION_ID inválido` | Valor fora de `[a-z0-9]{4,12}` | Corrija ou deixe vazio para gerar |
| `Grave a credencial do GitHub ...` (para na etapa 2) | Secret ainda não gravado | `databricks secrets put-secret vibe-studio github-token -p <p>` e rode de novo |
| `Não consegui resolver branch/database do Lakebase` | Projeto Lakebase incompleto ou sem permissão | Confira o projeto (`databricks postgres get-project projects/<nome> -p <p>`) ou use outro `VS_LAKEBASE_PROJECT` |
| `App em estado ...` / `/api/health não respondeu` | App não subiu | `databricks apps logs <VS_APP_NAME> -p <p>`. Causa comum: credencial do GitHub inválida ou variável obrigatória faltando |
| App não sobe; o log mostra falha ao baixar pacotes (`pip`/`npm`, timeout, 403 ou versão não encontrada) | O runtime do Databricks Apps não alcança PyPI/npm, ou o mirror da empresa ainda não tem a versão fixada | Libere o acesso, ou configure o mirror e libere as versões dos lockfiles ([pré-requisitos](PRE-REQUISITOS.md#2-databricks)) |
| `VS_WORKSPACE_ROOT em /Workspace/Shared herda users:CAN_MANAGE` (preflight) | Pasta das prévias em `/Shared` | Deixe `VS_WORKSPACE_ROOT` vazio (pasta do SP do app) ou use uma pasta com ACL restrita |
| `/api/health` com `"workspaceRoot":"error"` | A pasta das prévias dá acesso a outros usuários ou grupos (ver o log do app) | Mova `VS_WORKSPACE_ROOT` para uma pasta privada (padrão: vazio) e reinstale |
| `/api/health` com `"database"` diferente de `ok` | Lakebase parado ou sem acesso | Confira o recurso `postgres` do app e reimplante (`make deploy`) |
| `/api/config` com `llmAvailable=false` | Endpoint do Claude indisponível ou sem `CAN_QUERY` | Confira o endpoint e reimplante |
| `/api/config` com `githubConfigured=false` | Credencial do GitHub ausente ou errada | Grave de novo no secret scope e reinicie o app |

## Criação de área e de projeto

| Mensagem | Causa | O que fazer |
|---|---|---|
| Botão "Nova área" não aparece | Usuário fora de `VS_PLATFORM_ADMINS` | Inclua o e-mail e reimplante |
| Erro no campo "Time de revisão técnica" ao criar a área | Dono GitHub é organização e não há time na área nem `VS_TECH_REVIEW_TEAM` | Informe o time (`@org/time`) |
| Erro no campo "Workspace de teste"/"Workspace oficial" | Endereço fora do formato `https://<nome>.cloud.databricks.com` (ou `.us`), ou workspace que não respondeu à checagem (até 20 s) | Corrija o endereço. Copie da barra do navegador do workspace, sem caminho |
| Erro no campo do workspace ao salvar a área | Endereço **mal formado** (fora de `https://<nome>.cloud.databricks.com` ou `.us`) ou workspace **inexistente**: recusado na hora | Corrija o endereço com a TI |
| Aviso amarelo "Não conseguimos verificar esse endereço a partir da plataforma" na tela da área | A plataforma não conseguiu alcançar o workspace (timeout ou conexão recusada, por exemplo por restrição de rede). O endereço foi aceito sem conferência | **Confira o endereço com a TI antes de criar projetos nessa área.** Se estiver errado, o primeiro deploy daquele ambiente falha |
| Erro no campo da área sobre warehouse ("Peça ao administrador da área…") | Nenhum warehouse definido ou acessível para a área | O admin configura os warehouses da área ou `VS_DEFAULT_WAREHOUSE_ID` |
| "Sua conta GitHub não permite proteger repositórios privados…" (no campo Visibilidade) | Plano GitHub Free com repositório privado. Nenhum repositório foi criado | Use um plano Team/Pro/Enterprise ou visibilidade pública ([aviso](PRE-REQUISITOS.md#3-github)) |
| **"Não conseguimos preparar o projeto"** (`setup_failed`) | O GitHub recusou alguma proteção (rulesets, environments, event policy). Se o plano não pôde ser lido antes, o repositório **fica criado, mas não é usado**: a plataforma nunca usa um repositório sem proteção | Veja o motivo no painel. Corrija (plano, visibilidade, permissões do App) e clique em **"Tentar novamente"**, que reaproveita o mesmo repositório |
| "Sem capacidade para publicar novos apps" (`deploy_capacity`) | Todos os SPs do pool daquele ambiente já atendem `VS_DEPLOY_PROJECTS_PER_SP` projetos, ou há policies órfãs porque `VS_INSTALLATION_ID` mudou | Aumente `pool_size` no Terraform e atualize o pool. Se o ID mudou, volte ao valor original |
| "Nome já em uso" / "Já existe um repositório com esse nome" (`slug_taken`) | Identificador já usado na instalação ou na organização GitHub | Escolha outro identificador em "Opções avançadas" |
| "Integração com o GitHub não configurada" | Credencial do GitHub ausente | Veja [CONFIGURACAO.md](CONFIGURACAO.md#1-credencial-do-github) |
| "Modelo de app não configurado" | `VS_TEMPLATE_REPO` vazio | Preencha e reimplante |
| "CODEOWNERS sem dono de revisão" / "CODEOWNERS com erro" | Time de revisão inexistente ou sem acesso ao repositório | Confira o time no GitHub e o campo da área |
| "Não foi possível liberar a verificação de arquivos protegidos" | O GitHub não aceitou a event policy do Actions (repositório público) | Confira a permissão `Administration: write` da credencial |
| "O GitHub demorou para preparar o repositório" | Lentidão do GitHub | "Tentar novamente" |

## Assistente, prévia e dados

| Mensagem | Causa | O que fazer |
|---|---|---|
| "Assistente indisponível" (`llm_unavailable`) | Endpoint do Claude indisponível ou não configurado | Confira `VS_LLM_ENDPOINT` e o estado do endpoint |
| "O assistente ainda está trabalhando" | Já há uma resposta em andamento (1 por projeto) | Aguarde ou clique em **Parar** |
| "A operação foi interrompida (a plataforma reiniciou)" | O app da plataforma reiniciou (reimplantação ou falha) | Repita a ação. Evite reimplantar durante o uso |
| A prévia não aparece na página | O navegador bloqueia apps dentro de outra página (cookies de terceiros) | **"Abrir em nova aba"** |
| "A prévia foi pausada por falta de uso" | Prévia parada após `VS_PREVIEW_IDLE_HOURS` | **"Atualizar prévia"** |
| Prévia demora | Cada implantação leva de 1 a 3 minutos | Normal. A versão anterior continua visível |
| "Sem acesso a estes dados" (`forbidden_data`) | O usuário não tem `SELECT` na tabela | Peça acesso no Unity Catalog |
| O assistente não "enxerga" as colunas de uma tabela escolhida | A escolha de dados não foi salva, ou a tabela mudou depois de escolhida | Na aba Dados, abra a tabela, confira as colunas e clique em "Salvar dados do app" de novo |
| "Não foi possível ler a amostra" | Warehouse parado ou sem permissão | Confira o warehouse da área. O assistente segue só com o schema |

## Revisão, teste e produção

| Mensagem | Causa | O que fazer |
|---|---|---|
| "Há mudanças em arquivos protegidos" (`protected_path_changed`) | O rascunho alterou arquivos de governança (ex.: restauração de versão antiga) | A TI faz a mudança por PR. Veja [GUIA-DA-TI.md](GUIA-DA-TI.md#arquivos-protegidos-e-mudanças-de-governança) |
| "A tecnologia alterou os mesmos arquivos" (`git_conflict`) | Mesmo arquivo mudou no GitHub e no rascunho | Combine com a TI qual versão fica |
| "Aguardando a equipe de tecnologia liberar a publicação deste projeto" | Federation policies do projeto ainda não criadas | A TI roda `publicar-credencial.sh` ([GUIA-DA-TI.md](GUIA-DA-TI.md#liberar-a-publicação-de-um-projeto-novo)) |
| "Falha ao instalar no ambiente de teste" + "A TI ainda não liberou a credencial de publicação deste app" | O `deploy-staging` falhou sem credencial (`VS_ERR_DEPLOY_CREDENTIAL`) | A TI roda o script. A plataforma tenta de novo sozinha, ou use **"Tentar instalar no teste de novo"** |
| `403 ... user token passthrough feature is not enabled` (log do Actions) | `enable_obo_user_apps` desligado no workspace de staging ou prod | Habilite, aguarde cerca de **5 minutos** e use "Tentar instalar no teste de novo" (ou "Tentar publicar de novo") |
| `This API is disabled for users without ... entitlements` (log do Actions) | SP do pool sem `workspace_access`/`databricks_sql_access` no workspace | Aplique o `infra/terraform` ou conceda os entitlements |
| Deploy de teste ou oficial falha com warehouse não encontrado | ID de warehouse da área inexistente ou de outro workspace | Corrija o warehouse da área. A plataforma reaplica nos projetos ativos em cerca de 30 s. Depois use "Tentar instalar no teste de novo" ou "Tentar publicar de novo" |
| Aviso amarelo sobre o warehouse da área ("não existe ou a plataforma não tem permissão para vê-lo") | A API da Databricks não distingue warehouse inexistente de warehouse sem permissão de leitura para o SP da plataforma | Confira o ID com a TI (`databricks warehouses get <id> -p <perfil-do-ambiente>`) e dê `CAN_MONITOR` (ou mais) ao SP do app da plataforma ([passo 9](INSTALACAO.md#9-instalar)). Um ID errado só falha no deploy daquele ambiente |
| Erro de permissão no warehouse durante o deploy | SP do pool sem `CAN_USE` no warehouse do ambiente | Conceda `CAN_USE` ([passo 7](INSTALACAO.md#7-criar-o-pool-de-service-principals-de-deploy-admin-da-conta)) |
| Alerta "O repositório foi marcado como modelo no GitHub e as verificações obrigatórias deixam de rodar" | Alguém marcou o repositório do app como template | Desmarque em Settings → *Template repository*. Aparece "Verificação obrigatória restabelecida no GitHub". Apure quem fez a mudança |
| Alerta "A verificação de arquivos protegidos foi desligada no GitHub" | A variável `PROTECTED_PATHS_ENFORCE` do repositório deixou de ser `true` | Volte para `true` em Settings → Secrets and variables → Actions e apure quem mudou |
| Aviso "Regras de proteção desatualizadas — peça à TI para atualizar pelo fluxo normal" | Workflows de governança do repositório diferentes dos do template | A TI atualiza por PR ([GUIA-DA-TI.md](GUIA-DA-TI.md#atualizar-as-regras-de-proteção-de-projetos-existentes)) |
| Deploy recusa: nome do app diferente de `VS_APP_NAME` | Bundle alterado para outro nome de app (proteção anti-sobrescrita) | Reverta `databricks.yml`. O nome do app é fixo por projeto |
| "Quem enviou esta versão não pode aprová-la" (`segregation_of_duties`) | Segregação de funções | Outra pessoa com "Aprova (negócio)" aprova. Exceção: admin da área, com justificativa |
| PR do Dependabot ou de outra branch para `main` bloqueado (`promotion-source` vermelho) | Só `release/vN` chega a `main` | Feche o PR. Corrija pelo fluxo normal ([GUIA-DA-TI.md](GUIA-DA-TI.md#dependências-e-dependabot)) |
| `promotion-source` vermelho no PR `feature/vN → release/vN` | O check também roda no mesmo commit quando existe PR para `main` (UX-1) | Ignore nesse PR. Não é obrigatório em `release/**` |
| Checks `protected-paths`/`promotion-source` não rodam (`startup_failure`) | Repositório público sem event policy para `pull_request_target` | A plataforma aplica a policy na criação. Em repositórios antigos, reaplique pelo "Tentar novamente"/sync ou crie a policy à mão |
| "Falha na publicação oficial" | `deploy-prod` falhou. A versão anterior continua no ar | Veja o log do Actions em "Detalhes técnicos" e use **"Tentar publicar de novo"** |
| App oficial no ar, mas sem link em "Onde ver o app" | Status ainda não sincronizado | Clique em "Atualizar status". Se persistir, abra pelo workspace oficial (Compute → Apps → `<slug>`) e avise a TI |

## Para quem usa a plataforma

| Situação | O que fazer |
|---|---|
| Não vejo a área ou o projeto | Peça ao admin da área para incluir você em "Pessoas da área" |
| Botão desabilitado | Passe o mouse ou leia o texto abaixo do botão: ele explica o motivo (ex.: "Aguarde…", papel necessário) |
| "Sua sessão expirou" | Recarregue a página |
| "Essa ação não pode ser feita agora" | O projeto mudou de etapa. Clique em **"Atualizar status"** |
| "Tivemos um problema do nosso lado" | Tente de novo em instantes. Se persistir, avise a tecnologia |

## Problemas conhecidos

Situação na versão 1.0 (dezembro de 2026).

### Bugs e residuais conhecidos

| # | Problema | Contorno |
|---|---|---|
| Modo token (PAT) | A aprovação do negócio é só detectiva: quem tem escrita no repo pode mesclar `release/vN → main` sem ela | Use o GitHub App em produção, instalado numa organização |
| `terraform/` do template | Diverge do pool de SPs da plataforma (cria um SP por repositório) | Não o aplique em repositórios criados pela plataforma |
| Repositórios antigos | Projetos criados antes da atualização de governança do template mantêm os workflows antigos | Detectado e alertado pela plataforma ("Regras de proteção desatualizadas"). A atualização é feita pelo fluxo normal de release ([GUIA-DA-TI.md](GUIA-DA-TI.md#atualizar-as-regras-de-proteção-de-projetos-existentes)) |
| UX-1 | `promotion-source` aparece vermelho no PR `feature → release` em alguns casos | Ignore: não bloqueia esse PR |
| Residual (baixo) | Warehouse de staging/prod que a plataforma não consegue ver é aceito com aviso amarelo; se o ID estiver errado, o erro só aparece no deploy daquele ambiente | Confira o ID com a TI ao ver o aviso |

### Limitações e itens não validados na v1

| Item | Situação |
|---|---|
| GitHub App e PAT fine-grained | Suportados, mas o teste ponta a ponta usou token com escopos `repo` e `workflow`. Valide as permissões na sua organização |
| Criação de `release/*` restrita à plataforma | Com token de usuário, o bypass do ruleset de criação é do papel admin do repositório. Só com GitHub App fica restrito à plataforma |
| Revisão de code owner com duas contas distintas | Validada só com uma conta. A segregação na plataforma foi validada |
| Liberação e limpeza automáticas de credenciais (job agendado) | Não implementadas. A TI roda `publicar-credencial.sh` por projeto |
| Reconciliador de federation policies | Validado em casos básicos. Cenários de outra instalação ou banco indisponível não foram testados em ambiente real |
| Instalação em contêiner (AWS) | Dockerfile e documentação existem, mas a imagem **não foi construída nem testada** ([INSTALACAO-AWS.md](INSTALACAO-AWS.md)) |
| Prévia dentro da página | Pode ser bloqueada pelo navegador. Sempre há "Abrir em nova aba" |
| Tempo de publicação | Do envio para revisão até o ar: cerca de 20 minutos de automação (staging ~6 min, prod ~7 min), sem contar o tempo das pessoas |
| Atualizar a governança de projetos existentes | A plataforma detecta e avisa, mas a atualização é manual na v1: a TI leva os workflows novos a cada repositório por PR ([GUIA-DA-TI.md](GUIA-DA-TI.md#atualizar-as-regras-de-proteção-de-projetos-existentes)) |
| Webhooks do GitHub | Não usados. A plataforma consulta o GitHub a cada `VS_SYNC_INTERVAL_SECONDS` |
| Provedores e nuvens | Só GitHub e Databricks na AWS |
