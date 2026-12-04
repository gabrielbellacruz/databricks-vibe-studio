import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Save, Settings } from "lucide-react";
import { useConfig, useCreateArea, useMe, useUpdateArea, type AreaUpdate } from "@/api/hooks";
import { DeleteAreaZone } from "./DeleteAreaZone";
import type { Area } from "@/api/types";
import { ApiError, errorMessage } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/label";
import { Input, Textarea } from "@/components/ui/input";
import { Alert, Spinner } from "@/components/ui/misc";
import { slugify } from "@/lib/utils";

const SLUG_RE = /^[a-z0-9-]{2,30}$/;

/** Aceita "dbc-x.cloud.databricks.com" ou com https://; devolve URL https sem barra final. */
export function normalizeHost(v: string): string {
  const t = v.trim();
  const withScheme = /^https?:\/\//i.test(t) ? t : `https://${t}`;
  return withScheme.replace(/\/+$/, "");
}

const TEAM_RE = /^@[A-Za-z0-9-]+(\/[A-Za-z0-9._-]+)?$/;
const KNOWN_FIELDS = ["name", "slug", "githubOwner", "defaultCatalog", "defaultSchema", "stagingWorkspaceHost", "stagingWarehouseId", "prodWorkspaceHost", "prodWarehouseId", "techReviewTeam"];
const ADVANCED_FIELDS = ["stagingWorkspaceHost", "stagingWarehouseId", "prodWorkspaceHost", "prodWarehouseId", "techReviewTeam"];
const WAREHOUSE_RE = /^[A-Za-z0-9-]{4,64}$/;

/** O workspace informado é diferente do da plataforma? (desconhecido = não exigimos; o backend valida). */
export function isOtherWorkspace(host: string, platformHost?: string | null): boolean {
  if (!host.trim() || !platformHost) return false;
  return normalizeHost(host).toLowerCase() !== normalizeHost(platformHost).toLowerCase();
}

export function warehouseError(id: string, required: boolean): string | undefined {
  if (!id.trim()) return required ? "Obrigatório quando o workspace é diferente do da plataforma." : undefined;
  return WAREHOUSE_RE.test(id.trim()) ? undefined : "Use o ID do SQL Warehouse (ex.: 1a2b3c4d5e6f7a8b).";
}

/** "minha-org/time-ti" → "@minha-org/time-ti". */
export function normalizeTeam(v: string): string {
  const t = v.trim();
  return t.startsWith("@") ? t : `@${t}`;
}

export function teamError(v: string): string | undefined {
  if (!v.trim()) return undefined;
  return TEAM_RE.test(normalizeTeam(v)) ? undefined : "Use o formato @organizacao/time (ou @usuario).";
}

export function hostError(v: string): string | undefined {
  if (!v.trim()) return undefined;
  try {
    const u = new URL(normalizeHost(v));
    if (u.protocol !== "https:" || !u.hostname.includes(".")) throw new Error();
    return undefined;
  } catch {
    return "Informe o endereço do workspace, ex.: https://dbc-xxxx.cloud.databricks.com";
  }
}

export function CreateAreaDialog() {
  return <AreaFormDialog />;
}

/** "Configurações da área": o mesmo formulário em modo edição (PATCH só com o que mudou). */
export function AreaSettingsDialog({ area }: { area: Area }) {
  return <AreaFormDialog area={area} />;
}

/** Monta o corpo do PATCH com apenas os campos alterados; vazio em campo opcional = null (limpar). */
export function buildAreaPatch(
  area: Area,
  form: {
    name: string;
    description: string;
    catalog: string;
    schema: string;
    stagingHost: string;
    prodHost: string;
    stagingWh: string;
    prodWh: string;
    techTeam: string;
  },
  platformHost?: string | null,
): { body: AreaUpdate; error?: string } {
  const body: Record<string, string | null> = {};
  const set = (key: keyof AreaUpdate, next: string | null, prev: string | null | undefined) => {
    if ((next ?? "") !== (prev ?? "")) body[key] = next;
  };
  const opt = (v: string) => (v.trim() ? v.trim() : null);
  set("name", form.name.trim(), area.name);
  set("description", form.description.trim(), area.description ?? "");
  set("defaultCatalog", opt(form.catalog), area.defaultCatalog);
  set("defaultSchema", opt(form.schema), area.defaultSchema);
  set("stagingWarehouseId", opt(form.stagingWh), area.stagingWarehouseId);
  set("prodWarehouseId", opt(form.prodWh), area.prodWarehouseId);
  set("techReviewTeam", form.techTeam.trim() ? normalizeTeam(form.techTeam) : null, area.techReviewTeam);
  // Host vazio = voltar ao workspace da plataforma (o contrato não aceita null em host).
  let error: string | undefined;
  for (const [key, value, prev] of [
    ["stagingWorkspaceHost", form.stagingHost, area.stagingWorkspaceHost],
    ["prodWorkspaceHost", form.prodHost, area.prodWorkspaceHost],
  ] as const) {
    const next = value.trim() ? normalizeHost(value) : prev ? (platformHost ? normalizeHost(platformHost) : undefined) : null;
    if (next === undefined) {
      error = "Para voltar ao workspace da plataforma, informe o endereço dele no campo.";
      continue;
    }
    set(key, next, prev);
  }
  return { body: body as AreaUpdate, error };
}

