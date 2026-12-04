import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Check, Sparkles } from "lucide-react";
import { useArea, useCreateProject, useTemplates } from "@/api/hooks";
import { ApiError, errorMessage } from "@/api/errors";
import type { Template } from "@/api/types";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field } from "@/components/ui/label";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Alert, Skeleton, Spinner } from "@/components/ui/misc";
import { cn, slugify } from "@/lib/utils";

const SLUG_RE = /^[a-z][a-z0-9-]{1,19}$/;

type OptionValue = string | boolean;

function defaultOptions(t?: Template): Record<string, OptionValue> {
  const out: Record<string, OptionValue> = {};
  for (const o of t?.options ?? []) {
    if (o.default !== undefined && o.default !== null) out[o.key] = o.default as OptionValue;
    else if (o.type === "select" && o.choices?.length) out[o.key] = o.choices[0].value;
    else if (o.type === "boolean") out[o.key] = false;
  }
  return out;
}

export function NewProjectPage() {
  const { areaId = "" } = useParams();
  const navigate = useNavigate();
  const area = useArea(areaId);
  const templates = useTemplates();
  const create = useCreateProject();

  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [description, setDescription] = useState("");
  const [templateId, setTemplateId] = useState<string>("");
  const [options, setOptions] = useState<Record<string, OptionValue>>({});
  // "" = usar o padrão da instalação (VS_DEFAULT_REPO_VISIBILITY); só enviamos se a pessoa escolher.
  const [visibility, setVisibility] = useState<"" | "private" | "internal" | "public">("");
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const template = useMemo(() => templates.data?.find((t) => t.id === templateId), [templates.data, templateId]);
  useEffect(() => {
    if (!templateId && templates.data?.length) {
      setTemplateId(templates.data[0].id);
      setOptions(defaultOptions(templates.data[0]));
    }
  }, [templates.data, templateId]);

  const effectiveSlug = slugTouched ? slug : slugify(name);
  const slugError = effectiveSlug && !SLUG_RE.test(effectiveSlug) ? "Use de 2 a 20 letras minúsculas, números ou hífen, começando com letra." : undefined;
  const valid = name.trim().length >= 2 && SLUG_RE.test(effectiveSlug) && !!templateId;
  const apiFieldErr = (f: string) =>
    create.error instanceof ApiError ? create.error.problem?.errors?.find((e) => e.field === f)?.message : undefined;

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!valid) return;
    create.mutate(
      {
        areaId,
        name: name.trim(),
        slug: effectiveSlug,
        templateId,
        options,
        ...(visibility ? { repoVisibility: visibility } : {}),
        ...(description.trim() ? { description: description.trim() } : {}),
      },
      {
        onSuccess: (res) => navigate(`/projetos/${res.project.id}`),
        onError: (err) => {
          // 422 em campo das opções avançadas (ex.: plano Free não permite repositório privado) → abre a seção.
          const fields = err instanceof ApiError ? (err.problem?.errors ?? []).map((e) => e.field) : [];
          if (fields.includes("repoVisibility") || fields.includes("slug")) setAdvancedOpen(true);
        },
      },
    );
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <div>
        <Breadcrumbs
          items={[{ label: "Início", to: "/" }, { label: area.data?.name ?? "Área", to: `/areas/${areaId}` }, { label: "Novo projeto" }]}
        />
        <h1 className="text-2xl font-semibold">Novo projeto</h1>
        <p className="mt-1 text-muted-foreground">
          Conte qual app você quer. Nós criamos o espaço do projeto com o modelo padrão da empresa — com testes, revisão e
          publicação automática já configurados.
        </p>
      </div>

      <form onSubmit={submit} className="flex flex-col gap-6" noValidate>
        <Card>
          <CardHeader>
            <CardTitle>1. Sobre o app</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <Field label="Nome do app" htmlFor="prj-name" error={apiFieldErr("name")}>
              <Input id="prj-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Ex.: Painel de Vendas" maxLength={80} autoFocus />
            </Field>
            <Field
              label="Qual é a ideia?"
              htmlFor="prj-desc"
              hint="Isso vira a primeira mensagem para o assistente. Você pode detalhar depois no chat."
              error={apiFieldErr("description")}
            >
              <Textarea
                id="prj-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={2000}
                placeholder="Ex.: Quero ver as vendas do mês por região, comparar com a meta e filtrar por produto."
              />
            </Field>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>2. Modelo e preferências</CardTitle>
            <CardDescription>O modelo define a base do app. As preferências podem ser ajustadas pela tecnologia depois.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {templates.isLoading ? (
              <Skeleton className="h-20" />
            ) : templates.error ? (
              <Alert variant="error" title={errorMessage(templates.error).title} />
            ) : (
              <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Modelo do app">
                {templates.data?.map((t) => (
                  <button
                    type="button"
                    role="radio"
                    aria-checked={t.id === templateId}
                    key={t.id}
                    onClick={() => {
                      setTemplateId(t.id);
                      setOptions(defaultOptions(t));
                    }}
                    className={cn(
                      "relative flex flex-col gap-1 rounded-lg border p-4 text-left transition-colors hover:bg-muted/50",
                      t.id === templateId && "border-primary ring-2 ring-primary/20",
                    )}
                  >
                    {t.id === templateId ? <Check className="absolute right-3 top-3 h-4 w-4 text-primary" aria-hidden /> : null}
                    <span className="font-medium">{t.name}</span>
                    {t.description ? <span className="text-sm text-muted-foreground">{t.description}</span> : null}
                  </button>
                ))}
              </div>
            )}
            {template?.options.map((o) => (
              <Field key={o.key} label={o.label} htmlFor={`opt-${o.key}`}>
                {o.type === "select" ? (
                  <Select
                    id={`opt-${o.key}`}
                    value={String(options[o.key] ?? "")}
                    onChange={(e) => setOptions((s) => ({ ...s, [o.key]: e.target.value }))}
                  >
                    {o.choices?.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </Select>
                ) : o.type === "boolean" ? (
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      id={`opt-${o.key}`}
                      type="checkbox"
                      className="h-4 w-4 accent-[hsl(var(--primary))]"
                      checked={Boolean(options[o.key])}
                      onChange={(e) => setOptions((s) => ({ ...s, [o.key]: e.target.checked }))}
                    />
                    Sim
                  </label>
                ) : (
                  <Input id={`opt-${o.key}`} value={String(options[o.key] ?? "")} onChange={(e) => setOptions((s) => ({ ...s, [o.key]: e.target.value }))} />
                )}
              </Field>
            ))}

            <details
              className="rounded-md border p-3"
              open={advancedOpen}
              onToggle={(e) => setAdvancedOpen((e.currentTarget as HTMLDetailsElement).open)}
            >
              <summary className="cursor-pointer text-sm font-medium">Opções avançadas</summary>
              <div className="mt-3 flex flex-col gap-4">
                <Field
                  label="Identificador do projeto"
                  htmlFor="prj-slug"
                  hint={`Usado no nome do repositório e dos apps (${effectiveSlug || "meu-app"}-dev, ${effectiveSlug || "meu-app"}-stg, ${effectiveSlug || "meu-app"}).`}
                  error={slugError ?? apiFieldErr("slug")}
                >
                  <Input
                    id="prj-slug"
                    value={effectiveSlug}
                    maxLength={20}
                    onChange={(e) => {
                      setSlugTouched(true);
                      setSlug(e.target.value);
                    }}
                  />
                </Field>
                <Field
                  label="Visibilidade do repositório"
                  htmlFor="prj-vis"
                  hint="Repositórios privados exigem GitHub Team ou Enterprise na organização da área."
                  error={apiFieldErr("repoVisibility")}
                >
                  <Select id="prj-vis" value={visibility} onChange={(e) => setVisibility(e.target.value as typeof visibility)}>
                    <option value="">Padrão da empresa</option>
                    <option value="private">Privado</option>
                    <option value="internal">Interno da organização</option>
                    <option value="public">Público (código visível; sem dados nem senhas)</option>
                  </Select>
                </Field>
              </div>
            </details>
          </CardContent>
        </Card>

        {create.error ? <Alert variant="error" title={errorMessage(create.error).title}>{errorMessage(create.error).detail}</Alert> : null}

        <div className="flex items-center justify-end gap-2">
          <Button type="button" variant="outline" onClick={() => navigate(`/areas/${areaId}`)}>
            Cancelar
          </Button>
          <Button type="submit" size="lg" disabled={!valid || create.isPending}>
            {create.isPending ? <Spinner /> : <Sparkles />} Criar projeto
          </Button>
        </div>
      </form>
    </div>
  );
}
