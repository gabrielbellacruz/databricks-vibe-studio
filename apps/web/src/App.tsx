import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, RouterProvider, type RouteObject } from "react-router-dom";
import { ApiError } from "./api/errors";
import { Layout } from "./app/Layout";
import { HomePage } from "./pages/HomePage";
import { AreaPage } from "./pages/AreaPage";
import { AreaMembersPage } from "./pages/AreaMembersPage";
import { NewProjectPage } from "./pages/NewProjectPage";
import { ProjectPage } from "./pages/ProjectPage";
import { NotFoundPage } from "./pages/NotFoundPage";

export const routes: RouteObject[] = [
  {
    element: <Layout />,
    children: [
      { path: "/", element: <HomePage /> },
      { path: "/areas/:areaId", element: <AreaPage /> },
      { path: "/areas/:areaId/novo-projeto", element: <NewProjectPage /> },
      { path: "/areas/:areaId/pessoas", element: <AreaMembersPage /> },
      { path: "/projetos/:projectId", element: <ProjectPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: true,
        retry: (count, err) => !(err instanceof ApiError && err.status < 500) && count < 2,
      },
      mutations: { retry: false },
    },
  });
}

const queryClient = makeQueryClient();
const router = createBrowserRouter(routes, { future: { v7_relativeSplatPath: true } });

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </QueryClientProvider>
  );
}