function AreaFormDialog({ area }: { area?: Area }) {
  const editing = !!area;
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [githubOwner, setGithubOwner] = useState("");
  const [catalog, setCatalog] = useState("");
  const [schema, setSchema] = useState("");
  const [stagingHost, setStagingHost] = useState("");
  const [prodHost, setProdHost] = useState("");
  const [stagingWh, setStagingWh] = useState("");
  const [prodWh, setProdWh] = useState("");
  const config = useConfig();
  const me = useMe();
  const platformHost = config.data?.workspaceHost;
  const [techTeam, setTechTeam] = useState("");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const create = useCreateArea();
  const update = useUpdateArea(area?.id ?? "");
  const mutation = editing ? update : create;
  const [patchError, setPatchError] = useState<string | undefined>();
  // Modo edição: preenche com os valores atuais sempre que o diálogo abre.
  useEffect(() => {
    if (!open || !area) return;
    setName(area.name);
    setSlug(area.slug);
    setSlugTouched(true);
    setDescription(area.description ?? "");
    setGithubOwner(area.githubOwner);
    setCatalog(area.defaultCatalog ?? "");
    setSchema(area.defaultSchema ?? "");
    setStagingHost(area.stagingWorkspaceHost ?? "");
    setProdHost(area.prodWorkspaceHost ?? "");
    setStagingWh(area.stagingWarehouseId ?? "");
    setProdWh(area.prodWarehouseId ?? "");
    setTechTeam(area.techReviewTeam ?? "");
    setCreated(null);
    setPatchError(undefined);
    // Só ao abrir (ou trocar de área): refetch em segundo plano não pode apagar o que está sendo digitado.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, area?.id]);
  // Área criada com avisos (Area.warnings, só na resposta do POST): mantém o diálogo aberto para mostrá-los.
  const [created, setCreated] = useState<Area | null>(null);
  const warnings = created?.warnings ?? [];
  const warnFor = (f: string) => warnings.filter((w) => w.field === f).map((w) => w.message).join(" ") || undefined;
  const generalWarnings = warnings.filter((w) => !w.field || !KNOWN_FIELDS.includes(w.field));
  const navigate = useNavigate();
  const effectiveSlug = slugTouched ? slug : slugify(name, 30);
  const slugError = effectiveSlug && !SLUG_RE.test(effectiveSlug) ? "Use de 2 a 30 letras minúsculas, números ou hífen." : undefined;
  const stagingErr = hostError(stagingHost);
  const prodErr = hostError(prodHost);
  const teamErr = teamError(techTeam);
  const stagingWhErr = warehouseError(stagingWh, !stagingErr && isOtherWorkspace(stagingHost, platformHost));
  const prodWhErr = warehouseError(prodWh, !prodErr && isOtherWorkspace(prodHost, platformHost));
  const valid =
    name.trim().length >= 2 &&
    SLUG_RE.test(effectiveSlug) &&
    githubOwner.trim().length > 0 &&
    !stagingErr &&
    !prodErr &&
    !teamErr &&
    !stagingWhErr &&
    !prodWhErr;
  const fieldErr = (f: string) =>
    mutation.error instanceof ApiError ? mutation.error.problem?.errors?.find((e) => e.field === f)?.message : undefined;
  const formValues = { name, description, catalog, schema, stagingHost, prodHost, stagingWh, prodWh, techTeam };
  const patch = area ? buildAreaPatch(area, formValues, platformHost) : null;
  const hasChanges = !patch || Object.keys(patch.body).length > 0;

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) {
          mutation.reset();
          if (created && !editing) {
            const id = created.id;
            setCreated(null);
            navigate(`/areas/${id}`);
          }
        }
      }}
    >
      <DialogTrigger asChild>
        {editing ? (
          <Button variant="outline" size="lg">
            <Settings /> Configurações da área
          </Button>
        ) : (
          <Button variant="outline">
            <Plus /> Nova área
          </Button>
        )}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{editing ? "Configurações da área" : "Nova área"}</DialogTitle>
          <DialogDescription>
            {editing
              ? "Ajuste os dados, os workspaces e o time de revisão da área. Só o que você mudar é salvo."
              : "Áreas agrupam projetos de um time (ex.: Comercial, Financeiro) e definem onde os apps ficam guardados."}
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (!valid || created) return;
            const onError = (err: unknown) => {
              // 422 em campo da seção avançada (ex.: time obrigatório para organização) → abre a seção.
              const fields = err instanceof ApiError ? (err.problem?.errors ?? []).map((e) => e.field) : [];
              if (fields.some((f) => f && ADVANCED_FIELDS.includes(f))) setAdvancedOpen(true);
            };
            if (editing && area && patch) {
              if (patch.error) return setPatchError(patch.error);
              setPatchError(undefined);
              update.mutate(patch.body, {
                onError,
                onSuccess: (saved) => {
                  if (saved.warnings?.length) {
                    setCreated(saved);
                    if (saved.warnings.some((w) => w.field && ADVANCED_FIELDS.includes(w.field))) setAdvancedOpen(true);
                    return;
                  }
                  setOpen(false);
                },
              });
              return;
            }
            create.mutate(
              {
                name: name.trim(),
                slug: effectiveSlug,
                githubOwner: githubOwner.trim(),
                ...(description.trim() ? { description: description.trim() } : {}),
                ...(catalog.trim() ? { defaultCatalog: catalog.trim() } : {}),
                ...(schema.trim() ? { defaultSchema: schema.trim() } : {}),
                ...(stagingHost.trim() ? { stagingWorkspaceHost: normalizeHost(stagingHost) } : {}),
                ...(prodHost.trim() ? { prodWorkspaceHost: normalizeHost(prodHost) } : {}),
                ...(stagingWh.trim() ? { stagingWarehouseId: stagingWh.trim() } : {}),
                ...(prodWh.trim() ? { prodWarehouseId: prodWh.trim() } : {}),
                ...(techTeam.trim() ? { techReviewTeam: normalizeTeam(techTeam) } : {}),
              },
              {
                onError: (err) => {
                  // 422 em campo da seção avançada (ex.: time obrigatório para organização) → abre a seção.
                  const fields = err instanceof ApiError ? (err.problem?.errors ?? []).map((e) => e.field) : [];
                  if (fields.some((f) => f && ADVANCED_FIELDS.includes(f))) setAdvancedOpen(true);
                },
                onSuccess: (area) => {
                  if (area.warnings?.length) {
                    setCreated(area);
                    if (area.warnings.some((w) => w.field && ADVANCED_FIELDS.includes(w.field))) setAdvancedOpen(true);
                    return;
                  }
                  setOpen(false);
                  navigate(`/areas/${area.id}`);
                },
              },
            );
          }}
        >
          {created ? (
            <Alert title={editing ? "Configurações salvas" : "Área criada"} className="border-warning/50 bg-warning/5">
              Revise os avisos destacados em amarelo. Eles não impedem o uso da área, mas podem afetar a publicação dos apps.
              {generalWarnings.length ? (
                <ul className="mt-1 list-disc pl-5">
                  {generalWarnings.map((w, i) => (
                    <li key={`${w.code}-${i}`}>{w.message}</li>
                  ))}
                </ul>
              ) : null}
            </Alert>
          ) : null}
          {/* Depois de criada, os campos ficam só para leitura: a área já existe (editar aqui criaria outra). */}
          <fieldset disabled={!!created} className="contents">
          <Field label="Nome da área" htmlFor="area-name" error={fieldErr("name")}
                warning={warnFor("name")}>
            <Input id="area-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Ex.: Comercial" autoFocus maxLength={80} />
          </Field>
          <Field label="Identificador" htmlFor="area-slug" hint={editing ? "Não pode ser alterado depois da criação." : "Usado nos endereços. Gerado a partir do nome."} error={slugError ?? fieldErr("slug")}
                warning={warnFor("slug")}>
            <Input
              id="area-slug"
              value={effectiveSlug}
              onChange={(e) => {
                setSlugTouched(true);
                setSlug(e.target.value);
              }}
              maxLength={30}
              readOnly={editing}
              aria-readonly={editing}
              className={editing ? "bg-muted" : undefined}
            />
          </Field>
          <Field label="Descrição (opcional)" htmlFor="area-desc">
            <Textarea id="area-desc" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} className="min-h-[60px]" />
          </Field>
          <Field
            label="Organização no GitHub"
            htmlFor="area-gh"
            hint={editing ? "Não pode ser alterada depois da criação (os repositórios já estão lá)." : "Conta ou organização onde os repositórios dos apps serão criados."}
            error={fieldErr("githubOwner")}
                warning={warnFor("githubOwner")}
          >
            <Input
              id="area-gh"
              value={githubOwner}
              onChange={(e) => setGithubOwner(e.target.value)}
              placeholder="ex.: minha-empresa"
              readOnly={editing}
              aria-readonly={editing}
              className={editing ? "bg-muted" : undefined}
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Catálogo padrão (opcional)" htmlFor="area-catalog" warning={warnFor("defaultCatalog")}>
              <Input id="area-catalog" value={catalog} onChange={(e) => setCatalog(e.target.value)} placeholder="main" />
            </Field>
            <Field label="Schema padrão (opcional)" htmlFor="area-schema" warning={warnFor("defaultSchema")}>
              <Input id="area-schema" value={schema} onChange={(e) => setSchema(e.target.value)} placeholder="vendas" />
            </Field>
          </div>
          <details
            className="rounded-md border p-3"
            open={advancedOpen}
            onToggle={(e) => setAdvancedOpen((e.currentTarget as HTMLDetailsElement).open)}
          >
            <summary className="cursor-pointer text-sm font-medium">Opções avançadas</summary>
            <div className="mt-3 flex flex-col gap-4">
              <p className="text-xs text-muted-foreground">
                Deixe em branco para usar o mesmo workspace Databricks da plataforma.
              </p>
              <Field
                label="Workspace de teste"
                htmlFor="area-staging-host"
                hint="Onde o app roda para o negócio validar."
                error={stagingErr ?? fieldErr("stagingWorkspaceHost")}
                warning={warnFor("stagingWorkspaceHost")}
              >
                <Input
                  id="area-staging-host"
                  type="url"
                  inputMode="url"
                  value={stagingHost}
                  onChange={(e) => setStagingHost(e.target.value)}
                  placeholder="https://dbc-xxxx.cloud.databricks.com"
                />
              </Field>
              <Field
                label="Warehouse do ambiente de teste"
                htmlFor="area-staging-wh"
                hint="ID do SQL Warehouse no workspace de teste. Obrigatório se o workspace for diferente do da plataforma."
                error={stagingWhErr ?? fieldErr("stagingWarehouseId")}
                warning={warnFor("stagingWarehouseId")}
              >
                <Input id="area-staging-wh" value={stagingWh} onChange={(e) => setStagingWh(e.target.value)} placeholder="1a2b3c4d5e6f7a8b" />
              </Field>
              <Field
                label="Workspace oficial"
                htmlFor="area-prod-host"
                hint="Onde fica a versão aprovada para todos usarem."
                error={prodErr ?? fieldErr("prodWorkspaceHost")}
                warning={warnFor("prodWorkspaceHost")}
              >
                <Input
                  id="area-prod-host"
                  type="url"
                  inputMode="url"
                  value={prodHost}
                  onChange={(e) => setProdHost(e.target.value)}
                  placeholder="https://dbc-yyyy.cloud.databricks.com"
                />
              </Field>
              <Field
                label="Warehouse do ambiente oficial"
                htmlFor="area-prod-wh"
                hint="ID do SQL Warehouse no workspace oficial. Obrigatório se o workspace for diferente do da plataforma."
                error={prodWhErr ?? fieldErr("prodWarehouseId")}
                warning={warnFor("prodWarehouseId")}
              >
                <Input id="area-prod-wh" value={prodWh} onChange={(e) => setProdWh(e.target.value)} placeholder="9f8e7d6c5b4a3210" />
              </Field>
              <Field
                label="Time de revisão técnica (GitHub)"
                htmlFor="area-tech-team"
                hint="Quem revisa as versões antes de irem para teste. Obrigatório quando a organização do GitHub não tem um time padrão configurado."
                error={teamErr ?? fieldErr("techReviewTeam")}
                warning={warnFor("techReviewTeam")}
              >
                <Input
                  id="area-tech-team"
                  value={techTeam}
                  onChange={(e) => setTechTeam(e.target.value)}
                  placeholder="@minha-org/time-ti"
                />
              </Field>
            </div>
          </details>
          </fieldset>
          {mutation.error ? <Alert variant="error" title={errorMessage(mutation.error).title}>{errorMessage(mutation.error).detail}</Alert> : null}
          {patchError ? <Alert variant="error" title={patchError} /> : null}
          {editing && area && me.data?.isPlatformAdmin && !created ? <DeleteAreaZone area={area} onDeleted={() => setOpen(false)} /> : null}
          <DialogFooter>
            {created ? (
              <Button
                type="button"
                onClick={() => {
                  const id = created.id;
                  setOpen(false);
                  if (!editing) navigate(`/areas/${id}`);
                }}
              >
                {editing ? "Concluir" : "Ir para a área"}
              </Button>
            ) : (
              <>
                <Button type="button" variant="outline" onClick={() => setOpen(false)}>
                  Cancelar
                </Button>
                <Button type="submit" disabled={!valid || mutation.isPending || (editing && !hasChanges)}>
                  {mutation.isPending ? <Spinner /> : editing ? <Save /> : <Plus />} {editing ? "Salvar alterações" : "Criar área"}
                </Button>
              </>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
