---
name: criar-pagina
description: Criar uma nova página ou seção na interface do app (React + AppKit UI), com navegação e estados de carregamento, erro e vazio.
---

# Criar uma página

1. Crie `client/src/pages/<NomeDaPagina>.tsx` exportando **um componente com nome**
   (`export function Vendas() { ... }`). Nada de `export default` em páginas.
2. Registre a rota e o link em `client/src/App.tsx`:
   ```tsx
   import { Vendas } from './pages/Vendas';
   // em children:
   { path: '/vendas', element: <Vendas /> },
   // no <nav>:
   <NavLink to="/vendas" className={classeLink}>Vendas</NavLink>
   ```
3. Estrutura recomendada da página:
   ```tsx
   <div className="mx-auto w-full max-w-6xl space-y-6">
     <div>
       <h2 className="text-2xl font-bold text-foreground">Título em português</h2>
       <p className="text-sm text-muted-foreground">Uma frase dizendo para que serve.</p>
     </div>
     {/* filtros → indicadores → gráficos → tabela */}
   </div>
   ```
4. Todo dado carregado precisa dos três estados:
   - **carregando**: `<Skeleton />` (ou o componente já trata, como os gráficos AppKit);
   - **erro**: `<div role="alert" className="rounded-md bg-destructive/10 p-3 text-sm text-destructive">`;
   - **vazio**: mensagem amigável ("Nenhum resultado para o período escolhido").
5. Use componentes de `@databricks/appkit-ui/react` (`Card`, `Button`, `Select`, `Tabs`, `Table`,
   `Badge`, `Skeleton`, `Alert`...). Ícones de `lucide-react`. Antes de usar um componente novo,
   confira a assinatura com `npx @databricks/appkit docs "<Nome>"`.
6. Layout responsivo: `grid grid-cols-1 md:grid-cols-3 gap-4`; nunca larguras fixas em pixels.
7. Acessibilidade: todo campo tem `<Label htmlFor>`; botões só com ícone têm texto `sr-only`.
