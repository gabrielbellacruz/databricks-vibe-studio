import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Trash2 } from "lucide-react";
import { useDeleteArea } from "@/api/hooks";
import { ApiError, errorMessage } from "@/api/errors";
import type { Area } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Alert, Spinner } from "@/components/ui/misc";

/** Zona de perigo: excluir a área (admin da plataforma), confirmando com o identificador. */
export function DeleteAreaZone({ area, onDeleted }: { area: Area; onDeleted?: () => void }) {
  const [confirm, setConfirm] = useState("");
  const del = useDeleteArea(area.id);
  const navigate = useNavigate();
  const matches = confirm.trim() === area.slug;
  const notEmpty = del.error instanceof ApiError && del.error.code === "area_not_empty";
  return (
    <details className="rounded-md border border-destructive/40 p-3">
      <summary className="cursor-pointer text-sm font-medium text-destructive">Zona de perigo</summary>
      <div className="mt-3 flex flex-col gap-3">
        <p className="text-sm">
          Excluir a área remove as configurações e a lista de pessoas. Só é possível quando não há projetos ativos nela (arquive-os antes).
          Repositórios e apps já publicados não são apagados.
        </p>
        <Field label={`Para confirmar, digite o identificador da área: ${area.slug}`} htmlFor="delete-area-confirm">
          <Input id="delete-area-confirm" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
        </Field>
        {del.error ? (
          <Alert variant="error" title={notEmpty ? "A área ainda tem projetos ativos" : errorMessage(del.error).title}>
            {notEmpty ? "Arquive os projetos da área e tente de novo." : errorMessage(del.error).detail}
          </Alert>
        ) : null}
        <div className="flex justify-end">
          <Button
            type="button"
            variant="destructive"
            disabled={!matches || del.isPending}
            onClick={() =>
              del.mutate(undefined, {
                onSuccess: () => {
                  onDeleted?.();
                  navigate("/");
                },
              })
            }
          >
            {del.isPending ? <Spinner /> : <Trash2 />} Excluir área
          </Button>
        </div>
      </div>
    </details>
  );
}
