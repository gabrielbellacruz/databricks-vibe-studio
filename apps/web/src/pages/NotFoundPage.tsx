import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/misc";

export function NotFoundPage() {
  return (
    <EmptyState
      title="Página não encontrada"
      description="O endereço pode ter mudado ou o projeto foi arquivado."
      action={
        <Button asChild>
          <Link to="/">Voltar ao início</Link>
        </Button>
      }
    />
  );
}
