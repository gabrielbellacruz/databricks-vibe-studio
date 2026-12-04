## O que muda (linguagem de negócio)

<!-- O Vibe Studio preenche este resumo ao publicar. -->

## Checklist da revisão técnica

- [ ] Consultas em `config/queries/` são somente leitura e usam apenas as tabelas aprovadas
- [ ] Nenhum segredo, token ou dado sensível no código
- [ ] Sem chamadas a serviços externos não aprovados
- [ ] Interface trata carregando / erro / vazio
- [ ] CI (`ci`) verde
- [ ] Mudanças em arquivos protegidos (`.github/`, `terraform/`, `databricks.yml`, `app.yaml`, `vibe.project.json`, `CODEOWNERS`) revisadas por um code owner
