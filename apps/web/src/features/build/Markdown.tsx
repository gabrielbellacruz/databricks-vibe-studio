import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { cn } from "@/lib/utils";

// Definidos uma única vez, fora do render: se fossem recriados a cada renderização, o React trataria
// cada componente como um tipo novo e remontaria o conteúdo da mensagem (DOM substituído, perda de
// seleção/foco e testes instáveis que encontram um elemento que logo depois sai do documento).
const REMARK_PLUGINS = [remarkGfm];
const COMPONENTS: Components = {
  a: ({ node: _n, ...props }) => <a {...props} target="_blank" rel="noreferrer noopener" className="text-primary underline" />,
  code: ({ node: _n, className: c, children: ch, ...props }) => (
    <code className={cn("rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]", c)} {...props}>
      {ch}
    </code>
  ),
  pre: ({ node: _n, ...props }) => (
    <pre className="my-2 overflow-x-auto rounded-md bg-navy p-3 text-xs text-white [&_code]:bg-transparent [&_code]:p-0" {...props} />
  ),
  ul: ({ node: _n, ...props }) => <ul className="my-1 list-disc pl-5" {...props} />,
  ol: ({ node: _n, ...props }) => <ol className="my-1 list-decimal pl-5" {...props} />,
  p: ({ node: _n, ...props }) => <p className="my-1 first:mt-0 last:mb-0" {...props} />,
  table: ({ node: _n, ...props }) => (
    <div className="my-2 overflow-x-auto">
      <table
        className="w-full border-collapse text-xs [&_td]:border [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:bg-muted [&_th]:px-2 [&_th]:py-1"
        {...props}
      />
    </div>
  ),
};

/**
 * Markdown das mensagens. react-markdown não renderiza HTML bruto (sem rehype-raw), então o conteúdo
 * do modelo não injeta HTML/script. Links abrem em nova aba sem referrer.
 */
export const Markdown = memo(function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("prose-chat text-sm leading-relaxed", className)}>
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
        {children}
      </ReactMarkdown>
    </div>
  );
});
