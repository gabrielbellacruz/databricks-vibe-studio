// API simulada em memória (VITE_API_MOCK=1) que segue contracts/openapi.yaml.
// Serve para desenvolver e demonstrar a UI sem backend. Estado persistido em sessionStorage.
import type {
  Activity,
  Area,
  AreaCreate,
  Journey,
  Me,
  Operation,
  Project,
  ProjectCreate,
  ProjectState,
  Role,
  Template,
} from "@/api/types";
import { computeJourney, nextState, stageOf } from "./journey";
import { registerBuildRoutes, type BuildState } from "./build";

const ME_EMAIL = "carla.mendes@empresa.com";
const OTHER = "ana.souza@empresa.com";
const STORAGE_KEY = "vibe-studio-mock-v1";

interface MockProject extends Project {
  publishedBy?: string | null;
  lastError?: Journey["lastError"];
  completedAt: Partial<Record<number, string>>;
}

interface MockRelease { id: string; number: number; featureBranch: string; releaseBranch: string; state: "open" | "in_staging" | "approved" | "live" | "abandoned"; versionId: string | null; createdAt: string; liveAt: string | null }
interface MockPr {
  id: string; releaseNumber: number; kind: "feature_to_release" | "release_to_main"; number: number; url: string; title: string; head: string; base: string;
  state: "open" | "merged" | "closed"; reviewState: "pending" | "approved" | "changes_requested"; checksState: "pending" | "success" | "failure" | "none";
  reviewers: string[]; lastReviewComment: string | null; updatedAt: string;
}
interface MockApproval { id: string; releaseNumber: number; decision: "approved" | "rejected"; comment: string | null; approverEmail: string; adminOverride: boolean; at: string }
interface PubState { releases: MockRelease[]; prs: MockPr[]; approvals: MockApproval[] }

interface Db {
  seq: number;
  areas: (Area & { roles: Role[] })[];
  projects: MockProject[];
  activity: Record<string, Activity[]>;
  operations: Record<string, Operation & { plan: { at: number; progress: number; step: string }[]; startedMs: number; totalMs: number; onDone?: string }>;
  /** Estado do espaço de construção por projeto (src/mocks/build.ts). */
  build?: Record<string, BuildState>;
  /** Pessoas e papéis por área. */
  members?: Record<string, { email: string; displayName?: string; roles: Role[] }[]>;
  /** Releases, PRs e aprovações por projeto (T10). */
  pub?: Record<string, PubState>;
}

const iso = (msAgo = 0) => new Date(Date.now() - msAgo).toISOString();
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

const templates: Template[] = [
  {
    id: "appkit-default",
    name: "App de dados padrão",
    description: "Modelo da empresa: telas em React, consultas ao Unity Catalog, testes, publicação automática e governança.",
    repo: "vibe-studio/vibe-studio-app-template",
    options: [
      {
        key: "style.theme",
        label: "Visual",
        type: "select",
        choices: [
          { value: "databricks", label: "Padrão Databricks" },
          { value: "light", label: "Claro e minimalista" },
          { value: "dark", label: "Escuro" },
        ],
        default: "databricks",
      },
      {
        key: "database",
        label: "Guardar informações digitadas no app",
        type: "select",
        choices: [
          { value: "none", label: "Não, o app só mostra dados" },
          { value: "lakebase", label: "Sim, usar banco Lakebase" },
        ],
        default: "none",
      },
    ],
  },
];

