// Mock do espaço de construção (T9): conversa com eventos ao longo do tempo, versões/arquivos/diff,
// restauração, prévia, ambientes e dados do Unity Catalog. Segue contracts/openapi.yaml.
import type { Project } from "@/api/types";
// Página da prévia simulada gerada em tempo de execução (blob:), só no modo demonstração.
const demoUrls = new Map<string, string>();
function demoPreview(app: string, caption: string): string {
  const key = `${app}|${caption}`;
  const cached = demoUrls.get(key);
  if (cached) return cached;
  const esc = (t: string) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
  const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>${esc(app)}</title>
<style>body{margin:0;font-family:system-ui,sans-serif;background:#f7f6f3;color:#1b3139}header{background:#1b3139;color:#fff;padding:14px 20px;font-weight:600}
main{padding:20px;display:grid;gap:16px}.k{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.c{background:#fff;border:1px solid #e3e0da;border-radius:10px;padding:14px}
.v{font-size:26px;font-weight:700}.b{height:14px;background:#ff3621;border-radius:4px;margin:6px 0}small{color:#5b6b70}</style></head>
<body><header>${esc(app)}</header><main><small>${esc(caption)}</small>
<div class="k"><div class="c"><small>Vendas do m\u00eas</small><div class="v">R$ 1,2 mi</div></div><div class="c"><small>Meta</small><div class="v">87%</div></div><div class="c"><small>Pedidos</small><div class="v">3.418</div></div></div>
<div class="c"><small>Vendas por regi\u00e3o</small><div>Sudeste<div class="b" style="width:90%"></div></div><div>Sul<div class="b" style="width:60%"></div></div><div>Nordeste<div class="b" style="width:45%"></div></div></div>
</main></body></html>`;
  const url = typeof URL.createObjectURL === "function" ? URL.createObjectURL(new Blob([html], { type: "text/html" })) : `about:blank#${encodeURIComponent(key)}`;
  demoUrls.set(key, url);
  return url;
}

type Json = (status: number, data: unknown, headers?: Record<string, string>) => Response;
type ProblemFn = (status: number, code: string, title: string, detail?: string) => Response;
type Handler = (ctx: { params: Record<string, string>; query: URLSearchParams; body: unknown }) => Response | Promise<Response>;

export interface MockApi {
  route: (method: string, pattern: string, h: Handler) => void;
  json: Json;
  problem: ProblemFn;
  getProject: (id: string) => (Project & { slug: string; name: string }) | undefined;
  guard: (projectId: string, action: string) => Response | null;
  nextId: (prefix: string) => string;
  save: () => void;
  store: () => Record<string, BuildState>;
  log: (projectId: string, kind: string, title: string, actor?: string) => void;
  me: string;
}

interface MockVersion {
  id: string;
  number: number;
  parentId: string | null;
  source: "template" | "agent" | "restore" | "github_sync" | "platform";
  summary: string;
  createdBy: string;
  createdAt: string;
  files: Record<string, string>;
}

interface MockEvent {
  seq: number;
  at: number; // ms desde o início do turn
  type: string;
  data: Record<string, unknown>;
  effect?: "version" | "assistant" | "preview" | "finish";
}

interface MockTurn {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  startedMs: number;
  events: MockEvent[];
  applied: number; // quantos eventos já tiveram efeito
  text: string;
  userMessageId: string;
  baseVersionId: string;
  resultVersionId: string | null;
  createdAt: string;
}

interface MockMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  author?: string;
  turnId?: string | null;
  versionId?: string | null;
  createdAt: string;
}

interface MockDeployment {
  id: string;
  versionId: string;
  versionNumber: number;
  startedMs: number;
  startedAt: string;
}

export interface BuildState {
  versions: MockVersion[];
  messages: MockMessage[];
  turns: Record<string, MockTurn>;
  activeTurnId: string | null;
  preview: MockDeployment | null;
  dataSources: { warehouseId: string | null; tables: { fullName: string; addedBy: string; addedAt: string }[] };
}

const iso = (ms = Date.now()) => new Date(ms).toISOString();
/** Nos testes a linha do tempo do mock roda 10x mais rápido. */
const SPEED = import.meta.env.MODE === "test" ? 0.1 : 1;
const T = (ms: number) => ms * SPEED;
const PROTECTED = [/^\.github\//, /^terraform\//, /^databricks\.yml$/, /^app\.yaml$/, /^vibe\.project\.json$/, /^config\/data-sources\.json$/, /^CODEOWNERS$/];
const isProtected = (p: string) => PROTECTED.some((re) => re.test(p));
const LANG: Record<string, string> = { tsx: "typescript", ts: "typescript", sql: "sql", yml: "yaml", yaml: "yaml", md: "markdown", json: "json", tf: "hcl" };
const langOf = (p: string) => LANG[p.split(".").pop() ?? ""];

function templateFiles(name: string, slug: string): Record<string, string> {
  return {
    "README.md": `# ${name}\n\nApp criado no Databricks Vibe Studio a partir do modelo padrão.\n`,
    "AGENTS.md": "# Instruções do assistente\n\n- Use os componentes do AppKit.\n- Consultas ficam em config/queries.\n",
    "app.yaml": "command: ['npm', 'run', 'start']\nenv:\n  - name: DATABRICKS_WAREHOUSE_ID\n    valueFrom: sql-warehouse\n",
    "databricks.yml": `bundle:\n  name: ${slug}\ntargets:\n  dev: {}\n  staging: {}\n  prod: {}\n`,
    ".github/workflows/ci.yml": "name: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci && npm test\n",
    "terraform/main.tf": '# Service principals, grants e permissões dos apps\nterraform {\n  required_providers {\n    databricks = { source = "databricks/databricks" }\n  }\n}\n',
    "vibe.project.json": JSON.stringify({ schemaVersion: 1, project: { name, slug } }, null, 2) + "\n",
    "config/data-sources.json": JSON.stringify({ schemaVersion: 1, warehouseId: "", tables: [] }, null, 2) + "\n",
    "client/src/App.tsx": 'import { Inicio } from "./pages/Inicio";\n\nexport default function App() {\n  return <Inicio />;\n}\n',
    "client/src/pages/Inicio.tsx": `export function Inicio() {\n  return (\n    <main className="p-6">\n      <h1 className="text-2xl font-semibold">${name}</h1>\n      <p>Comece descrevendo o app no chat.</p>\n    </main>\n  );\n}\n`,
    "server/server.ts": 'import { createApp } from "@databricks/appkit";\n\ncreateApp();\n',
    "tests/smoke.spec.ts": 'import { test, expect } from "@playwright/test";\n\ntest("abre", async ({ page }) => {\n  await page.goto("/");\n  await expect(page.getByRole("heading")).toBeVisible();\n});\n',
  };
}

// --- Catálogo simulado ------------------------------------------------------------------------

type Col = { name: string; type: string; comment?: string };
const CATALOG: Record<string, Record<string, Record<string, { comment?: string; type?: string; columns: Col[]; rows: unknown[][] }>>> = {
  main: {
    vendas: {
      pedidos: {
        comment: "Pedidos faturados por dia",
        columns: [
          { name: "pedido_id", type: "bigint" },
          { name: "data", type: "date" },
          { name: "regiao", type: "string", comment: "Sul, Sudeste, Norte, Nordeste, Centro-Oeste" },
          { name: "produto", type: "string" },
          { name: "valor", type: "decimal(12,2)" },
        ],
        rows: [
          [1001, "2026-11-28", "Sudeste", "Notebook", 5200.5],
          [1002, "2026-11-28", "Sul", "Monitor", 1300],
          [1003, "2026-11-29", "Nordeste", "Teclado", 250.9],
        ],
      },
      clientes: {
        comment: "Cadastro de clientes",
        columns: [
          { name: "cliente_id", type: "bigint" },
          { name: "nome", type: "string" },
          { name: "segmento", type: "string" },
        ],
        rows: [
          [1, "Mercado Bom Preço", "Varejo"],
          [2, "Construtora Alfa", "Indústria"],
        ],
      },
      metas: { type: "VIEW", comment: "Meta mensal por região", columns: [{ name: "mes", type: "date" }, { name: "regiao", type: "string" }, { name: "meta", type: "decimal(12,2)" }], rows: [["2026-11-01", "Sul", 150000]] },
    },
    rh: {
      salarios: { comment: "Restrito", columns: [{ name: "matricula", type: "bigint" }, { name: "salario", type: "decimal(12,2)" }], rows: [] },
    },
  },
  samples: {
    nyctaxi: {
      trips: {
        columns: [
          { name: "tpep_pickup_datetime", type: "timestamp" },
          { name: "trip_distance", type: "double" },
          { name: "fare_amount", type: "double" },
        ],
        rows: [["2016-02-14 16:52:13", 4.94, 19]],
      },
    },
  },
};
const FORBIDDEN = new Set(["main.rh.salarios"]);

// --- Diff simples (LCS) para o mock ------------------------------------------------------------

function unifiedDiff(path: string, a: string, b: string): string {
  const x = a.split("\n");
  const y = b.split("\n");
  const n = x.length;
  const m = y.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = x[i] === y[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out = [`--- a/${path}`, `+++ b/${path}`, `@@ -1,${n} +1,${m} @@`];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (x[i] === y[j]) {
      out.push(" " + x[i]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) out.push("-" + x[i++]);
    else out.push("+" + y[j++]);
  }
  while (i < n) out.push("-" + x[i++]);
  while (j < m) out.push("+" + y[j++]);
  return out.join("\n");
}

function changes(parent: MockVersion | undefined, v: MockVersion) {
  const out: { path: string; change: "added" | "modified" | "deleted" }[] = [];
  const pf = parent?.files ?? {};
  for (const [p, c] of Object.entries(v.files)) {
    if (!(p in pf)) out.push({ path: p, change: "added" });
    else if (pf[p] !== c) out.push({ path: p, change: "modified" });
  }
  for (const p of Object.keys(pf)) if (!(p in v.files)) out.push({ path: p, change: "deleted" });
  return out.sort((a, b) => a.path.localeCompare(b.path));
}

// --- Registro das rotas -------------------------------------------------------------------------

export function registerBuildRoutes(api: MockApi) {
  const { route, json, problem } = api;

  function ensure(projectId: string): BuildState | null {
    const p = api.getProject(projectId);
    if (!p) return null;
    const st = api.store();
    if (!st[projectId]) {
      const created = p.createdAt;
      const v1: MockVersion = {
        id: `ver-${projectId}-1`,
        number: 1,
        parentId: null,
        source: "template",
        summary: "Versão inicial a partir do modelo padrão",
        createdBy: "system",
        createdAt: created,
        files: templateFiles(p.name, p.slug),
      };
      const s: BuildState = { versions: [v1], messages: [], turns: {}, activeTurnId: null, preview: null, dataSources: { warehouseId: null, tables: [] } };
      if (p.description) {
        s.messages.push({ id: api.nextId("msg"), role: "user", content: p.description, author: p.createdBy, createdAt: created });
      }
      if (p.state !== "creating_repo" && p.state !== "setup_failed") {
        // Primeira resposta do assistente (o turn automático já terminou).
        const v2: MockVersion = {
          ...v1,
          id: `ver-${projectId}-2`,
          number: 2,
          parentId: v1.id,
          source: "agent",
          summary: "Criei a página inicial com os números principais.",
          createdBy: p.createdBy,
          createdAt: created,
          files: {
            ...v1.files,
            "client/src/pages/Inicio.tsx": v1.files["client/src/pages/Inicio.tsx"].replace(
              "<p>Comece descrevendo o app no chat.</p>",
              `<p>${p.description ?? "Painel inicial"}</p>\n      <section className="grid grid-cols-3 gap-4">{/* indicadores */}</section>`,
            ),
          },
        };
        s.versions.push(v2);
        s.messages.push({
          id: api.nextId("msg"),
          role: "assistant",
          content: "Criei a **página inicial** com o título e um espaço para os indicadores. Quer que eu escolha os dados e monte um gráfico?",
          versionId: v2.id,
          createdAt: created,
        });
        s.preview = { id: api.nextId("dep"), versionId: v2.id, versionNumber: 2, startedMs: Date.parse(created), startedAt: created };
      }
      st[projectId] = s;
      api.save();
    }
    const s = st[projectId];
    p.draftVersionId = s.versions[s.versions.length - 1].id;
    p.activeTurnId = s.activeTurnId;
    return s;
  }

  const draft = (s: BuildState) => s.versions[s.versions.length - 1];
  const findVersion = (s: BuildState, id: string) => (id === "draft" ? draft(s) : s.versions.find((v) => v.id === id));

  function addVersion(projectId: string, s: BuildState, files: Record<string, string>, source: MockVersion["source"], summary: string, id?: string) {
    const parent = draft(s);
    const v: MockVersion = { id: id ?? api.nextId("ver"), number: parent.number + 1, parentId: parent.id, source, summary, createdBy: api.me, createdAt: iso(), files };
    s.versions.push(v);
    api.log(projectId, "version_created", `Versão ${v.number}: ${summary}`, source === "agent" ? "system" : api.me);
    return v;
  }

  function startPreview(s: BuildState) {
    const v = draft(s);
    s.preview = { id: api.nextId("dep"), versionId: v.id, versionNumber: v.number, startedMs: Date.now(), startedAt: iso() };
  }

  function previewView(projectId: string, s: BuildState) {
    const d = s.preview;
    if (!d) return null;
    const p = api.getProject(projectId)!;
    const el = Date.now() - d.startedMs;
    const status = el < T(1500) ? "pending" : el < T(4500) ? "deploying" : "ready";
    const message = status === "pending" ? "Preparando a prévia…" : status === "deploying" ? "Instalando a nova versão… quase lá" : "Prévia pronta";
    return {
      id: d.id,
      environment: "dev",
      label: "Prévia",
      status,
      statusLabel: status === "ready" ? "Prévia pronta" : status === "pending" ? "Na fila" : "Atualizando",
      appName: `${p.slug}-dev`,
      url: status === "ready" ? demoPreview(p.name, `Prévia da versão ${d.versionNumber} (demonstração)`) : null,
      versionId: d.versionId,
      versionNumber: d.versionNumber,
      releaseNumber: null,
      commitSha: null,
      workflowRunUrl: null,
      message,
      startedAt: d.startedAt,
      finishedAt: status === "ready" ? iso(d.startedMs + T(4500)) : null,
    };
  }

  function tickTurn(projectId: string, s: BuildState, t: MockTurn) {
    const el = Date.now() - t.startedMs;
    while (t.applied < t.events.length && t.events[t.applied].at <= el) {
      const e = t.events[t.applied];
      t.applied++;
      if (t.status === "queued") t.status = "running";
      if (e.effect === "version") {
        const base = draft(s);
        const page = base.files["client/src/pages/Inicio.tsx"] ?? "";
        const files = {
          ...base.files,
          "client/src/pages/Inicio.tsx": page.replace("    </main>", `      <p>${t.text.replace(/[<>]/g, "")}</p>\n    </main>`),
          "config/queries/vendas_por_regiao.sql": "SELECT regiao, SUM(valor) AS total\nFROM main.vendas.pedidos\nGROUP BY regiao\nORDER BY total DESC\n",
        };
        const v = addVersion(projectId, s, files, "agent", String(e.data.summary), String(e.data.versionId));
        t.resultVersionId = v.id;
      } else if (e.effect === "assistant") {
        s.messages.push({ id: String(e.data.messageId), role: "assistant", content: String(e.data.content), turnId: t.id, versionId: t.resultVersionId, createdAt: iso() });
      } else if (e.effect === "preview") {
        startPreview(s);
      } else if (e.effect === "finish") {
        t.status = "succeeded";
        s.activeTurnId = null;
      }
    }
  }

  function tickAll(projectId: string, s: BuildState) {
    for (const t of Object.values(s.turns)) if (t.status === "queued" || t.status === "running") tickTurn(projectId, s, t);
    api.save();
  }

  // Conversa
  route("GET", "/projects/{projectId}/messages", ({ params }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    tickAll(params.projectId, s);
    return json(200, { items: s.messages, nextCursor: null });
  });

  route("POST", "/projects/{projectId}/messages", ({ params, body }) => {
    const pid = params.projectId;
    const s = ensure(pid);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    tickAll(pid, s);
    const text = String((body as { text?: string })?.text ?? "").trim();
    if (!text) return problem(422, "validation_error", "Escreva uma mensagem.");
    if (text.includes("#indisponivel")) return problem(503, "llm_unavailable", "Assistente indisponível no momento");
    if (s.activeTurnId) return problem(409, "turn_in_progress", "O assistente ainda está trabalhando no pedido anterior.");
    const err = api.guard(pid, "send_message");
    if (err) return err;
    // Como o backend: algo parecido com token/senha é removido e um aviso de sistema é registrado.
    const SECRET_RE = /\b(dapi[0-9a-f]{16,}|gh[pous]_[A-Za-z0-9]{20,}|senha\s*[:=]\s*\S+)/gi;
    const redacted = text.replace(SECRET_RE, "[segredo removido]");
    const msg: MockMessage = { id: api.nextId("msg"), role: "user", content: redacted, author: api.me, createdAt: iso() };
    const turnId = api.nextId("turn");
    msg.turnId = turnId;
    s.messages.push(msg);
    if (redacted !== text) {
      s.messages.push({
        id: api.nextId("msg"),
        role: "system",
        content: "Removemos algo que parecia uma senha ou token da sua mensagem. Nunca compartilhe credenciais no chat.",
        createdAt: iso(),
      });
    }
    const versionId = api.nextId("ver");
    const messageId = api.nextId("msg");
    const summary = `Atualizei a página inicial: “${text.slice(0, 60)}”.`;
    let seq = 0;
    const ev = (at: number, type: string, data: Record<string, unknown>, effect?: MockEvent["effect"]): MockEvent => ({ seq: ++seq, at: T(at), type, data, effect });
    const turn: MockTurn = {
      id: turnId,
      status: "queued",
      startedMs: Date.now(),
      applied: 0,
      text,
      userMessageId: msg.id,
      baseVersionId: draft(s).id,
      resultVersionId: null,
      createdAt: iso(),
      events: [
        ev(200, "status", { status: "running", label: "Entendendo o seu pedido" }),
        ev(700, "assistant_delta", { text: "Vou ajustar a página inicial e criar a consulta de vendas por região." }),
        ev(1000, "tool_call", { tool: "write_file", label: "Montando a página Início", status: "started" }),
        ev(1700, "file_changed", { path: "client/src/pages/Inicio.tsx", change: "modified" }),
        ev(1900, "tool_call", { tool: "write_file", label: "Montando a página Início", status: "finished" }),
        ev(2100, "tool_call", { tool: "add_query", label: "Criando a consulta de vendas por região", status: "started" }),
        ev(2700, "file_changed", { path: "config/queries/vendas_por_regiao.sql", change: "added" }),
        ev(2900, "tool_call", { tool: "add_query", label: "Criando a consulta de vendas por região", status: "finished" }),
        ev(3200, "version_created", { versionId, number: draft(s).number + 1, summary }, "version"),
        ev(3300, "assistant_message", { messageId, content: `${summary}\n\n- Página **Início** atualizada\n- Nova consulta \`vendas_por_regiao\`\n\nA prévia está sendo atualizada.` }, "assistant"),
        ev(3400, "preview_status", { deploymentId: "dep-next", status: "pending" }, "preview"),
        ev(3500, "status", { status: "succeeded", label: "Concluído" }),
        ev(3600, "done", { status: "succeeded" }, "finish"),
      ],
    };
    s.turns[turnId] = turn;
    s.activeTurnId = turnId;
    api.save();
    return json(202, { message: msg, turn: turnView(pid, turn) }, { Location: `/api/projects/${pid}/turns/${turnId}` });
  });

  function turnView(projectId: string, t: MockTurn) {
    return {
      id: t.id,
      projectId,
      status: t.status,
      userMessageId: t.userMessageId,
      baseVersionId: t.baseVersionId,
      resultVersionId: t.resultVersionId,
      error: null,
      createdAt: t.createdAt,
      startedAt: iso(t.startedMs),
      finishedAt: t.status === "succeeded" || t.status === "cancelled" ? iso() : null,
    };
  }

  route("GET", "/projects/{projectId}/turns/{turnId}", ({ params }) => {
    const s = ensure(params.projectId);
    const t = s?.turns[params.turnId];
    if (!s || !t) return problem(404, "not_found", "Pedido não encontrado.");
    tickAll(params.projectId, s);
    return json(200, turnView(params.projectId, t));
  });

  route("GET", "/projects/{projectId}/turns/{turnId}/events", ({ params, query }) => {
    const s = ensure(params.projectId);
    const t = s?.turns[params.turnId];
    if (!s || !t) return problem(404, "not_found", "Pedido não encontrado.");
    tickAll(params.projectId, s);
    const after = Number(query.get("after") ?? 0);
    const visible = t.events.slice(0, t.applied).filter((e) => e.seq > after);
    const lastSeq = t.applied ? t.events[t.applied - 1].seq : 0;
    return json(200, {
      items: visible.map((e) => ({ seq: e.seq, type: e.type, at: iso(t.startedMs + e.at), data: e.data })),
      turnStatus: t.status,
      lastSeq,
    });
  });

  route("POST", "/projects/{projectId}/turns/{turnId}/cancel", ({ params }) => {
    const s = ensure(params.projectId);
    const t = s?.turns[params.turnId];
    if (!s || !t) return problem(404, "not_found", "Pedido não encontrado.");
    tickAll(params.projectId, s);
    if (t.status !== "queued" && t.status !== "running") return problem(409, "invalid_transition", "Esse pedido já terminou.");
    const el = Date.now() - t.startedMs;
    const kept = t.events.slice(0, t.applied);
    let seq = kept.length ? kept[kept.length - 1].seq : 0;
    t.events = [
      ...kept,
      { seq: ++seq, at: el, type: "status", data: { status: "cancelled", label: "Pedido cancelado" } },
      { seq: ++seq, at: el, type: "done", data: { status: "cancelled" } },
    ];
    t.applied = t.events.length;
    t.status = "cancelled";
    s.activeTurnId = null;
    s.messages.push({ id: api.nextId("msg"), role: "system", content: "Você cancelou o pedido. Nada foi alterado.", turnId: t.id, createdAt: iso() });
    api.save();
    return json(202, turnView(params.projectId, t));
  });

  // Versões e arquivos
  route("GET", "/projects/{projectId}/versions", ({ params }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    tickAll(params.projectId, s);
    const d = draft(s);
    const items = [...s.versions].reverse().map((v) => {
      const ch = changes(s.versions.find((x) => x.id === v.parentId), v);
      return {
        id: v.id,
        number: v.number,
        parentId: v.parentId,
        source: v.source,
        summary: v.summary,
        createdBy: v.createdBy,
        createdAt: v.createdAt,
        commitSha: null,
        isDraft: v.id === d.id,
        stats: {
          filesAdded: ch.filter((c) => c.change === "added").length,
          filesModified: ch.filter((c) => c.change === "modified").length,
          filesDeleted: ch.filter((c) => c.change === "deleted").length,
        },
      };
    });
    return json(200, { items, nextCursor: null });
  });

  route("GET", "/projects/{projectId}/versions/{versionId}/files", ({ params }) => {
    const s = ensure(params.projectId);
    const v = s && findVersion(s, params.versionId);
    if (!s || !v) return problem(404, "not_found", "Versão não encontrada.");
    const ch = new Map(changes(s.versions.find((x) => x.id === v.parentId), v).map((c) => [c.path, c.change]));
    const items = Object.entries(v.files)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([path, c]) => ({
        path,
        size: new TextEncoder().encode(c).length,
        sha: `sha-${path.length}-${c.length}`,
        language: langOf(path),
        protected: isProtected(path),
        changedInVersion: v.parentId ? ((ch.get(path) as "added" | "modified" | undefined) ?? null) : null,
      }));
    return json(200, { versionId: v.id, items });
  });

  route("GET", "/projects/{projectId}/versions/{versionId}/files/content", ({ params, query }) => {
    const s = ensure(params.projectId);
    const v = s && findVersion(s, params.versionId);
    const path = query.get("path") ?? "";
    if (!s || !v) return problem(404, "not_found", "Versão não encontrada.");
    if (!path || path.includes("..") || path.startsWith("/") || path.includes("\\")) return problem(422, "invalid_path", "Caminho de arquivo inválido.");
    const c = v.files[path];
    if (c === undefined) return problem(404, "not_found", "Arquivo não encontrado nesta versão.");
    return json(200, { path, encoding: "utf-8", content: c, size: new TextEncoder().encode(c).length, language: langOf(path) });
  });

  route("GET", "/projects/{projectId}/versions/{versionId}/diff", ({ params, query }) => {
    const s = ensure(params.projectId);
    const v = s && findVersion(s, params.versionId);
    if (!s || !v) return problem(404, "not_found", "Versão não encontrada.");
    const base = s.versions.find((x) => x.id === (query.get("against") ?? v.parentId));
    const files = changes(base, v).map((c) => ({
      ...c,
      patch: unifiedDiff(c.path, base?.files[c.path] ?? "", c.change === "deleted" ? "" : v.files[c.path]),
    }));
    return json(200, { versionId: v.id, againstVersionId: base?.id ?? null, files });
  });

  route("POST", "/projects/{projectId}/versions/{versionId}/restore", ({ params }) => {
    const s = ensure(params.projectId);
    const v = s && findVersion(s, params.versionId);
    if (!s || !v) return problem(404, "not_found", "Versão não encontrada.");
    const err = api.guard(params.projectId, "restore_version");
    if (err) return err;
    if (s.activeTurnId) return problem(409, "turn_in_progress", "Aguarde o assistente terminar o pedido atual.");
    const nv = addVersion(params.projectId, s, { ...v.files }, "restore", `Restaurada a partir da versão ${v.number}`);
    startPreview(s);
    api.save();
    return json(201, { id: nv.id, number: nv.number, parentId: nv.parentId, source: nv.source, summary: nv.summary, createdBy: nv.createdBy, createdAt: nv.createdAt, commitSha: null, isDraft: true });
  });

  // Prévia e ambientes
  route("GET", "/projects/{projectId}/preview", ({ params }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    tickAll(params.projectId, s);
    const d = previewView(params.projectId, s);
    return d ? json(200, d) : problem(404, "not_found", "A prévia ainda não foi criada.");
  });

  route("POST", "/projects/{projectId}/preview", ({ params }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    const err = api.guard(params.projectId, "refresh_preview");
    if (err) return err;
    startPreview(s);
    api.save();
    return json(202, previewView(params.projectId, s));
  });

  route("GET", "/projects/{projectId}/environments", ({ params }) => {
    const p = api.getProject(params.projectId);
    const s = ensure(params.projectId);
    if (!p || !s) return problem(404, "not_found", "Projeto não encontrado.");
    tickAll(params.projectId, s);
    const dev = previewView(params.projectId, s) ?? {
      environment: "dev",
      label: "Prévia",
      status: "not_deployed",
      statusLabel: "Ainda não criada",
      appName: `${p.slug}-dev`,
      url: null,
    };
    const stage = p.stage;
    const stgReady = stage >= 4 && p.state !== "deploying_staging" && p.state !== "staging_failed";
    const staging = {
      environment: "staging",
      label: "Ambiente de teste",
      appName: `${p.slug}-stg`,
      status: p.state === "deploying_staging" ? "deploying" : p.state === "staging_failed" ? "failed" : stgReady ? "ready" : "not_deployed",
      statusLabel: p.state === "deploying_staging" ? "Instalando" : p.state === "staging_failed" ? "Falhou" : stgReady ? "No ar" : "Ainda não publicado",
      url: stgReady ? demoPreview(p.name, "Ambiente de teste (demonstração)") : null,
      message: p.state === "staging_failed" ? "A verificação automática encontrou um erro na consulta." : null,
      workflowRunUrl: stage >= 4 && p.repo ? `${p.repo.url}/actions/runs/1` : null,
    };
    const live = p.liveVersionNumber;
    const prod = {
      environment: "prod",
      label: "Ambiente oficial",
      appName: p.slug,
      status: p.state === "deploying_prod" ? "deploying" : p.state === "prod_failed" ? "failed" : live ? "ready" : "not_deployed",
      statusLabel: p.state === "deploying_prod" ? "Publicando" : p.state === "prod_failed" ? "Falhou" : live ? `Versão ${live} no ar` : "Ainda não publicado",
      url: live ? demoPreview(p.name, "Ambiente oficial (demonstração)") : null,
      releaseNumber: live,
    };
    return json(200, { items: [dev, staging, prod] });
  });

  // Dados do Unity Catalog
  route("GET", "/data/warehouses", () =>
    json(200, {
      items: [
        { id: "wh-001", name: "Serverless Starter Warehouse", state: "RUNNING", serverless: true },
        { id: "wh-002", name: "Analytics (pro)", state: "STOPPED", serverless: false },
      ],
    }),
  );
  route("GET", "/data/catalogs", () => json(200, { items: Object.keys(CATALOG).map((c) => ({ name: c, fullName: c, comment: null })) }));
  route("GET", "/data/catalogs/{catalog}/schemas", ({ params }) => {
    const c = CATALOG[params.catalog];
    if (!c) return problem(404, "not_found", "Catálogo não encontrado.");
    return json(200, { items: Object.keys(c).map((s) => ({ name: s, fullName: `${params.catalog}.${s}`, comment: null })) });
  });
  route("GET", "/data/catalogs/{catalog}/schemas/{schema}/tables", ({ params }) => {
    const sch = CATALOG[params.catalog]?.[params.schema];
    if (!sch) return problem(404, "not_found", "Schema não encontrado.");
    return json(200, {
      items: Object.entries(sch).map(([t, d]) => ({ name: t, fullName: `${params.catalog}.${params.schema}.${t}`, tableType: d.type ?? "MANAGED", comment: d.comment ?? null })),
    });
  });
  route("GET", "/data/tables/{fullName}", ({ params, query }) => {
    const fullName = decodeURIComponent(params.fullName);
    const [c, s, t] = fullName.split(".");
    const d = CATALOG[c]?.[s]?.[t];
    if (!d) return problem(404, "not_found", "Tabela não encontrada.");
    if (FORBIDDEN.has(fullName)) return problem(403, "forbidden_data", "Você não tem acesso a esta tabela", `Peça permissão de leitura (SELECT) em ${fullName} ao responsável pelos dados.`);
    return json(200, {
      name: t,
      fullName,
      tableType: d.type ?? "MANAGED",
      comment: d.comment ?? null,
      columns: d.columns.map((col) => ({ ...col, comment: col.comment ?? null, nullable: true })),
      sample: query.get("sample") === "true" ? { columns: d.columns.map((col) => col.name), rows: d.rows } : null,
    });
  });

  function dataSourcesView(s: BuildState) {
    return {
      warehouseId: s.dataSources.warehouseId,
      tables: s.dataSources.tables.map((t) => {
        const [c, sc, tb] = t.fullName.split(".");
        return { ...t, columns: CATALOG[c]?.[sc]?.[tb]?.columns.map(({ name, type }) => ({ name, type })) ?? [] };
      }),
    };
  }

  route("GET", "/projects/{projectId}/data-sources", ({ params }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    return json(200, dataSourcesView(s));
  });

  route("PUT", "/projects/{projectId}/data-sources", ({ params, body }) => {
    const s = ensure(params.projectId);
    if (!s) return problem(404, "not_found", "Projeto não encontrado.");
    const err = api.guard(params.projectId, "select_data");
    if (err) return err;
    const b = body as { warehouseId?: string; tables: string[] };
    const denied = b.tables.find((t) => FORBIDDEN.has(t));
    if (denied) return problem(403, "forbidden_data", "Você não tem acesso a uma das tabelas", `Peça permissão de leitura (SELECT) em ${denied}.`);
    const prev = new Map(s.dataSources.tables.map((t) => [t.fullName, t]));
    s.dataSources = {
      warehouseId: b.warehouseId ?? null,
      tables: b.tables.map((fullName) => prev.get(fullName) ?? { fullName, addedBy: api.me, addedAt: iso() }),
    };
    const base = draft(s);
    addVersion(
      params.projectId,
      s,
      { ...base.files, "config/data-sources.json": JSON.stringify({ schemaVersion: 1, warehouseId: b.warehouseId ?? "", tables: b.tables }, null, 2) + "\n" },
      "platform",
      `Dados atualizados: ${b.tables.length} tabela${b.tables.length === 1 ? "" : "s"}`,
    );
    startPreview(s);
    api.save();
    return json(200, dataSourcesView(s));
  });

  return { ensure };
}
