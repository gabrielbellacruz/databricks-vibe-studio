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
THEME_FILE = "client/src/theme.css"
DARK_SELECTOR = ":root:not(.light)"
THEME_DARK_PROBLEM = (f"{THEME_FILE}: o mapeamento das cores (--primary: var(--brand-primary) …) não vale no modo "
                      "escuro: o AppKit usa ':root:not(.light)' e vence ':root'. Use o seletor "
                      "':root, :root:not(.light), .dark' no bloco de mapeamento.")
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


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", css, flags=re.DOTALL)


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


_QUERY_BLOCK = re.compile(r"^\s{2,}([a-z][a-z0-9_]*)\s*:\s*\{\s*$(.*?)^\s*\};", re.MULTILINE | re.DOTALL)
_RESULT_COL = re.compile(r"@sqlType\s+(\w+)\s*\*/\s*([A-Za-z_][A-Za-z0-9_]*)\s*:")
_CHART_TAG = re.compile(r"<(LineChart|AreaChart|BarChart|ScatterChart)\b((?:=>|[^>])*?)/?>", re.DOTALL)  # '=>' não fecha a tag
TIME_SQL_TYPES = {"DATE", "TIMESTAMP", "TIMESTAMP_NTZ"}


def _result_types(types_src: str) -> dict[str, dict[str, str]]:
    """Por consulta: coluna do resultado → tipo SQL (dos comentários @sqlType gerados pelo AppKit)."""
    out: dict[str, dict[str, str]] = {}
    for m in _QUERY_BLOCK.finditer(types_src):
        body = m.group(2)
        result = body[body.find("result"):] if "result" in body else ""
        out[m.group(1)] = {col: typ.upper() for typ, col in _RESULT_COL.findall(result)}
    return out


def chart_problems(path: str, src: str, types: dict[str, dict[str, str]]) -> list[str]:
    """Gráfico no tempo com eixo X de texto: a consulta tem coluna de data, mas o xKey é a data formatada (STRING).

    O AppKit vê a coluna DATE/TIMESTAMP, usa eixo de tempo e não consegue posicionar o texto ('dd/MM/yyyy'): o
    gráfico fica sem linha e sem marcas no eixo (bug do gráfico 'Corridas por dia').
    """
    problems = []
    for tag, attrs in _CHART_TAG.findall(src):
        qkind, qval = _jsx_string_attr(attrs, "queryKey", src)
        xkind, xval = _jsx_string_attr(attrs, "xKey", src)
        if qkind is None or xkind is None:
            continue
        if "unresolved" in (qkind, xkind):
            if qkind == "unresolved" or (qval in types and any(t in TIME_SQL_TYPES for t in types[qval].values())):
                problems.append(f"aviso (não bloqueia): {path}: {tag} usa queryKey/xKey vindos de variável; não deu "
                                "para conferir se o eixo X é a coluna de data. Prefira o texto direto, ex.: "
                                "xKey=\"dia\"")
            continue
        if qval not in types:
            continue
        cols = types[qval]
        dates = [c for c, t in cols.items() if t in TIME_SQL_TYPES]
        if cols.get(xval) == "STRING" and dates:
            problems.append(f"{path}: {tag} usa xKey=\"{xval}\" (texto) mas a consulta {qval} tem a data "
                            f"{dates[0]}; use xKey=\"{dates[0]}\" e deixe o gráfico formatar o eixo (com a data em "
                            "texto o gráfico fica vazio)")
    return problems


_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_STR_LIT = r"(?:\"(" + _NAME + r")\"|'(" + _NAME + r")'|`(" + _NAME + r")`)"


