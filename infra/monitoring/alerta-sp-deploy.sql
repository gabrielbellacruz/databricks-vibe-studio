-- Alerta (R10/R11): credenciais e federation policies dos SPs de deploy do pool.
-- Desde o C5b revisado, quem cria as policies é a TI (infra/scripts/publicar-credencial.sh) com uma
-- identidade de ADMIN DA CONTA isolada; a plataforma não tem papel na conta. O risco R11 é essa identidade.
-- Use como consulta de um Databricks SQL Alert (condição: linhas > 0, a cada 1 h).
--
-- Parâmetros:
--   :pool_sp_ids     IDs NUMÉRICOS de conta dos SPs do pool, separados por vírgula (infra/terraform → output "pool")
--   :ti_release_identity  e-mail (usuário) ou application id (SP) da identidade da TI que roda o script
--   :policy_prefix   prefixo dos policy_id criados pelo script da TI: vs-<VS_INSTALLATION_ID>-
--
-- Eventos confirmados empiricamente em system.access.audit (03/12/2026; workspace_id = 0 = conta):
--   servicePrincipalCredentials.create   request_params.service_principal    = <id numérico>
--   accounts.createFederationPolicy etc. request_params.service_principal_id = <id numérico>, policy_id
-- O evento de federation policy NÃO traz subject nem description: a auditoria não valida para qual repo
-- a policy confia. O controle forte é o reconciliador independente (reconciliar_federation.py), rodado
-- com OUTRA identidade da TI.
--
-- Regras:
--   A) qualquer credencial OAuth criada para um SP do pool (os deploys usam só OIDC);
--   B) federation policy criada/alterada/apagada por qualquer ator que não seja a identidade da TI;
--   C) policy criada pela identidade da TI com policy_id fora do prefixo. É FILTRO DE RUÍDO, NÃO CONTROLE:
--      quem compromete essa identidade conhece o prefixo;
--   D) taxa: mais de 10 criações de policy por hora pela identidade da TI.
--
-- Latência: a auditoria pode chegar com horas de atraso, por isso a janela é de 24 h. A deduplicação
-- usa event_id contra a tabela de alertados (alerta-sp-deploy-setup.sql, com job de registro).
WITH base AS (
  SELECT
    event_id,
    event_time,
    service_name,
    action_name,
    user_identity.email AS quem,
    source_ip_address,
    response.status_code AS status,
    coalesce(request_params.service_principal, request_params.service_principal_id) AS sp_id,
    request_params.policy_id AS policy_id
  FROM system.access.audit
  WHERE event_date >= current_date() - 1
    AND event_time >= current_timestamp() - INTERVAL 24 HOURS
    AND (
      (service_name = 'servicePrincipalCredentials' AND action_name = 'create')
      OR (service_name = 'accounts'
          AND action_name IN ('createFederationPolicy', 'updateFederationPolicy', 'deleteFederationPolicy'))
    )
    AND array_contains(transform(split(:pool_sp_ids, ','), x -> trim(x)),
                       coalesce(request_params.service_principal, request_params.service_principal_id))
),
taxa AS (
  SELECT date_trunc('HOUR', event_time) AS hora, count(*) AS n
  FROM base
  WHERE action_name = 'createFederationPolicy' AND quem = :ti_release_identity
  GROUP BY 1
),
achados AS (
  SELECT b.*, 'A: credencial OAuth criada em SP de deploy' AS regra FROM base b
  WHERE b.service_name = 'servicePrincipalCredentials'
  UNION ALL
  SELECT b.*, 'B: federation policy alterada por quem não é a identidade da TI' FROM base b
  WHERE b.service_name = 'accounts' AND coalesce(b.quem, '') <> :ti_release_identity
  UNION ALL
  SELECT b.*, 'C: policy da TI fora do prefixo (ruído)' FROM base b
  WHERE b.service_name = 'accounts' AND b.quem = :ti_release_identity
    AND b.action_name = 'createFederationPolicy' AND NOT startswith(coalesce(b.policy_id, ''), :policy_prefix)
  UNION ALL
  SELECT b.*, concat('D: ', t.n, ' policies/h criadas pela identidade da TI') FROM base b
  JOIN taxa t ON date_trunc('HOUR', b.event_time) = t.hora
  WHERE t.n > 10 AND b.action_name = 'createFederationPolicy' AND b.quem = :ti_release_identity
)
SELECT a.*
FROM achados a
WHERE NOT EXISTS (SELECT 1 FROM vibe_studio_ops.auditoria.alertados x WHERE x.event_id = a.event_id)
ORDER BY a.event_time DESC