function seed(): Db {
  const areas: Db["areas"] = [
    {
      id: "area-comercial",
      name: "Comercial",
      slug: "comercial",
      description: "Vendas, metas e relacionamento com clientes.",
      githubOwner: "empresa-comercial",
      defaultCatalog: "main",
      defaultSchema: "vendas",
      defaultWarehouseId: "wh-001",
      createdBy: ME_EMAIL,
      createdAt: iso(30 * DAY),
      roles: ["maker", "admin"],
    },
    {
      id: "area-financeiro",
      name: "Financeiro",
      slug: "financeiro",
      description: "Despesas, fluxo de caixa e orçamento.",
      githubOwner: "empresa-financeiro",
      defaultCatalog: "main",
      defaultSchema: "financas",
      defaultWarehouseId: "wh-001",
      createdBy: OTHER,
      createdAt: iso(20 * DAY),
      roles: ["maker", "business_approver"],
    },
  ];
  const mk = (
    id: string,
    areaId: string,
    name: string,
    slug: string,
    description: string,
    state: ProjectState,
    extra: Partial<MockProject> = {},
  ): MockProject => ({
    id,
    areaId,
    name,
    slug,
    description,
    templateId: "appkit-default",
    options: { "style.theme": "databricks", database: "none" },
    state,
    stage: stageOf(state),
    allowedActions: [],
    repo: {
      owner: areas.find((a) => a.id === areaId)!.githubOwner,
      name: slug,
      url: `https://github.com/${areas.find((a) => a.id === areaId)!.githubOwner}/${slug}`,
      defaultBranch: "main",
    },
    appNames: { dev: `${slug}-dev`, staging: `${slug}-stg`, prod: slug },
    currentReleaseNumber: 1,
    draftVersionId: `ver-${id}-1`,
    liveVersionNumber: null,
    activeTurnId: null,
    activeOperationId: null,
    createdBy: ME_EMAIL,
    createdAt: iso(5 * DAY),
    updatedAt: iso(2 * HOUR),
    completedAt: {},
    ...extra,
  });
  const projects: MockProject[] = [
    mk("prj-vendas", "area-comercial", "Painel de Vendas", "painel-vendas", "Acompanhar vendas por região e produto, com metas do mês.", "building", {
      completedAt: { 1: iso(3 * DAY) },
      updatedAt: iso(20 * MIN),
    }),
    mk("prj-metas", "area-comercial", "Metas Regionais", "metas-regionais", "Comparar o realizado com a meta de cada região.", "in_tech_review", {
      publishedBy: ME_EMAIL,
      completedAt: { 1: iso(6 * DAY), 2: iso(5 * HOUR) },
      updatedAt: iso(5 * HOUR),
    }),
    mk("prj-despesas", "area-financeiro", "Controle de Despesas", "controle-despesas", "Ver as despesas por centro de custo e aprovar reembolsos.", "in_business_review", {
      createdBy: OTHER,
      publishedBy: OTHER,
      completedAt: { 1: iso(9 * DAY), 2: iso(2 * DAY), 3: iso(1 * DAY) },
      updatedAt: iso(3 * HOUR),
    }),
    mk("prj-caixa", "area-financeiro", "Previsão de Caixa", "previsao-caixa", "Projeção de entradas e saídas dos próximos 90 dias.", "live", {
      createdBy: OTHER,
      publishedBy: OTHER,
      currentReleaseNumber: 3,
      liveVersionNumber: 2,
      completedAt: { 1: iso(40 * DAY), 2: iso(12 * DAY), 3: iso(10 * DAY), 4: iso(9 * DAY), 5: iso(8 * DAY) },
      updatedAt: iso(8 * DAY),
    }),
    mk("prj-fornecedores", "area-financeiro", "Cadastro de Fornecedores", "fornecedores", "Consultar e atualizar dados de fornecedores.", "setup_failed", {
      lastError: {
        title: "Não conseguimos criar o repositório",
        detail: "O GitHub recusou a criação porque já existe um repositório com o nome 'fornecedores' na organização.",
        at: iso(30 * MIN),
      },
      updatedAt: iso(30 * MIN),
    }),
  ];
  const activity: Db["activity"] = {
    "prj-vendas": [
      act("project_created", "Projeto criado a partir do modelo padrão", ME_EMAIL, 3 * DAY + 5 * MIN),
      act("version_created", "Versão 1 pronta: app inicial do modelo", "system", 3 * DAY),
      act("version_created", "Versão 2: gráfico de vendas por região", "system", 20 * MIN),
    ],
    "prj-metas": [
      act("project_created", "Projeto criado a partir do modelo padrão", ME_EMAIL, 6 * DAY),
      act("published", "Versão 1 enviada para revisão técnica", ME_EMAIL, 5 * HOUR),
    ],
    "prj-despesas": [
      act("project_created", "Projeto criado a partir do modelo padrão", OTHER, 9 * DAY),
      act("published", "Versão 1 enviada para revisão técnica", OTHER, 2 * DAY),
      act("review_approved", "A tecnologia aprovou a versão 1", "github", 1 * DAY + 2 * HOUR),
      act("staging_deployed", "Versão 1 no ambiente de teste", "github", 1 * DAY),
    ],
    "prj-caixa": [
      act("prod_deployed", "Versão 2 publicada no ambiente oficial", "github", 8 * DAY),
      act("approved", "Negócio aprovou a versão 2", ME_EMAIL, 8 * DAY + HOUR),
    ],
    "prj-fornecedores": [act("setup_failed", "Falha ao criar o repositório", "system", 30 * MIN)],
  };
  return { seq: 100, areas, projects, activity, operations: {} };
}

function act(kind: string, title: string, actor: string, msAgo: number): Activity {
  return { id: `act-${kind}-${msAgo}`, at: iso(msAgo), actor, kind, title };
}

let db: Db = load();

function load(): Db {
  try {
    const raw = typeof sessionStorage !== "undefined" ? sessionStorage.getItem(STORAGE_KEY) : null;
    if (raw) return JSON.parse(raw) as Db;
  } catch {
    /* ignora */
  }
  return seed();
}

function save() {
  try {
    sessionStorage?.setItem(STORAGE_KEY, JSON.stringify(db));
  } catch {
    /* ignora */
  }
}

/** Reinicia o mock (usado em testes e no botão "Recomeçar demonstração"). */
export function resetMock() {
  db = seed();
  save();
}

const id = (p: string) => `${p}-${++db.seq}`;

function rolesFor(areaId: string): Role[] {
  return db.areas.find((a) => a.id === areaId)?.roles ?? [];
}

