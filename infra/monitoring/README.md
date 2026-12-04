# Monitoramento dos SPs de deploy (R10/R11)

Os SPs de deploy são compartilhados entre projetos (pool, C5b). Cada projeto recebe federation policies
OIDC que confiam só no seu repositório. Quem cria essas policies é a **TI**, com
`infra/scripts/publicar-credencial.sh` e uma identidade de **admin da conta isolada**. A plataforma não tem
papel na conta (as APIs de federation policy exigem account admin).

O risco **R11** é essa identidade da TI: quem a comprometer pode criar uma policy que confie no
repositório de um atacante e implantar como o SP de prod. Dois controles se complementam:

| Controle | Arquivo | O que pega | Limite |
|---|---|---|---|
| **Alerta de auditoria** | `alerta-sp-deploy.sql` (+ `alerta-sp-deploy-setup.sql`) | (A) qualquer credencial OAuth criada para SP do pool; (B) policy criada/alterada/apagada por qualquer ator que **não seja a identidade da TI**; (C) policy da TI fora do prefixo `vs-<VS_INSTALLATION_ID>-`; (D) mais de 10 policies/h pela identidade da TI | A auditoria **não registra o subject** da policy. A regra (C) é **filtro de ruído, não controle**: quem compromete a identidade da TI conhece o prefixo. Latência de horas, por isso a janela é de 24 h |
| **Reconciliador independente** | `reconciliar_federation.py` | Policies cujo subject não aponta para um repositório do owner com o topic `vibe-studio`, com issuer/audience errados ou fora do formato | Listar federation policies **também exige account admin**: rode com uma identidade de admin da conta **diferente** da que libera projetos (separação de funções), fora da plataforma |

## Alerta (Databricks SQL)

1. Rode `alerta-sp-deploy-setup.sql` uma vez (tabela `alertados`).
2. Crie uma consulta com `alerta-sp-deploy.sql`, preenchendo:
   - `:pool_sp_ids` com os ids numéricos (`terraform output pool`);
   - `:ti_release_identity` com o e-mail ou application id da identidade que roda `publicar-credencial.sh`;
   - `:policy_prefix` com `vs-<VS_INSTALLATION_ID>-`.
3. Crie um SQL Alert: condição "linhas > 0", agenda de 1 h, destino o canal da TI.
4. Agende um job que registre os eventos tratados em `alertados`
   (`INSERT INTO ... SELECT event_id, current_timestamp() FROM (<consulta>)`), para não repetir o alerta.

## Reconciliador (agendado pela TI)

```bash
export DATABRICKS_CONFIG_PROFILE=<perfil de admin da conta da TI, distinto do que libera projetos>
export GITHUB_TOKEN=<token só leitura da org>
python infra/monitoring/reconciliar_federation.py --account-id <id> \
  --pool <application ids de staging e prod, separados por vírgula> --github-owner <org>
# saída 0 = ok; 1 = divergências (JSON no stdout)
```

Sugestão: workflow agendado (`schedule: cron`) num repositório da TI, que notifica quando sai com 1.
O reconciliador só lê: não cria nem apaga policies.

Validado em 03 e 04/12/2026:
- sem o topic → divergência;
- com o topic → 0 divergências (4 policies no pool, incluindo as de `vs-fed-ca35` criadas pelo script).
