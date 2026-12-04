"""Preview Provisioner (§7.3): materializa a versão no Workspace e implanta o app `<slug>-dev`.

- `request_preview()` cria `Deployment(env=dev, status=pending)`. Pendentes antigos do mesmo projeto são
  descartados (debounce: só a última versão). O worker é agendado depois do commit.
- Um worker por projeto: exporta os arquivos para `VS_WORKSPACE_ROOT/<area>/<projeto>/dev/src`, cria o app
  (recurso `sql-warehouse` CAN_USE e `user_api_scopes: [sql]`, contrato do template) ou o atualiza ou liga, dá
  CAN_USE aos membros da área e faz `apps deploy` (SNAPSHOT). Ao terminar, processa o próximo pendente.
- Modo simulado (`VS_SIMULATE_INTEGRATIONS`): nada externo, a prévia fica pronta numa URL local.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from vibe_studio.db import session as dbs
from vibe_studio.db.models import Area, AreaMember, DataSource, Deployment, Project
from vibe_studio.db.types import utcnow
from vibe_studio.redaction import redact_text
from vibe_studio.services.versions import load_files
from vibe_studio.settings import get_settings

log = logging.getLogger(__name__)

STATUS_LABELS = {"pending": "Na fila para atualizar a prévia", "deploying": "Preparando seu app…",
                 "ready": "Prévia pronta", "failed": "A prévia não ficou pronta", "stopped": "Desligado",
                 "not_deployed": "Ainda não publicado"}
ENV_LABELS = {"dev": "Prévia", "staging": "Ambiente de teste", "prod": "Ambiente oficial"}
ENV_STATUS_LABELS = {
    "dev": STATUS_LABELS,
    "staging": {"pending": "Aguardando instalação no ambiente de teste",
                "deploying": "Instalando no ambiente de teste…", "ready": "No ambiente de teste",
                "failed": "Falha no ambiente de teste", "stopped": "Ambiente de teste desligado",
                "not_deployed": "Ainda não publicado"},
    "prod": {"pending": "Aguardando a publicação oficial", "deploying": "Publicando no ambiente oficial…",
             "ready": "No ar", "failed": "Falha no ambiente oficial", "stopped": "Ambiente oficial desligado",
             "not_deployed": "Ainda não publicado"},
}


def status_label(env: str, status: str) -> str:
    return ENV_STATUS_LABELS.get(env, STATUS_LABELS).get(status, status)

_executor: ThreadPoolExecutor | None = None
_running: set[str] = set()
_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=max(2, get_settings().worker_threads), thread_name_prefix="vs-prev")
    return _executor


def shutdown() -> None:
    global _executor
    if _executor is not None:
        _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None


def wait_idle(timeout: float = 30) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _lock:
            if not _running:
                return
        time.sleep(0.05)


def request_preview(session: Session, project: Project, version_id: str, actor: str) -> tuple[str, str]:
    """Hook para T6/restore/data-sources: agenda a prévia da versão. Retorna (deploymentId, status)."""
    pending = session.scalars(select(Deployment).where(Deployment.project_id == project.id,
                                                       Deployment.environment == "dev",
                                                       Deployment.status == "pending")).all()
    for d in pending:
        session.delete(d)  # nunca começaram: só a última versão importa
    d = Deployment(project_id=project.id, environment="dev", version_id=version_id, status="pending",
                   app_name=project.app_name_dev, message=STATUS_LABELS["pending"])
    d.workflow_run_url = None
    session.add(d)
    session.flush()
    project_id = project.id
    event.listen(session, "after_commit", lambda _s: _schedule(project_id), once=True)
    _requested_by[project_id] = actor
    return d.id, "pending"


_requested_by: dict[str, str] = {}


def _schedule(project_id: str) -> None:
    with _lock:
        if project_id in _running:
            return  # o worker atual pega o próximo pendente ao terminar
        _running.add(project_id)
    _get_executor().submit(_worker, project_id)


def _worker(project_id: str) -> None:
    try:
        while True:
            with dbs.session_scope() as s:
                d = s.scalar(select(Deployment).where(Deployment.project_id == project_id,
                                                      Deployment.environment == "dev",
                                                      Deployment.status == "pending")
                             .order_by(Deployment.created_at.desc(), Deployment.id.desc()).limit(1))
                if d is None:
                    return
                d.status, d.started_at, d.message = "deploying", utcnow(), STATUS_LABELS["deploying"]
                dep_id = d.id
            try:
                url = _deploy(dep_id)
                _set(dep_id, status="ready", url=url, message=STATUS_LABELS["ready"], finished=True)
            except PreviewError as e:
                _set(dep_id, status="failed", message=e.message, finished=True)
            except Exception as e:
                log.exception("prévia %s falhou", dep_id)
                _set(dep_id, status="failed", finished=True,
                     message="A prévia não ficou pronta: " + redact_text(str(e))[:300])
    finally:
        with _lock:
            _running.discard(project_id)
        # corrida: um pedido pode ter chegado entre o último SELECT e o discard
        with dbs.session_scope() as s:
            again = s.scalar(select(Deployment.id).where(Deployment.project_id == project_id,
                                                        Deployment.environment == "dev",
                                                        Deployment.status == "pending").limit(1))
        if again:
            _schedule(project_id)


class PreviewError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _set(dep_id: str, *, status: str | None = None, url: str | None = None, message: str | None = None,
         finished: bool = False) -> None:
    with dbs.session_scope() as s:
        d = s.get(Deployment, dep_id)
        if d is None:
            return
        if status:
            d.status = status
        if url is not None:
            d.url = url
        if message is not None:
            d.message = message
        if finished:
            d.finished_at = utcnow()


def _context(dep_id: str) -> dict[str, Any]:
    with dbs.session_scope() as s:
        d = s.get(Deployment, dep_id)
        p = s.get(Project, d.project_id)
        area = s.get(Area, p.area_id)
        files = load_files(s, d.version_id) if d.version_id else {}
        sources = s.scalars(select(DataSource).where(DataSource.project_id == p.id)).all()
        warehouse = next((x.warehouse_id for x in sources if x.warehouse_id), None) or area.default_warehouse_id \
            or get_settings().default_warehouse_id
        members = [m.user_email for m in s.scalars(select(AreaMember).where(AreaMember.area_id == area.id))]
        return {"project_id": p.id, "slug": p.slug, "area_slug": area.slug, "app_name": p.app_name_dev,
                "name": p.name, "files": files, "warehouse_id": warehouse, "members": members,
                "tables": sorted(x.table_full_name for x in sources)}


_root_cache: dict[str, str] = {}
OPEN_GROUPS = ("users", "account users")


def workspace_root() -> str:
    """Raiz das prévias: VS_WORKSPACE_ROOT ou o home do SP da plataforma (D3; nunca /Workspace/Shared por padrão)."""
    import os

    configured = get_settings().workspace_root
    if configured:
        return configured.rstrip("/")
    owner = os.environ.get("DATABRICKS_CLIENT_ID")  # injetado pelo Databricks Apps (SP do app)
    if not owner:
        if "me" not in _root_cache:
            from vibe_studio.databricks.client import platform_client

            _root_cache["me"] = platform_client().current_user.me().user_name  # dev local: home de quem roda
        owner = _root_cache["me"]
    return f"/Workspace/Users/{owner}/vibe-studio"


def workspace_root_exposure() -> list[str]:
    """Grupos abertos (users/account users) com acesso à raiz das prévias, inclusive herdado. [] = ok.

    Levanta exceção se não der para ler (quem chama decide: health `skipped`). Raiz inexistente = [] (o upload
    cria a pasta dentro do home do SP, que não herda acesso de `users`)."""
    from databricks.sdk.errors import NotFound

    from vibe_studio.databricks.client import platform_client

    w = platform_client()
    root = workspace_root()
    try:
        oid = w.workspace.get_status(root).object_id
    except NotFound:
        return []
    acl = w.permissions.get("directories", str(oid)).access_control_list or []
    return sorted({a.group_name for a in acl if (a.group_name or "").lower() in OPEN_GROUPS})


def source_path(area_slug: str, project_slug: str) -> str:
    return f"{workspace_root()}/{area_slug}/{project_slug}/dev/src"


def _deploy(dep_id: str) -> str | None:
    ctx = _context(dep_id)
    if get_settings().simulate_integrations:
        time.sleep(0.05)
        return f"/api/_simulated-preview/{ctx['project_id']}"
    from vibe_studio.databricks.client import platform_client
    from vibe_studio.databricks.uc import pick_warehouse

    w = platform_client()
    files = dict(ctx["files"])
    if not files:
        raise PreviewError("Ainda não há uma versão do app para mostrar.")
    warehouse = ctx["warehouse_id"] or pick_warehouse(w)
    _apply_manifest(files, ctx, warehouse)
    files = runtime_files(files)
    path = source_path(ctx["area_slug"], ctx["slug"])
    _set(dep_id, message="Enviando os arquivos do app…")
    upload_tree(w, path, files)
    _set(dep_id, message="Ligando o ambiente de prévia…")
    app = ensure_app(w, ctx["app_name"], f"Prévia do projeto {ctx['name']} (Vibe Studio)", warehouse)
    grant_users(w, ctx["app_name"], ctx["members"] + [_requested_by.get(ctx["project_id"], "")])
    _set(dep_id, message="Instalando e iniciando o app (leva alguns minutos)…")
    deploy_source(w, ctx["app_name"], path, on_retry=lambda n: _set(
        dep_id, message=f"Instalando e iniciando o app (tentativa {n})…"))
    app = w.apps.get(name=ctx["app_name"])
    state = getattr(getattr(app.app_status, "state", None), "value", None)
    if state not in ("RUNNING", None):
        raise PreviewError(f"O app foi implantado mas não está rodando ({state}). Veja os detalhes técnicos.")
    return app.url


def _apply_manifest(files: dict[str, bytes], ctx: dict[str, Any], warehouse: str) -> None:
    """config/data-sources.json reflete os dados escolhidos (gerido pela plataforma, §9)."""
    from vibe_studio.services.data_sources import DATA_FILE, data_file_content

    files[DATA_FILE] = data_file_content(ctx["tables"], warehouse)


_NOT_RUNTIME = (".github/", "terraform/", "skills/")
_NOT_RUNTIME_FILES = {"AGENTS.md", "CLAUDE.md", "CODEOWNERS"}


def runtime_files(files: dict[str, bytes]) -> dict[str, bytes]:
    """Só o que o app precisa para instalar/rodar (CI, Terraform e instruções do agente ficam de fora)."""
    return {p: b for p, b in files.items() if not p.startswith(_NOT_RUNTIME) and p not in _NOT_RUNTIME_FILES}


def upload_tree(w: Any, root: str, files: dict[str, bytes]) -> None:
    """Recria `root` no Workspace com os arquivos da versão (upload em paralelo)."""
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.workspace import ImportFormat

    try:
        _retry_429(lambda: w.workspace.delete(root, recursive=True))
    except NotFound:
        pass
    dirs = sorted({root} | {f"{root}/{p.rsplit('/', 1)[0]}" for p in files if "/" in p}, key=len)
    for d in dirs:
        _retry_429(lambda d=d: w.workspace.mkdirs(d))

    def up(item: tuple[str, bytes]) -> None:
        p, content = item
        _retry_429(lambda: w.workspace.upload(f"{root}/{p}", content, format=ImportFormat.AUTO, overwrite=True))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(up, files.items()))


def _retry_429(fn, attempts: int = 8):
    """A API do Workspace limita requisições por segundo: repete 429 com espera exponencial."""
    import random

    from databricks.sdk.errors import TooManyRequests

    for i in range(attempts):
        try:
            return fn()
        except TooManyRequests:
            if i == attempts - 1:
                raise
            time.sleep(min(8.0, 0.5 * 2 ** i) + random.random() * 0.3)
    return None


def ensure_app(w: Any, name: str, description: str, warehouse_id: str) -> Any:
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.apps import (
        App,
        AppResource,
        AppResourceSqlWarehouse,
        AppResourceSqlWarehouseSqlWarehousePermission,
        ComputeState,
    )

    resources = [AppResource(name="sql-warehouse", sql_warehouse=AppResourceSqlWarehouse(
        id=warehouse_id, permission=AppResourceSqlWarehouseSqlWarehousePermission.CAN_USE))]
    try:
        app = w.apps.get(name=name)
    except NotFound:
        try:
            return w.apps.create_and_wait(App(name=name, description=description, resources=resources,
                                              user_api_scopes=["sql"]), timeout=timedelta(minutes=20))
        except Exception as e:
            if "token passthrough" in str(e).lower():
                from vibe_studio.databricks.preflight import OBO_DISABLED

                raise PreviewError(OBO_DISABLED) from e
            raise
    current = {(r.name, getattr(r.sql_warehouse, "id", None)) for r in (app.resources or [])}
    scopes = set(app.user_api_scopes or [])
    if ("sql-warehouse", warehouse_id) not in current or "sql" not in scopes:
        others = [r for r in (app.resources or []) if r.name != "sql-warehouse"]
        w.apps.create_update(name, "resources,user_api_scopes",
                             app=App(name=name, resources=others + resources,
                                     user_api_scopes=sorted(scopes | {"sql"}))).result(timeout=timedelta(minutes=10))
    state = getattr(app.compute_status, "state", None)
    if state in (ComputeState.STOPPED, ComputeState.ERROR):
        app = w.apps.start(name=name).result(timeout=timedelta(minutes=20))
    elif state in (ComputeState.STARTING, ComputeState.UPDATING):
        app = w.apps.wait_get_app_active(name=name, timeout=timedelta(minutes=20))
    return app


def grant_users(w: Any, app_name: str, emails: list[str]) -> None:
    from databricks.sdk.service.apps import AppAccessControlRequest, AppPermissionLevel

    acl = [AppAccessControlRequest(user_name=e, permission_level=AppPermissionLevel.CAN_USE)
           for e in sorted({e for e in emails if e and "@" in e})]
    if not acl:
        return
    try:
        w.apps.update_permissions(app_name, access_control_list=acl)
    except Exception:  # noqa: BLE001 - usuário pode não existir no workspace; não bloqueia a prévia
        log.warning("não foi possível dar acesso à prévia %s para %d usuário(s)", app_name, len(acl))


def deploy_source(w: Any, app_name: str, path: str, attempts: int = 3, on_retry=None) -> None:
    """`apps deploy` (SNAPSHOT). Repete falhas de instalação de pacotes: o proxy npm do Databricks preenche o
    cache sob demanda e às vezes responde 404 na primeira busca de um pacote."""
    from databricks.sdk.service.apps import AppDeployment, AppDeploymentMode, AppDeploymentState

    for i in range(attempts):
        try:
            dep = w.apps.deploy_and_wait(app_name, AppDeployment(source_code_path=path,
                                                                 mode=AppDeploymentMode.SNAPSHOT),
                                         timeout=timedelta(minutes=20))
            state, msg = getattr(dep.status, "state", None), getattr(dep.status, "message", "") or ""
        except Exception as e:  # noqa: BLE001 - o waiter lança em FAILED
            state, msg = AppDeploymentState.FAILED, str(e)
        if state == AppDeploymentState.SUCCEEDED:
            return
        transient = "installing packages" in msg.lower()
        if not transient or i == attempts - 1:
            raise PreviewError("A instalação do app falhou: " + redact_text(msg)[:400])
        log.warning("deploy de %s falhou ao instalar pacotes; tentando de novo (%d/%d)", app_name, i + 2, attempts)
        if on_retry:
            on_retry(i + 2)
        time.sleep(10)


def stop_preview(session: Session, project: Project) -> None:
    """Hook de arquivamento: desliga o app dev (não apaga)."""
    if get_settings().simulate_integrations:
        return
    from vibe_studio.databricks.client import platform_client

    try:
        platform_client().apps.stop(name=project.app_name_dev)
    except Exception:  # noqa: BLE001
        log.warning("não foi possível desligar a prévia %s", project.app_name_dev)
    for d in session.scalars(select(Deployment).where(Deployment.project_id == project.id,
                                                      Deployment.environment == "dev",
                                                      Deployment.status == "ready")):
        d.status, d.message = "stopped", STATUS_LABELS["stopped"]


def stop_idle(max_idle: timedelta = timedelta(hours=2)) -> int:
    """Desliga prévias sem uso há mais de `max_idle` (custos, §12). Retorna quantas desligou."""
    cutoff = utcnow() - max_idle
    n = 0
    with dbs.session_scope() as s:
        rows = s.scalars(select(Deployment).where(Deployment.environment == "dev", Deployment.status == "ready")).all()
        latest: dict[str, Deployment] = {}
        for d in rows:
            if d.project_id not in latest or (d.created_at, d.id) > (latest[d.project_id].created_at, latest[d.project_id].id):
                latest[d.project_id] = d
        for d in latest.values():
            seen = d.last_viewed_at or d.finished_at or d.created_at
            if seen < cutoff:
                p = s.get(Project, d.project_id)
                if p is not None:
                    stop_preview(s, p)
                    n += 1
    return n


def recover() -> None:
    """No startup: deployments dev `deploying` órfãos voltam para a fila (o deploy é idempotente)."""
    with dbs.session_scope() as s:
        rows = s.scalars(select(Deployment).where(Deployment.environment == "dev",
                                                  Deployment.status == "deploying")).all()
        projects = set()
        for d in rows:
            d.status, d.message = "pending", STATUS_LABELS["pending"]
            projects.add(d.project_id)
    for pid in projects:
        _schedule(pid)