function journeyOf(p: MockProject): Journey {
  const links: Journey["links"] = {
    repoUrl: p.repo?.url ?? null,
    previewUrl: stageOf(p.state) >= 2 ? `https://${p.slug}-dev-1234.aws.databricksapps.com` : null,
    stagingUrl: stageOf(p.state) >= 4 && p.state !== "deploying_staging" ? `https://${p.slug}-stg-1234.aws.databricksapps.com` : null,
    prodUrl: p.liveVersionNumber || p.state === "live" ? `https://${p.slug}-1234.aws.databricksapps.com` : null,
    pullRequestUrl: ["in_tech_review", "changes_requested"].includes(p.state) && p.repo ? `${p.repo.url}/pull/${p.currentReleaseNumber}` : null,
  };
  return computeJourney({
    projectId: p.id,
    state: p.state,
    roles: rolesFor(p.areaId),
    releaseNumber: p.currentReleaseNumber,
    liveVersionNumber: p.liveVersionNumber ?? null,
    publishedByMe: p.publishedBy === ME_EMAIL,
    links,
    lastError: p.lastError ?? null,
    completedAt: p.completedAt,
    // Aviso não bloqueante de exemplo (contrato: Journey.notices).
    notices:
      p.id === "prj-metas" && stageOf(p.state) >= 3
        ? [{ kind: "deploy_credentials_pending", title: "Aguardando a equipe de tecnologia liberar a publicação deste projeto", detail: "Você pode continuar: a revisão técnica segue normalmente." }]
        : [],
  });
}

function view(p: MockProject): Project {
  const { publishedBy: _a, lastError: _b, completedAt: _c, ...rest } = p;
  const j = journeyOf(p);
  return { ...rest, stage: stageOf(p.state), allowedActions: j.actions.filter((a) => a.enabled).map((a) => a.id) };
}

function log(projectId: string, kind: string, title: string, actor = ME_EMAIL) {
  (db.activity[projectId] ??= []).push({ id: id("act"), at: iso(), actor, kind, title });
}

function setState(p: MockProject, to: ProjectState) {
  const prevStage = stageOf(p.state);
  p.state = to;
  p.stage = stageOf(to);
  p.updatedAt = iso();
  if (p.stage > prevStage) for (let s = prevStage; s < p.stage; s++) p.completedAt[s] ??= iso();
  if (to === "live") p.completedAt[5] = iso();
  if (to !== "setup_failed" && to !== "staging_failed" && to !== "prod_failed") p.lastError = null;
}

// --- Publicação (releases, PRs, aprovações) -------------------------------------------------------

const REVIEWER = "time-ti@empresa.com";

function pubOf(p: MockProject): PubState {
  const all = (db.pub ??= {});
  if (all[p.id]) return all[p.id];
  const st: PubState = { releases: [], prs: [], approvals: [] };
  const stage = stageOf(p.state);
  const publishedCycles = p.liveVersionNumber ? p.liveVersionNumber : 0;
  // Versões que já foram ao ar.
  for (let n = 1; n <= publishedCycles; n++) {
    st.releases.push(mkRelease(p, n, "live", iso(8 * DAY)));
    st.prs.push(mkPr(p, n, "feature_to_release", { state: "merged", reviewState: "approved", checksState: "success" }));
    st.prs.push(mkPr(p, n, "release_to_main", { state: "merged", reviewState: "approved", checksState: "success" }));
    st.approvals.push({ id: `apr-${p.id}-${n}`, releaseNumber: n, decision: "approved", comment: "Validado com a equipe financeira.", approverEmail: n === publishedCycles ? ME_EMAIL : OTHER, adminOverride: false, at: iso(8 * DAY + HOUR) });
  }
  // Ciclo atual, se já foi publicado.
  const n = p.currentReleaseNumber;
  if (stage >= 3 && p.state !== "live") {
    const merged = stage >= 4;
    st.releases.push(mkRelease(p, n, merged ? (p.state === "promoting" || stage === 5 ? "approved" : "in_staging") : "open"));
    st.prs.push(
      mkPr(p, n, "feature_to_release", {
        state: merged ? "merged" : "open",
        reviewState: merged ? "approved" : "pending",
        checksState: merged ? "success" : "pending",
      }),
    );
  } else if (p.state === "changes_requested") {
    st.releases.push(mkRelease(p, n, "open"));
    st.prs.push(mkPr(p, n, "feature_to_release", { reviewState: "changes_requested", checksState: "success", lastReviewComment: "Ajuste o título da página e use o filtro de mês." }));
  }
  all[p.id] = st;
  return st;
}

function mkRelease(p: MockProject, n: number, state: MockRelease["state"], liveAt: string | null = null): MockRelease {
  return { id: `rel-${p.id}-${n}`, number: n, featureBranch: `feature/v${n}`, releaseBranch: `release/v${n}`, state, versionId: p.draftVersionId ?? null, createdAt: iso(), liveAt };
}

function mkPr(p: MockProject, n: number, kind: MockPr["kind"], extra: Partial<MockPr> = {}): MockPr {
  const st = (db.pub ??= {})[p.id];
  const number = (st?.prs.length ?? 0) + (kind === "release_to_main" ? 100 : 1) + n;
  return {
    id: `pr-${p.id}-${kind}-${n}`,
    releaseNumber: n,
    kind,
    number,
    url: `${p.repo?.url ?? "https://github.com/empresa/app"}/pull/${number}`,
    title: kind === "feature_to_release" ? `v${n}: ${p.name}` : `Release v${n}`,
    head: kind === "feature_to_release" ? `feature/v${n}` : `release/v${n}`,
    base: kind === "feature_to_release" ? `release/v${n}` : "main",
    state: "open",
    reviewState: "pending",
    checksState: "pending",
    reviewers: kind === "feature_to_release" ? [REVIEWER] : [],
    lastReviewComment: null,
    updatedAt: iso(),
    ...extra,
  };
}

