import { buildTree, defaultExpanded, filterEntries, formatBytes } from "./fileTree";
import type { FileEntry } from "@/api/build";

const f = (path: string, changedInVersion: FileEntry["changedInVersion"] = null, prot = false): FileEntry => ({ path, size: 10, sha: path, changedInVersion, protected: prot });

test("monta árvore com pastas primeiro e conta alterações", () => {
  const root = buildTree([f("README.md"), f("client/src/App.tsx"), f("client/src/pages/Inicio.tsx", "modified"), f("app.yaml", null, true)]);
  expect(root.children.map((c) => c.name)).toEqual(["client", "app.yaml", "README.md"]);
  const client = root.children[0];
  expect(client.kind === "dir" && client.changed).toBe(1);
  expect(root.changed).toBe(1);
  expect([...defaultExpanded(root)]).toEqual(["client", "client/src", "client/src/pages"]);
});

test("filtra por texto e por alterados", () => {
  const all = [f("a/x.ts", "added"), f("a/y.ts"), f("b/z.sql")];
  expect(filterEntries(all, "sql", false).map((e) => e.path)).toEqual(["b/z.sql"]);
  expect(filterEntries(all, "", true).map((e) => e.path)).toEqual(["a/x.ts"]);
});

test("formata tamanhos em pt-BR", () => {
  expect(formatBytes(512)).toBe("512 B");
  expect(formatBytes(1536)).toBe("1,5 KB");
});