def _jsx_string_attr(attrs: str, name: str, src: str) -> tuple[str | None, str | None]:
    """Valor literal de um atributo JSX: "x", 'x', {"x"}, {'x'}, {`x`} ou {const literal do mesmo arquivo}.

    Retorna (\"literal\", valor), (\"unresolved\", nome_da_variável) ou (None, None) se não houver o atributo.
    """
    m = re.search(name + r'\s*=\s*(?:"(' + _NAME + r')"|\'(' + _NAME + r')\'|\{\s*' + _STR_LIT + r'\s*\})', attrs)
    if m:
        return "literal", next(g for g in m.groups() if g)
    m = re.search(name + r"\s*=\s*\{\s*(" + _NAME + r")\s*\}", attrs)
    if not m:
        # qualquer outra expressão ({props.campo}, {`dia_${x}`}, {f()}…): não resolvível → aviso (adendo do QA)
        return ("unresolved", name) if re.search(name + r"\s*=\s*\{", attrs) else (None, None)
    var = m.group(1)
    c = re.search(r"\bconst\s+" + re.escape(var) + r"\s*(?::\s*[^=]+)?=\s*" + _STR_LIT + r"\s*(?:as\s+const\s*)?;",
                  src)
    if c:
        return "literal", next(g for g in c.groups() if g)
    return "unresolved", var


# A15-1 (QA): números da consulta chegam como TEXTO no app; `total + linha.receita` concatena ("65000"+"72000"…).
# Heurística em camadas (adendo do QA): bloqueia só quando há certeza — reduce com valor inicial numérico, ou campo que
# é coluna numérica no analytics.d.ts —, avisa quando o tipo é incerto e ignora concatenação de texto.
_CONVERTERS = ("Number", "parseFloat", "parseInt", "paraNumero", "toNumber")
NUMERIC_SQL_TYPES = {"INT", "INTEGER", "BIGINT", "LONG", "SMALLINT", "TINYINT", "DOUBLE", "FLOAT", "DECIMAL",
                     "NUMERIC", "REAL"}
