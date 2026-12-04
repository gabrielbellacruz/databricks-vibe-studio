# Imagem da plataforma para instalação fora do Databricks Apps (AWS: ECS/Fargate atrás de um ALB
# com autenticação OIDC; VS_AUTH_MODE=alb_oidc). Construa a partir da raiz do repositório:
#   scripts/build-app.sh
#   docker build -f infra/docker/Dockerfile -t vibe-studio:$(git rev-parse --short HEAD) .
# O artefato build/app é o mesmo implantado no Databricks Apps.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    VS_WEB_DIST=/app/web VS_CONTRACTS_DIR=/app/contracts DATABRICKS_APP_PORT=8000

WORKDIR /app
RUN useradd --create-home --uid 10001 vibe
COPY build/app/requirements.txt /app/requirements.txt
RUN pip install --require-hashes -r /app/requirements.txt
COPY build/app/ /app/

USER vibe
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "vibe_studio"]