function onPublishingEvent(p: MockProject, event: string, N: number) {
  const st = pubOf(p);
  const rel = st.releases.find((r) => r.number === N);
  const fpr = [...st.prs].reverse().find((x) => x.kind === "feature_to_release" && x.releaseNumber === N);
  const touch = (x?: MockPr) => x && (x.updatedAt = iso());
  switch (event) {
    case "publish_succeeded":
      if (!rel) st.releases.push(mkRelease(p, N, "open"));
      if (!fpr || fpr.state !== "open") st.prs.push(mkPr(p, N, "feature_to_release", { checksState: "success" }));
      else Object.assign(fpr, { reviewState: "pending", checksState: "success", lastReviewComment: null }), touch(fpr);
      break;
    case "review_changes_requested":
      if (fpr) Object.assign(fpr, { reviewState: "changes_requested", lastReviewComment: "Ajuste o título da página e use o filtro de mês." }), touch(fpr);
      break;
    case "feature_pr_merged":
      if (fpr) Object.assign(fpr, { state: "merged", reviewState: "approved", checksState: "success" }), touch(fpr);
      if (rel) rel.state = "in_staging";
      break;
    case "feature_pr_closed":
      if (fpr) Object.assign(fpr, { state: "closed" }), touch(fpr);
      break;
    case "business_approved":
      if (rel) rel.state = "approved";
      st.prs.push(mkPr(p, N, "release_to_main", { checksState: "success", reviewState: "approved" }));
      break;
    case "business_rejected":
      if (rel) rel.state = "abandoned";
      break;
    case "release_pr_merged": {
      const promo = [...st.prs].reverse().find((x) => x.kind === "release_to_main" && x.releaseNumber === N);
      if (promo) Object.assign(promo, { state: "merged" }), touch(promo);
      break;
    }
    case "prod_deployed":
      if (rel) Object.assign(rel, { state: "live", liveAt: iso() });
      break;
  }
}

/** Aplica um evento da máquina de estados (mesma regra do backend). Retorna false se não for aceito. */
export function applyEvent(projectId: string, event: string): boolean {
  const p = db.projects.find((x) => x.id === projectId);
  if (!p) return false;
  const to = nextState(p.state, event);
  if (!to) return false;
  const N = p.currentReleaseNumber;
  pubOf(p); // garante o estado de publicação a partir do estado anterior
  setState(p, to);
  onPublishingEvent(p, event, N);
  switch (event) {
    case "repo_ready":
      log(p.id, "version_created", "Versão 1 pronta: app inicial do modelo", "system");
      break;
    case "repo_failed":
      p.lastError = { title: "Não conseguimos criar o repositório", detail: "O GitHub não respondeu a tempo.", at: iso() };
      log(p.id, "setup_failed", "Falha ao criar o repositório", "system");
      break;
    case "publish_succeeded":
      p.publishedBy = ME_EMAIL;
      log(p.id, "published", `Versão ${N} enviada para revisão técnica`);
      break;
    case "review_changes_requested":
      log(p.id, "review_changes_requested", "A tecnologia pediu ajustes", "github");
      break;
    case "feature_pr_merged":
      log(p.id, "review_approved", `A tecnologia aprovou a versão ${N}`, "github");
      break;
    case "feature_pr_closed":
      log(p.id, "review_closed", "O pedido de revisão foi fechado sem aprovação", "github");
      break;
    case "staging_deployed":
      log(p.id, "staging_deployed", `Versão ${N} no ambiente de teste`, "github");
      break;
    case "staging_deploy_failed":
      p.lastError = { title: "A instalação no ambiente de teste falhou", detail: "A verificação automática encontrou um erro na consulta 'vendas_por_regiao'.", at: iso() };
      log(p.id, "staging_failed", "Falha no ambiente de teste", "github");
      break;
    case "business_approved":
      log(p.id, "approved", `Negócio aprovou a versão ${N}`);
      break;
    case "business_rejected":
      p.currentReleaseNumber = N + 1;
      p.publishedBy = null;
      log(p.id, "rejected", `Negócio pediu ajustes na versão ${N}`);
      break;
    case "release_pr_merged":
      log(p.id, "promoting", `Versão ${N} a caminho do ambiente oficial`, "system");
      break;
    case "prod_deployed":
      p.liveVersionNumber = N;
      p.currentReleaseNumber = N + 1;
      p.publishedBy = null;
      log(p.id, "prod_deployed", `Versão ${N} publicada no ambiente oficial`, "github");
      break;
    case "prod_deploy_failed":
      p.lastError = { title: "A publicação oficial falhou", detail: "O ambiente oficial não respondeu durante a instalação.", at: iso() };
      log(p.id, "prod_failed", "Falha na publicação oficial", "github");
      break;
    case "change_started":
      log(p.id, "change_started", "Nova melhoria iniciada");
      break;
  }
  save();
  return true;
}

// --- Operações simuladas (progresso no tempo) ---------------------------------------------

function startOperation(
  projectId: string,
  kind: Operation["kind"],
  steps: string[],
  totalMs: number,
  onDone: string,
): Operation {
  const opId = id("op");
  const plan = steps.map((step, i) => ({ at: (totalMs / steps.length) * i, progress: Math.round((100 / steps.length) * i), step }));
  const op = { id: opId, projectId, kind, status: "running" as const, progress: 0, step: steps[0], createdAt: iso(), finishedAt: null, result: null, error: null, plan, startedMs: Date.now(), totalMs, onDone };
  db.operations[opId] = op;
  const p = db.projects.find((x) => x.id === projectId);
  if (p) p.activeOperationId = opId;
  save();
  return publicOp(op);
}

