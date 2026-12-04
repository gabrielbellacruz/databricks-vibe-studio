-- Uma vez, por um admin: tabela de eventos já alertados (deduplicação do alerta-sp-deploy.sql).
-- Ajuste o catálogo/schema ao padrão da empresa.
CREATE SCHEMA IF NOT EXISTS vibe_studio_ops.auditoria;
CREATE TABLE IF NOT EXISTS vibe_studio_ops.auditoria.alertados (
  event_id STRING NOT NULL,
  alertado_em TIMESTAMP NOT NULL
);
-- Após tratar um alerta, registre os eventos (ou agende um job com o mesmo SELECT do alerta):
-- INSERT INTO vibe_studio_ops.auditoria.alertados SELECT event_id, current_timestamp() FROM (<consulta do alerta>);
