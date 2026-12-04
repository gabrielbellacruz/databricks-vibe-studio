import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Info, Save, Trash2, Undo2, UserPlus, Users } from "lucide-react";
import { useArea, useAreaMembers, useMe, useReplaceMembers, type AreaMember } from "@/api/hooks";
import { ApiError, errorMessage } from "@/api/errors";
import type { Role } from "@/api/types";
import { Breadcrumbs } from "@/components/Breadcrumbs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Field } from "@/components/ui/label";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

export const ROLES: { id: Role; label: string; help: string }[] = [
  { id: "maker", label: "Cria apps", help: "Conversa com o assistente, escolhe os dados e envia versões para revisão." },
  { id: "tech_reviewer", label: "Revisa (tecnologia)", help: "Acompanha os detalhes técnicos; a revisão do código é feita no GitHub." },
  { id: "business_approver", label: "Aprova (negócio)", help: "Valida a versão no ambiente de teste e aprova a publicação oficial." },
  { id: "admin", label: "Administra", help: "Gerencia as pessoas e as configurações da área; pode aprovar como exceção, com justificativa." },
];

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type Row = AreaMember & { key: string };

/** Erros de 422 do PUT: `items.N.email`/`body.items.N.roles` → linha N; `items` → geral. */
export function mapMemberErrors(err: unknown): { general?: string; rows: Record<number, string> } {
  const out: { general?: string; rows: Record<number, string> } = { rows: {} };
  if (!(err instanceof ApiError)) return out;
  for (const e of err.problem?.errors ?? []) {
    const m = /(?:^|\.)items\.(\d+)(?:\.|$)/.exec(e.field ?? "");
    // Mensagens de validação genéricas do backend podem vir em inglês: para e-mail usamos texto próprio.
    if (m) out.rows[Number(m[1])] = /\.email$/.test(e.field ?? "") ? "E-mail inválido." : (e.message ?? "Verifique esta pessoa.");
    else out.general = e.message ?? err.detail ?? err.message;
  }
  if (!out.general && !Object.keys(out.rows).length) out.general = err.detail ?? err.message;
  return out;
}

export function validateMembers(rows: Pick<AreaMember, "email" | "roles">[]): { general?: string; rows: Record<number, string> } {
  const out: { general?: string; rows: Record<number, string> } = { rows: {} };
  const seen = new Map<string, number>();
  rows.forEach((r, i) => {
    const email = r.email.trim().toLowerCase();
    if (!EMAIL_RE.test(email)) out.rows[i] = "E-mail inválido.";
    else if (seen.has(email)) out.rows[i] = "Esta pessoa já está na lista.";
    else if (!r.roles.length) out.rows[i] = "Marque pelo menos um papel.";
    seen.set(email, i);
  });
  if (!rows.some((r) => r.roles.includes("admin"))) out.general = "A área precisa de pelo menos uma pessoa que administra.";
  return out;
}

let keySeq = 0;
const withKey = (m: AreaMember): Row => ({ ...m, key: `m${++keySeq}` });