function tickOperations() {
  for (const op of Object.values(db.operations)) {
    if (op.status !== "running") continue;
    const elapsed = Date.now() - op.startedMs;
    const total = op.totalMs;
    const cur = [...op.plan].reverse().find((s) => elapsed >= s.at) ?? op.plan[0];
    op.progress = cur.progress;
    op.step = cur.step;
    if (elapsed >= total) {
      op.status = "succeeded";
      op.progress = 100;
      op.finishedAt = iso();
      const p = db.projects.find((x) => x.id === op.projectId);
      if (p) p.activeOperationId = null;
      if (op.onDone && op.projectId) {
        for (const ev of op.onDone.split(",")) applyEvent(op.projectId, ev);
      }
    }
  }
  save();
}

function publicOp(op: Db["operations"][string]): Operation {
  const { plan: _p, startedMs: _s, totalMs: _t, onDone: _o, ...rest } = op;
  return rest;
}

// --- Roteador HTTP --------------------------------------------------------------------------

type Handler = (ctx: { params: Record<string, string>; query: URLSearchParams; body: unknown }) => Response | Promise<Response>;

const json = (status: number, data: unknown, headers: Record<string, string> = {}) =>
  new Response(status === 204 ? null : JSON.stringify(data), {
    status,
    headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json", ...headers },
  });

const problem = (status: number, code: string, title: string, detail?: string) => json(status, { type: "about:blank", status, code, title, detail });

const routes: [string, RegExp, Handler][] = [];
function route(method: string, pattern: string, handler: Handler) {
  const re = new RegExp("^" + pattern.replace(/\{(\w+)\}/g, "(?<$1>[^/]+)") + "$");
  routes.push([method, re, handler]);
}

function getProject(pid: string) {
  return db.projects.find((p) => p.id === pid);
}

route("GET", "/health", () => json(200, { status: "ok", version: "mock" }));
route("GET", "/me", () => {
  const me: Me = {
    email: ME_EMAIL,
    displayName: "Carla Mendes",
    isPlatformAdmin: true,
    areas: db.areas.map((a) => ({ areaId: a.id, roles: a.roles })),
  };
  return json(200, me);
});
route("GET", "/config", () =>
  json(200, { authMode: "dev", llmAvailable: true, githubConfigured: true, workspaceHost: "https://demo.cloud.databricks.com", limits: { maxMessageChars: 4000, turnPollIntervalMs: import.meta.env.MODE === "test" ? 100 : 1000, operationPollIntervalMs: 2000 } }),
);
route("GET", "/areas", () =>
  json(200, {
    items: db.areas.map(({ roles, ...a }) => ({ ...a, myRoles: roles, projectCount: db.projects.filter((p) => p.areaId === a.id).length })),
  }),
);
route("POST", "/areas", ({ body }) => {
  const b = body as AreaCreate;
  if (!b?.name || !b?.slug || !b?.githubOwner) return problem(422, "validation_error", "Preencha nome, identificador e organização do GitHub.");
  if (db.areas.some((a) => a.slug === b.slug)) return problem(409, "slug_taken", "Identificador já em uso", `Já existe uma área "${b.slug}".`);
  // Warehouse obrigatório quando o workspace do ambiente é diferente do da plataforma (contrato: 422 com field).
  const PLATFORM_HOST = "https://demo.cloud.databricks.com";
  const missingWh = (
    [
      ["stagingWorkspaceHost", "stagingWarehouseId", "teste"],
      ["prodWorkspaceHost", "prodWarehouseId", "oficial"],
    ] as const
  ).find(([h, w]) => b[h] && b[h] !== PLATFORM_HOST && !b[w]);
  if (missingWh)
    return json(422, {
      type: "about:blank",
      status: 422,
      code: "validation_error",
      title: "Informe o warehouse do outro workspace.",
      errors: [{ field: missingWh[1], message: `Informe o SQL Warehouse do workspace do ambiente ${missingWh[2]}.` }],
    });
  // Simulação: donos "org-*" são organizações sem time padrão → time de revisão obrigatório (contrato: 422).
  if (b.githubOwner.startsWith("org-") && !b.techReviewTeam)
    return json(422, {
      type: "about:blank",
      status: 422,
      code: "validation_error",
      title: "Informe quem faz a revisão técnica.",
      errors: [{ field: "techReviewTeam", message: "Informe o time de revisão técnica da organização (ex.: @org/time-ti)." }],
    });
  const area = { ...b, id: id("area"), createdBy: ME_EMAIL, createdAt: iso(), roles: ["maker", "admin"] as Role[] };
  db.areas.push(area);
  save();
  const { roles, ...a } = area;
  // Avisos não bloqueantes (Area.warnings, só na resposta): host que a plataforma não consegue verificar.
  const warnings = (["stagingWorkspaceHost", "prodWorkspaceHost"] as const)
    .filter((f) => typeof b[f] === "string" && b[f]!.includes("nao-verificado"))
    .map((field) => ({ code: "host_unverified", field, message: "Não conseguimos verificar esse endereço a partir da plataforma." }));
  return json(201, { ...a, myRoles: roles, projectCount: 0, ...(warnings.length ? { warnings } : {}) });
});
route("DELETE", "/areas/{areaId}", ({ params }) => {
  const idx = db.areas.findIndex((a) => a.id === params.areaId);
  if (idx < 0) return problem(404, "not_found", "Área não encontrada.");
  if (db.projects.some((p) => p.areaId === params.areaId))
    return problem(409, "area_not_empty", "A área ainda tem projetos", "Arquive os projetos da área antes de excluí-la.");
  db.areas.splice(idx, 1);
  save();
  return json(204, null);
});
route("PATCH", "/areas/{areaId}", ({ params, body }) => {
  const area = db.areas.find((a) => a.id === params.areaId);
  if (!area) return problem(404, "not_found", "Área não encontrada.");
  if (!area.roles.includes("admin")) return problem(403, "forbidden_role", "Só administradores da área podem alterá-la.");
  const b = (body ?? {}) as Record<string, string | null>;
  const next = { ...area, ...b } as typeof area & Record<string, string | null | undefined>;
  const PLATFORM_HOST = "https://demo.cloud.databricks.com";
  for (const [h, w, label] of [
    ["stagingWorkspaceHost", "stagingWarehouseId", "teste"],
    ["prodWorkspaceHost", "prodWarehouseId", "oficial"],
  ] as const) {
    if (next[h] && next[h] !== PLATFORM_HOST && !next[w])
      return json(422, { type: "about:blank", status: 422, code: "validation_error", title: "Dados inválidos", errors: [{ field: w, message: `Informe o SQL Warehouse do workspace do ambiente ${label}.` }] });
  }
  Object.assign(area, b);
  save();
  const warnings = (["stagingWorkspaceHost", "prodWorkspaceHost"] as const)
    .filter((f) => typeof b[f] === "string" && b[f]!.includes("nao-verificado"))
    .map((field) => ({ code: "host_unverified", field, message: "Não conseguimos verificar esse endereço a partir da plataforma." }));
  const { roles, ...a } = area;
  return json(200, { ...a, myRoles: roles, projectCount: db.projects.filter((p) => p.areaId === a.id).length, ...(warnings.length ? { warnings } : {}) });
});
route("GET", "/areas/{areaId}", ({ params }) => {
  const area = db.areas.find((a) => a.id === params.areaId);
  if (!area) return problem(404, "not_found", "Área não encontrada.");
  const { roles, ...a } = area;
  return json(200, { ...a, myRoles: roles, projectCount: db.projects.filter((p) => p.areaId === a.id).length });
});
function membersOf(areaId: string) {
  const all = (db.members ??= {});
  if (!all[areaId]) {
    const area = db.areas.find((a) => a.id === areaId);
    const seedMembers: { email: string; displayName?: string; roles: Role[] }[] = [
      { email: ME_EMAIL, displayName: "Carla Mendes", roles: area?.roles ?? ["maker"] },
    ];
    if (areaId === "area-comercial") seedMembers.push({ email: "time-ti@empresa.com", displayName: "Time de TI", roles: ["tech_reviewer"] });
    if (areaId === "area-financeiro") seedMembers.push({ email: OTHER, displayName: "Ana Souza", roles: ["maker", "admin"] });
    all[areaId] = seedMembers;
  }
  return all[areaId];
}