_NOT_ROW = {"Math", "Number", "JSON", "console", "Object", "Array", "Date", "this", "window", "document"}
_ROW_FIELD = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)(?:\.([A-Za-z_$][\w$]*)|\[\s*['\"]([\w$]+)['\"]\s*\]"
                        r"|\(\s*([A-Za-z_$][\w$]*)\s*\))")
_STRING_LIT = re.compile(r"""'[^'\n]*'|"[^"\n]*"|`[^`]*`""")
_BRACKET_KEY = re.compile(r"""\[\s*(?:'[\w$]+'|"[\w$]+")\s*\]""")


def _has_text(expr: str) -> bool:
    """Há literal de texto (concatenação)? Ignora chaves de acesso como linha['campo']."""
    return _STRING_LIT.search(_BRACKET_KEY.sub("[k]", expr)) is not None


def _matching(src: str, i: int) -> int:
    """Índice do parêntese que fecha o aberto em src[i] (ignora strings simples); -1 se não fechar."""
    depth, q = 0, None
    for j in range(i, len(src)):
        ch = src[j]
        if q:
            q = None if ch == q else q
        elif ch in "'\"`":
            q = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return j
    return -1


def _split_top(args: str) -> list[str]:
    parts, depth, q, cur = [], 0, None, ""
    for ch in args:
        if q:
            q = None if ch == q else q
        elif ch in "'\"`":
            q = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
            continue
        cur += ch
    parts.append(cur)
    return parts


def _unconverted_fields(expr: str) -> list[tuple[str, str | None]]:
    """Operandos do tipo `linha.campo` / `linha['campo']` / `campo(linha)` somados com '+'/'+=' sem conversão."""
    out = []
    for m in _ROW_FIELD.finditer(expr):
        obj, field = m.group(1), m.group(2) or m.group(3)
        if obj in _NOT_ROW or obj in _CONVERTERS or field in ("length", "size"):
            continue
        before = expr[:m.start()].rstrip()
        after = expr[m.end():].lstrip()
        if before.endswith(tuple(c + "(" for c in _CONVERTERS)):
            continue  # Number(x)
        if before.endswith("+") and not before.endswith(("++", "+=")):
            prev = before[:-1].rstrip()
            if not prev or not re.search(r"[\w$)\]'\"`]$", prev):
                continue  # +x unário (o '+' não tem operando à esquerda)
        next_is_plus = after.startswith("+") and not after.startswith(("++", "+="))
        prev_is_plus = before.endswith(("+=",)) or (before.endswith("+") and not before.endswith("++"))
        if next_is_plus or prev_is_plus:
            out.append((m.group(0), field))
    return out


def sum_problems(path: str, src: str, numeric_cols: set[str] | None = None) -> list[str]:
    """Soma com '+'/'+=' de campo da linha sem converter (bloqueia com certeza; avisa quando o tipo é incerto)."""
    numeric_cols = numeric_cols or set()
    problems: list[str] = []
    seen: set[tuple[str, str]] = set()

    def report(expr_txt: str, operand: str, block: bool) -> None:
        if (operand, "b") in seen or (operand, "w" if not block else "b") in seen:
            return
        seen.add((operand, "b" if block else "w"))
        msg = (f"a soma com '{operand}' não converte o valor para número; os números da consulta chegam como texto e "
               f"'+' junta os textos. Use Number({operand})")
        problems.append(f"{path}: {msg}" if block else f"aviso (não bloqueia): {path}: {msg}")

    covered: list[tuple[int, int]] = []
    for m in re.finditer(r"\.reduce\s*\(", src):
        open_i = m.end() - 1
        close_i = _matching(src, open_i)
        if close_i < 0:
            continue
        covered.append((open_i, close_i))
        args = _split_top(src[open_i + 1:close_i])
        callback, init = args[0], (args[1].strip() if len(args) > 1 else None)
        if init is not None and _STRING_LIT.fullmatch(init):
            continue  # reduce que monta texto ('' inicial)
        if _has_text(callback):
            continue  # concatenação de texto no corpo
        numeric_init = init is not None and re.fullmatch(r"-?\d+(?:\.\d+)?", init) is not None
        for operand, _field in _unconverted_fields(callback):
            report(callback, operand, numeric_init)  # tech-lead: só bloqueia com valor inicial numérico
    # '+=' e '+' fora de reduce (for…of, forEach, expressões soltas)
    for stmt_m in re.finditer(r"[^;\n{}]*\+=?[^;\n{}]*", src):
        if any(stmt_m.start() <= b and stmt_m.end() >= a for a, b in covered):
            continue  # já analisado como reduce
        stmt = stmt_m.group(0)
        if "+" not in stmt or _has_text(stmt):
            continue
        for operand, field in _unconverted_fields(stmt):
            if "+=" in stmt or field in numeric_cols:
                report(stmt, operand, False)  # forEach/for…of/'+=': só aviso (bloquear código legítimo é pior)
    return problems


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

    numeric_cols = {c for cols in _result_types(texts.get(TYPES_FILE, "")).values()
                    for c, typ in cols.items() if typ in NUMERIC_SQL_TYPES}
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
        if p == THEME_FILE and re.search(r"--primary\s*:", _strip_css_comments(t)) \
                and DARK_SELECTOR not in _strip_css_comments(t):
            problems.append(THEME_DARK_PROBLEM)  # bug das cores: no escuro o AppKit sobrescreve o tema
        if p.startswith("client/src/") and re.search(r"https?://(?!localhost)[a-z0-9.-]+\.[a-z]{2,}", t,
                                                     re.IGNORECASE) and p.endswith((".ts", ".tsx", ".css", ".html")):
            problems.append(f"{p}: não use endereços externos (APIs, CDNs, scripts de terceiros)")
        if p.endswith((".ts", ".tsx")):
            for spec in _relative_imports(p, t):
                if not _resolve_import(p, spec, paths):
                    problems.append(f"{p}: import '{spec}' aponta para um arquivo que não existe")
            if p.startswith("client/src/"):
                problems.extend(sum_problems(p, t, numeric_cols))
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
    chart_inputs = changed is None or any(
        c.endswith((".tsx", ".ts")) or c == TYPES_FILE or c.startswith(QUERY_DIR) for c in changed)
    if types_src and chart_inputs:
        types = _result_types(types_src)
        for p, t in sorted(texts.items()):
            if p.startswith("client/src/") and p.endswith(".tsx"):
                problems.extend(chart_problems(p, t, types))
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
