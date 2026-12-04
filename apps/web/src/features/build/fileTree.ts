import type { FileEntry } from "@/api/build";

export interface TreeDir {
  kind: "dir";
  name: string;
  path: string;
  children: TreeNode[];
  /** Quantos arquivos abaixo mudaram nesta versão. */
  changed: number;
}
export interface TreeFile {
  kind: "file";
  name: string;
  path: string;
  entry: FileEntry;
}
export type TreeNode = TreeDir | TreeFile;

/** Monta a árvore (pastas primeiro, ordem alfabética) a partir da lista plana do contrato. */
export function buildTree(entries: FileEntry[]): TreeDir {
  const root: TreeDir = { kind: "dir", name: "", path: "", children: [], changed: 0 };
  for (const entry of entries) {
    const parts = entry.path.split("/").filter(Boolean);
    let dir = root;
    for (let i = 0; i < parts.length - 1; i++) {
      const path = parts.slice(0, i + 1).join("/");
      let next = dir.children.find((c): c is TreeDir => c.kind === "dir" && c.name === parts[i]);
      if (!next) {
        next = { kind: "dir", name: parts[i], path, children: [], changed: 0 };
        dir.children.push(next);
      }
      if (entry.changedInVersion) next.changed += 1;
      dir = next;
    }
    dir.children.push({ kind: "file", name: parts[parts.length - 1], path: entry.path, entry });
    if (entry.changedInVersion) root.changed += 1;
  }
  sortTree(root);
  return root;
}

function sortTree(d: TreeDir) {
  d.children.sort((a, b) => (a.kind !== b.kind ? (a.kind === "dir" ? -1 : 1) : a.name.localeCompare(b.name)));
  for (const c of d.children) if (c.kind === "dir") sortTree(c);
}

/** Filtra por texto e/ou só alterados, mantendo as pastas que levam aos arquivos. */
export function filterEntries(entries: FileEntry[], query: string, onlyChanged: boolean): FileEntry[] {
  const q = query.trim().toLowerCase();
  return entries.filter((e) => (!onlyChanged || !!e.changedInVersion) && (!q || e.path.toLowerCase().includes(q)));
}

/** Pastas abertas por padrão: as que contêm arquivos alterados, ou as principais do app. */
export function defaultExpanded(root: TreeDir): Set<string> {
  const open = new Set<string>();
  const walk = (d: TreeDir) => {
    for (const c of d.children) {
      if (c.kind === "dir" && c.changed > 0) {
        open.add(c.path);
        walk(c);
      }
    }
  };
  walk(root);
  if (open.size === 0) for (const p of ["client", "client/src", "config", "config/queries"]) open.add(p);
  return open;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1).replace(".", ",")} KB`;
  return `${(n / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
}