route("GET", "/areas/{areaId}/members", ({ params }) => {
  if (!db.areas.some((a) => a.id === params.areaId)) return problem(404, "not_found", "Área não encontrada.");
  return json(200, { items: membersOf(params.areaId) });
});
route("PUT", "/areas/{areaId}/members", ({ params, body }) => {
  const area = db.areas.find((a) => a.id === params.areaId);
  if (!area) return problem(404, "not_found", "Área não encontrada.");
  if (!area.roles.includes("admin")) return problem(403, "forbidden_role", "Só administradores da área podem gerenciar membros.");
  const items = ((body as { items?: { email: string; displayName?: string; roles: Role[] }[] })?.items ?? []).map((m) => ({
    ...m,
    email: m.email.trim().toLowerCase(),
  }));
  const bad = items.findIndex((m) => !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(m.email));
  if (bad >= 0)
    return json(422, { type: "about:blank", status: 422, code: "validation_error", title: "Dados inválidos", errors: [{ field: `body.items.${bad}.email`, message: "E-mail inválido." }] });
  const seen = new Set<string>();
  for (const m of items) {
    if (seen.has(m.email)) return json(422, { type: "about:blank", status: 422, code: "validation_error", title: "Dados inválidos", errors: [{ field: "items", message: `E-mail repetido: ${m.email}` }] });
    seen.add(m.email);
  }
  if (!items.some((m) => m.roles.includes("admin")))
    return json(422, { type: "about:blank", status: 422, code: "validation_error", title: "Dados inválidos", errors: [{ field: "items", message: "A área precisa de pelo menos um administrador." }] });
  (db.members ??= {})[area.id] = items;
  // Seus papéis na área passam a valer imediatamente (journey/allowedActions).
  area.roles = items.find((m) => m.email === ME_EMAIL)?.roles ?? [];
  save();
  return json(200, { items });
});

