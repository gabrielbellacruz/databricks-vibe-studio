import { Link, NavLink, Outlet } from "react-router-dom";
import { FlaskConical, RotateCcw, Sparkles } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useMe } from "@/api/hooks";
import { isMock } from "@/api/client";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function Layout() {
  const me = useMe();
  const qc = useQueryClient();
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 bg-navy text-white shadow">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-4 sm:px-6">
          <Link to="/" className="flex items-center gap-2 font-semibold">
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-primary">
              <Sparkles className="h-4 w-4" aria-hidden />
            </span>
            <span>
              Vibe Studio <span className="font-normal text-white/60">· Databricks</span>
            </span>
          </Link>
          <nav className="flex items-center gap-1 text-sm">
            <NavLink
              to="/"
              end
              className={({ isActive }) => cn("rounded-md px-3 py-1.5 hover:bg-white/10", isActive && "bg-white/15")}
            >
              Início
            </NavLink>
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            {isMock ? (
              <span className="flex items-center gap-2">
                <span className="flex items-center gap-1 rounded-full bg-warning/90 px-2 py-0.5 text-xs font-medium text-white">
                  <FlaskConical className="h-3 w-3" aria-hidden /> Modo demonstração
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 text-white hover:bg-white/10"
                  title="Volta os dados de demonstração ao início"
                  onClick={async () => {
                    const { resetMock } = await import("@/mocks/server");
                    resetMock();
                    await qc.resetQueries();
                    window.location.assign("/");
                  }}
                >
                  <RotateCcw /> Recomeçar
                </Button>
              </span>
            ) : null}
            {me.data ? (
              <span className="flex items-center gap-2" title={me.data.email}>
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/15 text-xs font-semibold">
                  {initials(me.data.displayName || me.data.email)}
                </span>
                <span className="hidden sm:inline">{me.data.displayName}</span>
              </span>
            ) : null}
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        <Outlet />
      </main>
    </div>
  );
}

function initials(s: string) {
  return s
    .replace(/\(.*\)/, "")
    .split(/[\s.@]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}
