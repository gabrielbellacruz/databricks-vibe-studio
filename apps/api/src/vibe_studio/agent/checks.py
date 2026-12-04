"""Validações rápidas do rascunho (ferramenta `run_checks` e `add_query`). Espelham as regras do AGENTS.md
e o `tests/unit/contrato.test.ts` do template, sem precisar de Node. Verificação profunda opcional
(`npm run typecheck && npm run test`) quando `VS_AGENT_NODE_MODULES` aponta para um node_modules do template.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp
from sqlglot.errors import SqlglotError

from vibe_studio.redaction import redact_text

log = logging.getLogger(__name__)

QUERY_DIR = "config/queries/"
TYPES_FILE = "shared/appkit-types/analytics.d.ts"
QUERY_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|GRANT|REVOKE|TRUNCATE|COPY|CALL|EXECUTE|USE|SET|"
    r"OPTIMIZE|VACUUM|REFRESH|MSCK|LOAD|PUT|REMOVE|RESTORE|CLONE|UNDROP)\b",
    re.IGNORECASE,
)
# D1 (desafio do QA): a allowlist de tabelas usa um parser (sqlglot, dialeto databricks), não regex.
# Funções: ALLOWLIST (nomes normalizados do sqlglot + funções do Databricks que ele não conhece). Qualquer outra
# — read_files, IDENTIFIER, http_request, ai_query, remote_query, secret, funções de tabela… — é recusada.
SQL_DIALECT = "databricks"
ALLOWED_FUNCTIONS = frozenset({
    # agregação
    "SUM", "COUNT", "AVG", "MIN", "MAX", "COUNT_IF", "ANY_VALUE", "APPROX_DISTINCT", "APPROX_QUANTILE", "ARG_MAX",
    "ARG_MIN", "ARRAY_AGG", "ARRAY_UNIQUE_AGG", "CORR", "FIRST", "LAST", "LOGICAL_AND", "LOGICAL_OR", "MEDIAN",
    "MODE", "QUANTILE", "STDDEV", "STDDEV_POP", "STDDEV_SAMP", "VARIANCE",
    # janela
    "ROW_NUMBER", "RANK", "DENSE_RANK", "PERCENT_RANK", "CUME_DIST", "NTILE", "LAG", "LEAD", "FIRST_VALUE",
    "LAST_VALUE",
    # condicionais e tipos
    "CASE", "IF", "COALESCE", "NULLIF", "NANVL", "GREATEST", "LEAST", "CAST", "TRY_CAST", "TYPEOF",
    # matemática
    "ABS", "CEIL", "FLOOR", "ROUND", "SQRT", "POWER", "EXP", "LN", "LOG", "SIGN", "RAND", "WIDTH_BUCKET",
    "SAFE_ADD", "SAFE_DIVIDE", "MOD",
    # datas
    "CURRENT_DATE", "CURRENT_TIMESTAMP", "CURRENT_TIMEZONE", "DATE_TRUNC", "TIMESTAMP_TRUNC", "DATEDIFF",
    "TIMESTAMPDIFF", "TS_OR_DS_ADD", "TS_OR_DS_TO_DATE", "ADD_MONTHS", "MONTHS_BETWEEN", "LAST_DAY", "EXTRACT",
    "YEAR", "QUARTER", "MONTH", "DAY", "HOUR", "MINUTE", "DAY_OF_WEEK", "WEEK_OF_YEAR", "DAYNAME", "MONTHNAME",
    "DATE_FROM_UNIX_DATE", "STR_TO_UNIX", "UNIX_TO_STR", "TIME_STR_TO_TIME", "TIME_TO_STR", "TO_CHAR",
    "TO_NUMBER",
    # texto
    "CONCAT", "CONCAT_WS", "LOWER", "UPPER", "TRIM", "SUBSTRING", "LEFT", "RIGHT", "LENGTH", "REPLACE",
    "REGEXP_REPLACE", "REGEXP_EXTRACT", "REGEXP_SPLIT", "PAD", "INITCAP", "STR_POSITION", "REPEAT", "REVERSE",
    "STARTS_WITH", "ENDS_WITH", "CONTAINS", "FORMAT", "ASCII", "CHR", "OVERLAY", "MD5", "SHA2", "HEX",
    "TO_BASE64",
    # arrays, structs e JSON (escalares; EXPLODE só em LATERAL VIEW/projeção)
    "ARRAY", "ARRAY_CONTAINS", "ARRAY_DISTINCT", "ARRAY_SIZE", "ARRAY_TO_STRING", "FLATTEN", "FILTER",
    "TRANSFORM", "REDUCE", "STRUCT", "VAR_MAP", "EXPLODE", "FROM_JSON", "JSON_EXTRACT_SCALAR", "JSON_FORMAT",
    "GENERATE_SERIES", "UUID",
    # funções do Databricks que o sqlglot não tipa (Anonymous), revisadas uma a uma
    "BIN", "BROUND", "BTRIM", "DATE_PART", "DIV0", "FORMAT_NUMBER", "ISNOTNULL", "ISNULL", "MAKE_DATE",
    "NULLIFZERO", "TIMESTAMP_MILLIS", "TRY_TO_NUMBER", "ZEROIFNULL",
})


def _strip_sql(sql: str) -> str:
    """Remove comentários e literais de string (para checagens léxicas)."""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"'(?:''|[^'])*'", "''", sql)
    sql = re.sub(r'"(?:""|[^"])*"', '""', sql)
    return sql


def _function_name(f: exp.Func) -> str:
    return (f.name if isinstance(f, exp.Anonymous) else f.sql_name()).upper()


def _parsed_problems(sql: str, allowed: set[str]) -> list[str]:
    """Checagem estrutural: um único SELECT/WITH, só tabelas da allowlist (nome completo), só funções permitidas.

    Em caso de dúvida, recusa: erro de parse, função de tabela, nome com 1–2 partes que não é CTE, função
    desconhecida. Nomes de 1–2 partes não são resolvidos contra um catálogo/schema padrão: o padrão de execução
    do warehouse do app pode não ser o da área, e a resolução errada seria um desvio da allowlist.
    """
    try:
        statements = [st for st in sqlglot.parse(sql, read=SQL_DIALECT) if st is not None]
    except SqlglotError as e:
        return [f"não consegui analisar a consulta ({str(e).splitlines()[0][:120]}); reescreva com SQL simples"]
    if len(statements) != 1:
        return ["use um único comando por arquivo"]
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        return ["a consulta deve ser um SELECT (ou WITH … SELECT)"]
    problems: list[str] = []
    ctes = {(c.alias_or_name or "").lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            fn = _function_name(t.this) if isinstance(t.this, exp.Func) else type(t.this).__name__
            problems.append(f"funções de tabela não são permitidas ({fn}); leia só as tabelas escolhidas para o app")
            continue
        parts = [p for p in (t.catalog, t.db, t.name) if p]
        if len(parts) == 1 and parts[0].lower() in ctes:
            continue  # referência a um CTE (WITH x AS …)
        name = ".".join(parts)
        if len(parts) != 3:
            problems.append(f"use o nome completo catálogo.schema.tabela em vez de {name}")
        elif name.lower() not in allowed:
            problems.append(f"a tabela {name} não está entre os dados escolhidos para o app")
    for fn in sorted({_function_name(f) for f in tree.find_all(exp.Func)} - ALLOWED_FUNCTIONS):
        problems.append(f"a função {fn.lower()} não é permitida nas consultas do app")
    return problems


def sql_problems(sql: str, allowed_tables: set[str] | None = None) -> list[str]:
    """Problemas de uma consulta: somente leitura, um comando, só tabelas escolhidas (nome completo) e só funções
    permitidas. `allowed_tables=None` só para análise sem projeto; o agente sempre passa o conjunto (vazio = nenhuma)."""
    problems: list[str] = []
    body = _strip_sql(sql).strip()
    if not body:
        return ["a consulta está vazia"]
    if not re.match(r"^(SELECT|WITH)\b", body, re.IGNORECASE):
        problems.append("a consulta deve começar com SELECT ou WITH")
    if ";" in body.rstrip().rstrip(";"):
        problems.append("use um único comando por arquivo (sem ';' no meio)")
    m = _FORBIDDEN_SQL.search(body)
    if m:
        problems.append(f"comando não permitido em consulta somente leitura: {m.group(1).upper()}")
    if problems:
        return problems
    allowed = {t.lower().replace("`", "") for t in (allowed_tables or set())}
    parsed = _parsed_problems(sql, allowed)
    if allowed_tables is None:  # sem projeto: só a estrutura (tabelas não são conferidas)
        parsed = [p for p in parsed if "não está entre os dados" not in p]
    return problems + parsed


def query_key(path: str) -> str | None:
    if not path.startswith(QUERY_DIR) or not path.endswith(".sql"):
        return None
    name = path[len(QUERY_DIR):-len(".sql")]
    return name.removesuffix(".obo")


def _type_keys(types_src: str) -> set[str]:
    return set(re.findall(r"^\s{2,}([a-z][a-z0-9_]*)\s*:\s*\{\s*$", types_src, re.MULTILINE)) - {
        "parameters", "result"}


def _relative_imports(path: str, src: str) -> list[str]:
    return re.findall(r"""(?:import|export)\s[^'"]*?from\s+['"](\.{1,2}/[^'"]+)['"]""", src) + \
        re.findall(r"""import\s+['"](\.{1,2}/[^'"]+)['"]""", src)


def _resolve_import(path: str, spec: str, files: set[str]) -> bool:
    base = Path(path).parent
    target = os.path.normpath(str(base / spec)).replace("\\", "/")
    if target.startswith(".."):
        return False
    candidates = [target] + [target + ext for ext in (".ts", ".tsx", ".js", ".jsx", ".css", ".json")] + \
        [f"{target}/index{ext}" for ext in (".ts", ".tsx", ".js")]
    if target.endswith(".js"):
        candidates += [target[:-3] + ".ts", target[:-3] + ".tsx"]
    return any(c in files for c in candidates)


def run_checks(files: dict[str, bytes], allowed_tables: set[str] | None = None,
               changed: set[str] | None = None) -> list[str]:
    """Lista de problemas (vazia = tudo certo). `changed` limita checagens caras aos arquivos alterados."""
    problems: list[str] = []
    paths = set(files)
    texts: dict[str, str] = {}
    for p, b in files.items():
        try:
            texts[p] = b.decode("utf-8")
        except UnicodeDecodeError:
            continue

    for p, t in texts.items():
        if changed is not None and p not in changed:
            continue
        if p.endswith(".json"):
            try:
                json.loads(t)
            except ValueError as e:
                problems.append(f"{p}: JSON inválido ({e})")
        elif p.endswith((".yml", ".yaml")):
            try:
                yaml.safe_load(t)
            except yaml.YAMLError as e:
                problems.append(f"{p}: YAML inválido ({str(e).splitlines()[0]})")
        if redact_text(t) != t:
            problems.append(f"{p}: parece conter um segredo (token/chave). Remova.")
        if p.startswith("client/src/") and re.search(r"https?://(?!localhost)[a-z0-9.-]+\.[a-z]{2,}", t,
                                                     re.IGNORECASE) and p.endswith((".ts", ".tsx", ".css", ".html")):
            problems.append(f"{p}: não use endereços externos (APIs, CDNs, scripts de terceiros)")
        if p.endswith((".ts", ".tsx")):
            for spec in _relative_imports(p, t):
                if not _resolve_import(p, spec, paths):
                    problems.append(f"{p}: import '{spec}' aponta para um arquivo que não existe")
            if re.search(r"\bas\s+unknown\s+as\b", t):
                problems.append(f"{p}: evite 'as unknown as'")

    query_keys: dict[str, str] = {}
    for p in sorted(paths):
        key = query_key(p)
        if key is None:
            continue
        if not p.endswith(".obo.sql"):
            problems.append(f"{p}: use o sufixo .obo.sql (consulta com a permissão de quem usa o app)")
        if not QUERY_NAME_RE.match(key):
            problems.append(f"{p}: nome da consulta deve ser snake_case")
        query_keys[key] = p
        if p in texts and (changed is None or p in changed):
            for prob in sql_problems(texts[p], allowed_tables):
                problems.append(f"{p}: {prob}")

    types_src = texts.get(TYPES_FILE)
    if query_keys:
        if types_src is None:
            problems.append(f"{TYPES_FILE} não existe: declare o tipo de cada consulta")
        else:
            declared = _type_keys(types_src)
            for key, p in query_keys.items():
                if key not in declared:
                    problems.append(f"{TYPES_FILE}: falta o tipo da consulta '{key}' ({p})")
            for key in sorted(declared - set(query_keys)):
                problems.append(f"{TYPES_FILE}: tipo '{key}' sem arquivo em config/queries (remova)")
    return problems


def deep_checks(files: dict[str, bytes], node_modules: Path, timeout: int = 240) -> list[str]:
    """Materializa a versão num diretório temporário com node_modules e roda typecheck + testes."""
    if not node_modules.is_dir() or shutil.which("npm") is None:
        return []
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vs-check-") as tmp:
        root = Path(tmp)
        for p, b in files.items():
            dest = root / p
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b)
        (root / "node_modules").symlink_to(node_modules.resolve(), target_is_directory=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DATABRICKS_", "VS_", "ANTHROPIC_",
                                                                          "GITHUB_", "PG"))}
        env["CI"] = "1"
        for name, cmd in (("typecheck", ["npm", "run", "-s", "typecheck"]),
                          ("testes", ["npm", "run", "-s", "test"])):
            try:
                r = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout,
                                   check=False)
            except subprocess.TimeoutExpired:
                problems.append(f"{name}: demorou demais")
                continue
            if r.returncode != 0:
                out = (r.stdout + "\n" + r.stderr).strip()
                tail = "\n".join(out.splitlines()[-25:])
                problems.append(f"{name} falhou:\n{redact_text(tail)}")
    return problems