route("GET", "/templates", () => json(200, { items: templates }));
route("GET", "/projects", ({ query }) => {
  const areaId = query.get("areaId");
  const items = db.projects
    .filter((p) => !areaId || p.areaId === areaId)
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
    .map(view);
  return json(200, { items, nextCursor: null });
});
route("POST", "/projects", ({ body }) => {
  const b = body as ProjectCreate;
  const area = db.areas.find((a) => a.id === b?.areaId);
  if (!area) return problem(422, "validation_error", "Escolha uma área válida.");
  if (!area.roles.includes("maker") && !area.roles.includes("admin")) return problem(403, "forbidden_role", "Você não pode criar projetos nesta área.");
  const slug = b.slug || b.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 20);
  if (!/^[a-z][a-z0-9-]{1,19}$/.test(slug))
    return problem(422, "validation_error", "O identificador do projeto é inválido.", "Use de 2 a 20 letras minúsculas, números ou hífen, começando com letra.");
  // Como o backend: identificador único no workspace inteiro (nomes de app são globais) → 409 slug_taken, sem field.
  if (db.projects.some((p) => p.slug === slug))
    return problem(409, "slug_taken", "Nome já em uso", `Já existe um projeto com o identificador "${slug}". Escolha outro.`);
  // Simulação do plano Free (R9): na área Financeiro, repositório privado explícito é recusado.
  if (area.id === "area-financeiro" && b.repoVisibility === "private")
    return json(422, {
      type: "about:blank",
      status: 422,
      code: "validation_error",
      title: "Sua conta GitHub não permite proteger repositórios privados.",
      errors: [{ field: "repoVisibility", message: "Plano Free: escolha Público ou peça à tecnologia um plano Team/Enterprise." }],
    });
  const pid = id("prj");
  const p: MockProject = {
    id: pid,
    areaId: area.id,
    name: b.name,
    slug,
    description: b.description,
    templateId: b.templateId ?? "appkit-default",
    options: b.options ?? {},
    state: "creating_repo",
    stage: 1,
    allowedActions: [],
    repo: { owner: area.githubOwner, name: slug, url: `https://github.com/${area.githubOwner}/${slug}`, defaultBranch: "main" },
    appNames: { dev: `${slug}-dev`, staging: `${slug}-stg`, prod: slug },
    currentReleaseNumber: 1,
    draftVersionId: null,
    liveVersionNumber: null,
    activeTurnId: null,
    activeOperationId: null,
    createdBy: ME_EMAIL,
    createdAt: iso(),
    updatedAt: iso(),
    completedAt: {},
  };
  db.projects.push(p);
  log(pid, "project_created", "Projeto criado a partir do modelo padrão");
  const op = startOperation(
    pid,
    "create_project",
    ["Criando o repositório a partir do modelo padrão", "Configurando as regras de revisão e os ambientes", "Personalizando o app com o nome do projeto", "Preparando a primeira versão"],
    8_000,
    "repo_ready",
  );
  p.draftVersionId = `ver-${pid}-1`;
  save();
  return json(202, { project: view(p), operation: op }, { Location: `/api/operations/${op.id}` });
});
route("GET", "/projects/{projectId}", ({ params }) => {
  const p = getProject(params.projectId);
  syncBuild(p);
  return p ? json(200, view(p)) : problem(404, "not_found", "Projeto não encontrado.");
});
route("GET", "/projects/{projectId}/journey", ({ params }) => {
  const p = getProject(params.projectId);
  syncBuild(p);
  return p ? json(200, journeyOf(p)) : problem(404, "not_found", "Projeto não encontrado.");
});
route("GET", "/projects/{projectId}/activity", ({ params }) => {
  const items = [...(db.activity[params.projectId] ?? [])].sort((a, b) => b.at.localeCompare(a.at));
  return json(200, { items, nextCursor: null });
});
route("GET", "/operations/{operationId}", ({ params }) => {
  const op = db.operations[params.operationId];
  return op ? json(200, publicOp(op)) : problem(404, "not_found", "Operação não encontrada.");
});

function guard(p: MockProject | undefined, action: string): Response | null {
  if (!p) return problem(404, "not_found", "Projeto não encontrado.");
  const j = journeyOf(p);
  const a = j.actions.find((x) => x.id === action);
  if (!a) return problem(409, "invalid_transition", "Essa ação não está disponível neste momento do projeto.");
  if (!a.enabled) {
    const code = action === "approve" && p.publishedBy === ME_EMAIL ? "segregation_of_duties" : "forbidden_role";
    return problem(403, code, a.disabledReason ?? "Você não tem permissão para esta ação.");
  }
  return null;
}