export function AreaMembersPage() {
  const { areaId = "" } = useParams();
  const area = useArea(areaId);
  const me = useMe();
  const isAdmin = !!area.data?.myRoles?.includes("admin");
  const members = useAreaMembers(areaId, isAdmin);
  const save = useReplaceMembers(areaId);

  const [rows, setRows] = useState<Row[]>([]);
  useEffect(() => {
    if (members.data) setRows(members.data.map(withKey));
  }, [members.data]);

  const original = useMemo(() => JSON.stringify((members.data ?? []).map(norm)), [members.data]);
  const dirty = JSON.stringify(rows.map(norm)) !== original;
  const local = validateMembers(rows);
  const server = mapMemberErrors(save.error);
  const myEmail = me.data?.email?.toLowerCase();
  const removingMyAdmin =
    !!myEmail &&
    !!members.data?.find((m) => m.email.toLowerCase() === myEmail)?.roles.includes("admin") &&
    !rows.find((r) => r.email.toLowerCase() === myEmail)?.roles.includes("admin");

  if (area.error) return <Alert variant="error" title={errorMessage(area.error).title} />;

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <div>
        <Breadcrumbs
          items={[{ label: "Início", to: "/" }, { label: area.data?.name ?? "Área", to: `/areas/${areaId}` }, { label: "Pessoas da área" }]}
        />
        <h1 className="flex items-center gap-2 text-2xl font-semibold">
          <Users className="h-6 w-6 text-muted-foreground" aria-hidden /> Pessoas da área
        </h1>
        <p className="mt-1 text-muted-foreground">
          Defina quem cria apps, quem revisa pela tecnologia e quem aprova pelo negócio em {area.data?.name ?? "esta área"}.
        </p>
      </div>

      {area.isLoading ? (
        <Skeleton className="h-40" />
      ) : !isAdmin ? (
        <Alert title="Somente quem administra a área pode gerenciar as pessoas">
          Peça a uma pessoa administradora da área para incluir ou mudar papéis.{" "}
          <Link className="text-primary underline" to={`/areas/${areaId}`}>
            Voltar para a área
          </Link>
        </Alert>
      ) : (
        <>
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">O que cada papel faz</CardTitle>
              <CardDescription className="flex items-start gap-1.5">
                <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                Para ir ao ar, a versão precisa ser aprovada por alguém do negócio diferente de quem a enviou para revisão.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="grid gap-2 text-sm sm:grid-cols-2">
                {ROLES.map((r) => (
                  <div key={r.id}>
                    <dt className="font-medium">{r.label}</dt>
                    <dd className="text-muted-foreground">{r.help}</dd>
                  </div>
                ))}
              </dl>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Pessoas ({rows.length})</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {members.isLoading ? (
                <Skeleton className="h-32" />
              ) : members.error ? (
                <Alert variant="error" title={errorMessage(members.error).title} />
              ) : rows.length === 0 ? (
                <EmptyState title="Ninguém na área ainda" description="Adicione as pessoas pelo e-mail abaixo." />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <caption className="sr-only">Pessoas e papéis da área</caption>
                    <thead>
                      <tr className="border-b text-left text-xs text-muted-foreground">
                        <th scope="col" className="py-2 pr-3 font-medium">
                          Pessoa
                        </th>
                        {ROLES.map((r) => (
                          <th key={r.id} scope="col" className="px-2 py-2 text-center font-medium">
                            {r.label}
                          </th>
                        ))}
                        <th scope="col" className="py-2 pl-2">
                          <span className="sr-only">Remover</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r, i) => {
                        const err = local.rows[i] ?? server.rows[i];
                        const mine = r.email.toLowerCase() === myEmail;
                        return (
                          <tr key={r.key} className={cn("border-b last:border-0", err && "bg-destructive/5")} data-testid={`member-${r.email}`}>
                            <td className="py-2 pr-3">
                              <p className="font-medium">
                                {r.displayName || r.email}
                                {mine ? <Badge variant="outline" className="ml-2">você</Badge> : null}
                              </p>
                              {r.displayName ? <p className="text-xs text-muted-foreground">{r.email}</p> : null}
                              {err ? (
                                <p className="text-xs text-destructive" role="alert">
                                  {err}
                                </p>
                              ) : null}
                            </td>
                            {ROLES.map((role) => (
                              <td key={role.id} className="px-2 py-2 text-center">
                                <input
                                  type="checkbox"
                                  className="h-4 w-4 accent-[hsl(var(--primary))]"
                                  aria-label={`${role.label}: ${r.email}`}
                                  checked={r.roles.includes(role.id)}
                                  onChange={(e) =>
                                    setRows((rs) =>
                                      rs.map((x) =>
                                        x.key === r.key
                                          ? { ...x, roles: e.target.checked ? [...x.roles, role.id] : x.roles.filter((y) => y !== role.id) }
                                          : x,
                                      ),
                                    )
                                  }
                                />
                              </td>
                            ))}
                            <td className="py-2 pl-2 text-right">
                              <Button
                                size="icon"
                                variant="ghost"
                                aria-label={`Remover ${r.email} da área`}
                                onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}
                              >
                                <Trash2 />
                              </Button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              <AddMember
                existing={rows.map((r) => r.email.toLowerCase())}
                onAdd={(m) => setRows((rs) => [...rs, withKey(m)])}
              />

              {local.general ? <Alert variant="error" title={local.general} /> : null}
              {!local.general && server.general ? <Alert variant="error" title={server.general} /> : null}
              {removingMyAdmin ? (
                <Alert title="Você vai deixar de administrar esta área">
                  Depois de salvar, você não poderá mais gerenciar as pessoas daqui.
                </Alert>
              ) : null}
              {save.isSuccess && !dirty ? <Alert title="Pessoas atualizadas">Os novos papéis já valem para os projetos da área.</Alert> : null}

              <div className="flex items-center justify-end gap-2">
                {dirty ? (
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setRows((members.data ?? []).map(withKey));
                      save.reset();
                    }}
                  >
                    <Undo2 /> Desfazer
                  </Button>
                ) : null}
                <Button
                  disabled={!dirty || save.isPending || !!local.general || Object.keys(local.rows).length > 0}
                  onClick={() =>
                    save.mutate(
                      rows.map((r) => ({
                        email: r.email.trim().toLowerCase(),
                        roles: r.roles,
                        ...(r.displayName ? { displayName: r.displayName } : {}),
                      })),
                    )
                  }
                >
                  {save.isPending ? <Spinner /> : <Save />} Salvar alterações
                </Button>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

function norm(m: AreaMember) {
  return { e: m.email.trim().toLowerCase(), r: [...m.roles].sort(), n: m.displayName ?? "" };
}

function AddMember({ existing, onAdd }: { existing: string[]; onAdd: (m: AreaMember) => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [roles, setRoles] = useState<Role[]>(["maker"]);
  const [touched, setTouched] = useState(false);
  const e = email.trim().toLowerCase();
  const error = !e
    ? undefined
    : !EMAIL_RE.test(e)
      ? "Informe um e-mail válido."
      : existing.includes(e)
        ? "Esta pessoa já está na lista."
        : !roles.length
          ? "Marque pelo menos um papel."
          : undefined;
  return (
    <form
      className="rounded-md border border-dashed p-3"
      aria-label="Adicionar pessoa"
      onSubmit={(ev) => {
        ev.preventDefault();
        setTouched(true);
        if (!e || error) return;
        onAdd({ email: e, roles, ...(name.trim() ? { displayName: name.trim() } : {}) });
        setEmail("");
        setName("");
        setRoles(["maker"]);
        setTouched(false);
      }}
      noValidate
    >
      <p className="mb-2 flex items-center gap-1.5 text-sm font-medium">
        <UserPlus className="h-4 w-4" aria-hidden /> Adicionar pessoa
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="E-mail" htmlFor="new-member-email" error={touched || e ? error : undefined}>
          <Input id="new-member-email" type="email" value={email} onChange={(ev) => setEmail(ev.target.value)} placeholder="nome@empresa.com" />
        </Field>
        <Field label="Nome (opcional)" htmlFor="new-member-name">
          <Input id="new-member-name" value={name} onChange={(ev) => setName(ev.target.value)} />
        </Field>
      </div>
      <fieldset className="mt-3">
        <legend className="mb-1 text-xs text-muted-foreground">Papéis</legend>
        <div className="flex flex-wrap gap-3">
          {ROLES.map((r) => (
            <label key={r.id} className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                className="h-4 w-4 accent-[hsl(var(--primary))]"
                checked={roles.includes(r.id)}
                onChange={(ev) => setRoles((rs) => (ev.target.checked ? [...rs, r.id] : rs.filter((x) => x !== r.id)))}
              />
              {r.label}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="mt-3 flex justify-end">
        <Button type="submit" variant="outline" size="sm" disabled={!e || !!error}>
          <UserPlus /> Adicionar à lista
        </Button>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">As mudanças só valem depois de “Salvar alterações”.</p>
    </form>
  );
}
