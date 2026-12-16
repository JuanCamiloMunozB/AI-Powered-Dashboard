"""Validador del SQL que propone el modelo (o el cliente falso). Defensa en capas:

1. Texto: sin comentarios, longitud acotada, como mucho un ';' final.
2. Parser de DuckDB: exactamente UNA sentencia y de tipo SELECT (WITH ... SELECT cuenta).
3. Funciones: lista blanca. Bloquea read_csv, read_text, getenv, duckdb_settings, glob, etc.
   Se revisa ANTES de pedir los nombres de tabla, porque ese paso ya enlaza funciones de tabla.
4. Nada de leer archivos por nombre (FROM 'archivo.csv').
5. Tablas: solo las permitidas (las CTE no cuentan como tabla).
6. LIMIT forzado envolviendo la consulta.
Y debajo de todo, la conexión de DuckDB está sin acceso externo y con la configuración bloqueada.
"""

import re
from collections.abc import Callable

import duckdb

from app.metrics import ALLOWED_TABLES

MAX_ROWS = 200
MAX_SQL_CHARS = 4000

ALLOWED_FUNCTIONS = frozenset(
    """
    count sum avg mean min max median mode quantile quantile_cont quantile_disc stddev
    stddev_samp stddev_pop variance var_samp var_pop arg_max arg_min argmax argmin first last
    any_value bool_and bool_or round floor ceil ceiling abs sign sqrt power pow ln log log10 exp
    greatest least coalesce nullif ifnull cast try_cast date_trunc date_part datepart extract
    date_diff datediff date_sub date_add epoch strftime strptime time_bucket make_date
    make_timestamp hour minute second day month year week dayofweek dayofyear isodow dayname
    monthname to_seconds to_minutes to_hours to_days lag lead row_number rank dense_rank
    percent_rank cume_dist ntile first_value last_value nth_value lower upper length concat
    printf format string_agg list count_star generate_series range unnest
    """.split()
)

# Palabras clave de SQL que pueden ir seguidas de "(" sin ser funciones.
_KEYWORDS = frozenset(
    """
    as in over exists not and or filter from join select where on by then else when case
    between is all any with values using having union except intersect partition order group
    limit offset interval distinct lateral window qualify rows range preceding following
    """.split()
)

_FUNC_CALL = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_FILE_SCAN = re.compile(r"\b(from|join)\s*['\"(]?\s*'", re.IGNORECASE)
_STRING = re.compile(r"'(?:[^']|'')*'")


_CTE_NAME = re.compile(r"\b([A-Za-z_]\w*)\s+AS\s*\(", re.IGNORECASE)
_FROM_JOIN_TARGET = re.compile(r"\b(?:from|join)\s+([A-Za-z_\"][\w\.\"]*)", re.IGNORECASE)
_FROM_LIST = re.compile(
    r"\bfrom\s+(.*?)(?=\bwhere\b|\bgroup\b|\border\b|\blimit\b|\bjoin\b|\bhaving\b"
    r"|\bwindow\b|\bqualify\b|\bunion\b|\bexcept\b|\bintersect\b|\)|$)",
    re.IGNORECASE | re.DOTALL,
)


_FROM_INSIDE_FUNC = re.compile(
    r"\b(extract|substring|trim|overlay)\s*\(([^()]*?)\bfrom\b", re.IGNORECASE
)


def referenced_names(bare_sql: str) -> set[str]:
    """Nombres usados como tabla (después de FROM/JOIN o en una lista FROM a, b).
    El FROM dentro de extract(hour FROM ts) y similares no es una tabla."""
    bare_sql = _FROM_INSIDE_FUNC.sub(lambda m: f"{m.group(1)}({m.group(2)} _of_ ", bare_sql)
    names = {m.group(1) for m in _FROM_JOIN_TARGET.finditer(bare_sql)}
    for m in _FROM_LIST.finditer(bare_sql):
        for item in m.group(1).split(",")[1:]:
            tok = item.strip().split()
            if tok and not tok[0].startswith("("):
                names.add(tok[0])
    return {n.strip('"').lower() for n in names}


class SqlRejected(ValueError):
    """Motivo legible del rechazo (se le devuelve al modelo para que reintente)."""


def _strip_strings(sql: str) -> str:
    return _STRING.sub("''", sql)


def validate(sql: str, table_names: Callable[[str], set[str]]) -> str:
    """Devuelve el SQL listo para ejecutar (con LIMIT forzado) o lanza SqlRejected."""
    if not isinstance(sql, str) or not sql.strip():
        raise SqlRejected("SQL vacío")
    sql = sql.strip()
    if len(sql) > MAX_SQL_CHARS:
        raise SqlRejected("SQL demasiado largo")
    sql = sql[:-1].rstrip() if sql.endswith(";") else sql
    bare = _strip_strings(sql)
    if "--" in bare or "/*" in bare:
        raise SqlRejected("No se permiten comentarios en el SQL")
    if ";" in bare:
        raise SqlRejected("Solo se permite una sentencia")

    try:
        stmts = duckdb.extract_statements(sql)
    except duckdb.Error as e:
        raise SqlRejected(f"SQL inválido: {str(e).splitlines()[0][:200]}") from None
    if len(stmts) != 1:
        raise SqlRejected("Solo se permite una sentencia")
    if stmts[0].type != duckdb.StatementType.SELECT:
        raise SqlRejected("Solo se permiten consultas SELECT (o WITH ... SELECT)")

    for name in _FUNC_CALL.findall(bare):
        low = name.lower()
        if low not in ALLOWED_FUNCTIONS and low not in _KEYWORDS:
            raise SqlRejected(f"Función no permitida: {name}")
    if _FILE_SCAN.search(sql):
        raise SqlRejected("No se permite leer archivos")

    ctes = {m.lower() for m in _CTE_NAME.findall(bare)}
    for name in referenced_names(bare) - ctes:
        if name not in ALLOWED_TABLES:
            raise SqlRejected(
                f"Tabla no permitida: {name}. Usa: {', '.join(sorted(ALLOWED_TABLES))}"
            )

    try:
        tables = table_names(sql)
    except Exception:  # cualquier error al enlazar = rechazo (p. ej. acceso externo bloqueado)
        raise SqlRejected("No se pudieron resolver las tablas de la consulta") from None
    tables = {t.split()[0] for t in tables}  # quita alias: "visible_stores AS v"
    names = {t.split(".")[-1].lower() for t in tables}
    qualified_bad = [
        t for t in tables if "." in t and not t.lower().startswith(("main.", "memory."))
    ]
    if qualified_bad or not names <= ALLOWED_TABLES:
        raise SqlRejected(f"Tablas permitidas: {', '.join(sorted(ALLOWED_TABLES))}")
    return f"SELECT * FROM ({sql}) AS q LIMIT {MAX_ROWS}"