route("POST", "/projects/{projectId}/retry-setup", ({ params }) => {
  const p = getProject(params.projectId);
  const err = guard(p, "retry_setup");
  if (err) return err;
  applyEvent(p!.id, "retry_setup");
  const op = startOperation(p!.id, "retry_setup", ["Tentando criar o repositório de novo", "Configurando as regras de revisão", "Preparando a primeira versão"], 6_000, "repo_ready");
  return json(202, op);
});
route("POST", "/projects/{projectId}/sync", ({ params }) => {
  const p = getProject(params.projectId);
  return p ? json(200, view(p)) : problem(404, "not_found", "Projeto não encontrado.");
});
route("POST", "/projects/{projectId}/publish", ({ params }) => {
  const p = getProject(params.projectId);
  const err = guard(p, "publish");
  if (err) return err;
  applyEvent(p!.id, "publish_requested");
  const op = startOperation(
    p!.id,
    "publish",
    ["Salvando sua versão no repositório", "Registrando as mudanças", "Abrindo o pedido de revisão para a tecnologia"],
    5_000,
    "publish_succeeded",
  );
  return json(202, op);
});
route("GET", "/projects/{projectId}/releases", ({ params }) => {
  const p = getProject(params.projectId);
  return p ? json(200, { items: pubOf(p).releases }) : problem(404, "not_found", "Projeto não encontrado.");
});
route("GET", "/projects/{projectId}/pull-requests", ({ params }) => {
  const p = getProject(params.projectId);
  return p ? json(200, { items: pubOf(p).prs }) : problem(404, "not_found", "Projeto não encontrado.");
});
route("GET", "/projects/{projectId}/approvals", ({ params }) => {
  const p = getProject(params.projectId);
  return p ? json(200, { items: pubOf(p).approvals }) : problem(404, "not_found", "Projeto não encontrado.");
});
route("POST", "/projects/{projectId}/approvals", ({ params, body }) => {
  const p = getProject(params.projectId);
  const b = body as { decision: "approved" | "rejected"; comment?: string; adminOverride?: boolean };
  const override = b?.decision === "approved" && !!b.adminOverride;
  if (override) {
    // Exceção de admin (C4): só admin da área, com justificativa; registrada para auditoria.
    if (!p) return problem(404, "not_found", "Projeto não encontrado.");
    if (!journeyOf(p).actions.some((a) => a.id === "approve")) return problem(409, "invalid_transition", "Essa ação não está disponível neste momento do projeto.");
    if (!rolesFor(p.areaId).includes("admin")) return problem(403, "forbidden_role", "Só quem administra a área pode fazer uma aprovação excepcional.");
    if (!b.comment?.trim()) return problem(422, "validation_error", "Explique por que a aprovação é uma exceção.");
  } else {
    const err = guard(p, b?.decision === "rejected" ? "reject" : "approve");
    if (err) return err;
  }
  if (b.decision === "rejected" && !b.comment?.trim()) return problem(422, "validation_error", "Conte o que precisa ser ajustado.");
  const approval: MockApproval = {
    id: id("apr"),
    releaseNumber: p!.currentReleaseNumber,
    decision: b.decision,
    comment: b.comment ?? null,
    approverEmail: ME_EMAIL,
    adminOverride: override,
    at: iso(),
  };
  pubOf(p!).approvals.push(approval);
  if (b.decision === "rejected") {
    applyEvent(p!.id, "business_rejected");
    return json(202, { approval });
  }
  if (override) log(p!.id, "approved", `Aprovação excepcional (admin) da versão ${approval.releaseNumber}: ${approval.comment}`);
  applyEvent(p!.id, "business_approved");
  const op = startOperation(p!.id, "promote", ["Registrando a aprovação", "Levando a versão para o ambiente oficial", "Instalando no ambiente oficial"], 8_000, "release_pr_merged,prod_deployed");
  return json(202, { approval, operation: op });
});
route("POST", "/projects/{projectId}/staging/retry", ({ params }) => {
  const p = getProject(params.projectId);
  const err = guard(p, "retry_staging");
  if (err) return err;
  applyEvent(p!.id, "retry_staging");
  const op = startOperation(p!.id, "retry_staging", ["Reinstalando no ambiente de teste", "Conferindo se o app está no ar"], 5_000, "staging_deployed");
  return json(202, op);
});
route("POST", "/projects/{projectId}/promote/retry", ({ params }) => {
  const p = getProject(params.projectId);
  const err = guard(p, "retry_promotion");
  if (err) return err;
  applyEvent(p!.id, "retry_promotion");
  const op = startOperation(p!.id, "retry_promotion", ["Reinstalando no ambiente oficial", "Conferindo se o app está no ar"], 5_000, "prod_deployed");
  return json(202, op);
});

const buildApi = registerBuildRoutes({
  route,
  json,
  problem,
  getProject: (pid) => getProject(pid),
  guard: (pid, action) => guard(getProject(pid), action),
  nextId: (prefix) => id(prefix),
  save,
  store: () => (db.build ??= {}),
  log,
  me: ME_EMAIL,
});

/** Garante o estado de construção (versões, conversa) de projetos que já passaram da preparação. */
function syncBuild(p: MockProject | undefined) {
  if (p && p.state !== "creating_repo" && p.state !== "setup_failed") buildApi.ensure(p.id);
}

/** fetch compatível com openapi-fetch que atende /api/* a partir do mock. */
export async function mockFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const req = input instanceof Request ? input : new Request(input, init);
  const url = new URL(req.url, "http://localhost");
  const path = url.pathname.replace(/^\/api/, "");
  const method = req.method.toUpperCase();
  let body: unknown;
  if (method !== "GET" && method !== "HEAD") {
    const text = await req.text();
    body = text ? JSON.parse(text) : undefined;
  }
  await new Promise((r) => setTimeout(r, import.meta.env.MODE === "test" ? 0 : 120 + Math.random() * 180));
  tickOperations();
  for (const [m, re, h] of routes) {
    if (m !== method) continue;
    const match = re.exec(path);
    if (match) return h({ params: { ...(match.groups ?? {}) }, query: url.searchParams, body });
  }
  return problem(404, "not_found", `Rota simulada não encontrada: ${method} ${path}`);
}
