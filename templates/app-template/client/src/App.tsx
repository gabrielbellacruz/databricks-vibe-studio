import { createBrowserRouter, NavLink, Outlet, RouterProvider } from 'react-router';
import { Inicio } from './pages/Inicio';

/** Nome exibido no topo do app. O Vibe Studio ajusta este valor ao criar o projeto. */
export const NOME_DO_APP = 'Meu App';

const classeLink = ({ isActive }: { isActive: boolean }) =>
  `rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
    isActive ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground'
  }`;

function Layout() {
  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="flex items-center gap-4 border-b px-4 py-3 md:px-6">
        <h1 className="text-lg font-semibold text-foreground">{NOME_DO_APP}</h1>
        <nav className="flex gap-1" aria-label="Navegação principal">
          <NavLink to="/" end className={classeLink}>
            Início
          </NavLink>
        </nav>
      </header>
      <main className="flex-1 p-4 md:p-6">
        <Outlet />
      </main>
    </div>
  );
}

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [{ path: '/', element: <Inicio /> }],
  },
]);

export default function App() {
  return <RouterProvider router={router} />;
}
