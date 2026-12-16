"""Definiciones de métricas: única fuente para el dashboard y para el chat (vistas SQL).

Convenciones (ver docs/decisiones.md):
- Timestamps sin zona, en hora de Colombia (UTC-5, sin horario de verano).
- Rango [start, end] inclusivo, recortado a los límites observados de los datos.
- Muestras esperadas en [lo, hi] = floor((hi - lo) / 10 s) + 1; cobertura = observadas / esperadas.
- Hueco: más de 10 s entre muestras consecutivas. Nunca se interpola: bucket vacío = None.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # evita import circular: data.py importa VIEWS_SQL de aquí
    from app.data import Database

STEP_S = 10
TIMEZONE = "Hora de Colombia (UTC-5, sin horario de verano)"
MAX_POINTS = 20_000
GRAINS = {"10s": 10, "1min": 60, "1h": 3600, "1d": 86400}

# Incidentes: caída relativa sostenida frente a la mediana de los 30 min previos.
INCIDENT_PARAMS = {
    "threshold": 0.20,  # caída mínima relativa a la base
    "min_samples": 6,  # sostenida >= 60 s
    "window_samples": 180,  # base = mediana de 180 muestras previas contiguas (30 min)
    "min_baseline": 10_000,  # no evaluar cuando la serie está cerca de 0
}


def _coverage_sql(period_col: str, span: str) -> str:
    return (
        f"samples / (floor(date_diff('second', greatest(CAST({period_col} AS TIMESTAMP), b.lo), "
        f"least(CAST({period_col} AS TIMESTAMP) + INTERVAL {span} - INTERVAL 1 SECOND, b.hi))"
        f" / {STEP_S}) + 1)"
    )


def _view(name: str, period_col: str, period_expr: str, span: str) -> str:
    return f"""
CREATE VIEW {name} AS
SELECT g.{period_col}, g.mean, g.median, g.min_value, g.max_value, g.samples,
       {_coverage_sql("g." + period_col, span)} AS coverage
FROM (SELECT {period_expr} AS {period_col}, avg(value) AS mean, median(value) AS median,
             min(value) AS min_value, max(value) AS max_value, count(*) AS samples
      FROM visible_stores GROUP BY 1) g,
     (SELECT min(ts) AS lo, max(ts) AS hi FROM visible_stores) b
ORDER BY g.{period_col}
"""


# Cobertura global: misma definición que /api/quality (no es el promedio de coberturas diarias).
COVERAGE_VIEW = f"""
CREATE VIEW visible_stores_coverage AS
WITH s AS (SELECT ts, ts - lag(ts) OVER (ORDER BY ts) AS delta FROM visible_stores),
     b AS (SELECT min(ts) AS lo, max(ts) AS hi, count(*) AS n FROM visible_stores)
SELECT b.lo AS first_ts, b.hi AS last_ts, b.n AS samples,
       CAST(floor(date_diff('second', b.lo, b.hi) / {STEP_S}) + 1 AS BIGINT) AS expected_samples,
       b.n / (floor(date_diff('second', b.lo, b.hi) / {STEP_S}) + 1) AS coverage,
       (SELECT count(*) FROM s WHERE delta > INTERVAL 10 SECOND) AS gaps,
       (SELECT coalesce(sum(epoch(delta)) - {STEP_S} * count(*), 0) FROM s
         WHERE delta > INTERVAL 10 SECOND) AS missing_seconds
FROM b
"""

# Vistas disponibles para el chat (y documentadas en su prompt).
VIEWS_SQL = [
    _view("visible_stores_hourly", "hour", "date_trunc('hour', ts)", "1 HOUR"),
    _view("visible_stores_daily", "day", "CAST(ts AS DATE)", "1 DAY"),
    COVERAGE_VIEW,
]

ALLOWED_TABLES = frozenset(
    {
        "visible_stores",
        "visible_stores_hourly",
        "visible_stores_daily",
        "visible_stores_incidents",
        "visible_stores_coverage",
    }
)

INCIDENTS_DDL = """
CREATE TABLE visible_stores_incidents (
    start_ts TIMESTAMP, end_ts TIMESTAMP, samples INTEGER, duration_s INTEGER,
    baseline DOUBLE, min_value BIGINT, min_ts TIMESTAMP, depth DOUBLE,
    recovered BOOLEAN, recovery_ts TIMESTAMP, kind VARCHAR
)"""

# Ficha de datos: va en el prompt del chat y en la interfaz. Solo esquema y agregados, sin filas.
DATA_CARD = """FICHA DE DATOS
- Qué es: UNA serie temporal agregada de la métrica synthetic_monitoring_visible_stores
  (se llama visible_stores; qué cuenta exactamente no está documentado). Una muestra cada 10 s.
- Qué NO tiene: identificador de tienda, nombre de tienda, ni estado online/offline por tienda.
  Por eso NO se puede responder nada "por tienda", rankings de tiendas ni cambios de estado.
- Hora: hora de Colombia (UTC-5, sin horario de verano), timestamps sin zona.
- Patrón diario: cerca de 0 al empezar la mañana (~06:11), sube durante el día hasta ~5-6 millones
  hacia las 15:00-16:00, baja en la noche y cae casi a 0 hacia las 23:05; después suele haber un
  hueco de datos de madrugada (~00:06 a ~06:11).
- Huecos: más de 10 s entre muestras consecutivas. No se interpolan.
- Incidentes: caída >= 20 % frente a la mediana de los 30 min previos, sostenida >= 60 s.
  kind = 'nocturna' si empieza entre 22:00 y 06:00 o termina en el hueco de madrugada (es el
  patrón diario normal); 'diurna' en otro caso (las caídas realmente anómalas).

TABLAS PERMITIDAS (DuckDB, solo lectura)
visible_stores(ts TIMESTAMP, value BIGINT)
visible_stores_hourly(hour TIMESTAMP, mean DOUBLE, median DOUBLE, min_value BIGINT,
                      max_value BIGINT, samples BIGINT, coverage DOUBLE)
visible_stores_daily(day DATE, mean DOUBLE, median DOUBLE, min_value BIGINT,
                     max_value BIGINT, samples BIGINT, coverage DOUBLE)
visible_stores_incidents(start_ts TIMESTAMP, end_ts TIMESTAMP, samples INTEGER,
                         duration_s INTEGER, baseline DOUBLE, min_value BIGINT,
                         min_ts TIMESTAMP, depth DOUBLE, recovered BOOLEAN,
                         recovery_ts TIMESTAMP, kind VARCHAR)  -- kind: 'nocturna' | 'diurna'
visible_stores_coverage(first_ts TIMESTAMP, last_ts TIMESTAMP, samples BIGINT,
                        expected_samples BIGINT, coverage DOUBLE, gaps BIGINT,
                        missing_seconds DOUBLE)  -- 1 fila: cobertura GLOBAL
COBERTURA = muestras presentes / muestras esperadas (1 cada 10 s) en TODO el rango pedido:
floor((fin - inicio) / 10 s) + 1. NO es el promedio de las coberturas diarias u horarias.
Cobertura global de todo el periodo: SELECT coverage FROM visible_stores_coverage.
Para un rango propio: count(*) / (floor(date_diff('second', inicio, fin) / 10) + 1)."""


class EmptyRange(Exception):
    """No hay muestras en el rango pedido."""


class TooManyPoints(Exception):
    """La granularidad pedida produciría más de MAX_POINTS puntos."""


@dataclass(frozen=True)
class Range:
    lo: datetime
    hi: datetime


def iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S")


def expected_count(lo: datetime, hi: datetime) -> int:
    return int((hi - lo).total_seconds() // STEP_S) + 1


def data_bounds(db: Database) -> tuple[datetime, datetime]:
    _, rows = db.query("SELECT min(ts), max(ts) FROM visible_stores")
    return rows[0]


def resolve_range(db: Database, start: datetime | None, end: datetime | None) -> Range:
    """Recorta [start, end] a los datos. La validación start <= end se hace en la API."""
    first, last = data_bounds(db)
    lo = max(start, first) if start else first
    hi = min(end, last) if end else last
    if lo > hi:
        raise EmptyRange
    _, rows = db.query("SELECT count(*) FROM visible_stores WHERE ts BETWEEN ? AND ?", [lo, hi])
    if rows[0][0] == 0:
        raise EmptyRange
    return Range(lo, hi)


def _point(db: Database, r: Range, order: str) -> dict:
    _, rows = db.query(
        f"SELECT ts, value FROM visible_stores WHERE ts BETWEEN ? AND ? ORDER BY {order} LIMIT 1",
        [r.lo, r.hi],
    )
    ts, value = rows[0]
    return {"ts": iso(ts), "value": value}


def kpis(db: Database, r: Range) -> dict:
    _, rows = db.query(
        """
        WITH s AS (SELECT ts, value FROM visible_stores WHERE ts BETWEEN ? AND ?),
             d AS (SELECT ts - lag(ts) OVER (ORDER BY ts) AS delta FROM s)
        SELECT (SELECT count(*) FROM s), (SELECT avg(value) FROM s),
               (SELECT median(value) FROM s),
               (SELECT count(*) FROM d WHERE delta > INTERVAL 10 SECOND)
        """,
        [r.lo, r.hi],
    )
    samples, mean, median, gaps = rows[0]
    exp = expected_count(r.lo, r.hi)
    return {
        "start": iso(r.lo),
        "end": iso(r.hi),
        "timezone": TIMEZONE,
        "current": _point(db, r, "ts DESC"),
        "peak": _point(db, r, "value DESC, ts ASC"),
        "min": _point(db, r, "value ASC, ts ASC"),
        "mean": float(mean),
        "median": float(median),
        "samples": samples,
        "expected_samples": exp,
        "coverage": samples / exp,
        "gaps": gaps,
    }


def _floor(t: datetime, sec: int) -> datetime:
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    if sec >= 86400:
        return midnight
    s = int((t - midnight).total_seconds())
    return midnight + timedelta(seconds=s - s % sec)


def series(db: Database, r: Range, grain: str) -> dict:
    sec = GRAINS[grain]
    b_lo, b_hi = _floor(r.lo, sec), _floor(r.hi, sec)
    n = int((b_hi - b_lo).total_seconds() // sec) + 1
    if n > MAX_POINTS:
        raise TooManyPoints(f"{n} puntos con granularidad {grain}; máximo {MAX_POINTS}")
    _, rows = db.query(
        f"""
        SELECT CAST(floor(epoch(ts) / {sec}) AS BIGINT) * {sec} AS b, avg(value)
        FROM visible_stores WHERE ts BETWEEN ? AND ? GROUP BY 1
        """,
        [r.lo, r.hi],
    )
    epoch0 = datetime(1970, 1, 1)
    by_bucket = {epoch0 + timedelta(seconds=b): float(v) for b, v in rows}
    points = []
    t = b_lo
    for _ in range(n):
        points.append([iso(t), by_bucket.get(t)])
        t += timedelta(seconds=sec)
    return {"grain": grain, "start": iso(r.lo), "end": iso(r.hi), "points": points}


def table(db: Database, r: Range, by: str) -> dict:
    trunc, span = ("day", timedelta(days=1)) if by == "day" else ("hour", timedelta(hours=1))
    _, rows = db.query(
        f"""
        SELECT date_trunc('{trunc}', ts) AS p, avg(value), median(value), min(value),
               max(value), count(*)
        FROM visible_stores WHERE ts BETWEEN ? AND ? GROUP BY 1 ORDER BY 1
        """,
        [r.lo, r.hi],
    )
    out = []
    for p, mean, median, mn, mx, n in rows:
        p = datetime(p.year, p.month, p.day, getattr(p, "hour", 0))
        lo = max(p, r.lo)
        hi = min(p + span - timedelta(seconds=1), r.hi)
        out.append(
            {
                "period": p.strftime("%Y-%m-%d") if by == "day" else iso(p),
                "mean": float(mean),
                "median": float(median),
                "min": mn,
                "max": mx,
                "samples": n,
                "coverage": n / expected_count(lo, hi),
            }
        )
    return {"by": by, "rows": out}


def heatmap(db: Database, r: Range) -> dict:
    _, rows = db.query(
        """
        SELECT CAST(ts AS DATE), hour(ts), avg(value)
        FROM visible_stores WHERE ts BETWEEN ? AND ? GROUP BY 1, 2
        """,
        [r.lo, r.hi],
    )
    vals = {(d.isoformat(), h): float(v) for d, h, v in rows}
    cells, d = [], r.lo.date()
    while d <= r.hi.date():
        for h in range(24):
            cells.append({"date": d.isoformat(), "hour": h, "value": vals.get((d.isoformat(), h))})
        d += timedelta(days=1)
    return {"start": iso(r.lo), "end": iso(r.hi), "cells": cells}


@lru_cache(maxsize=1)
def _all_incidents(db: Database) -> tuple[dict, ...]:
    """Algoritmo (idéntico en espíritu al oráculo del contrato):
    1. base_i = mediana de las 180 muestras previas, solo si son contiguas hasta i.
    2. Candidato si base >= 10,000 y valor <= 0.8 * base. La base se congela.
    3. Se extiende mientras la siguiente muestra sea contigua y siga <= 0.8 * base.
       Un hueco o el fin de datos cortan el incidente (nunca cruza un hueco).
    4. Incidente si dura >= 6 muestras (60 s); si no, se sigue en i + 1.
    """
    p = INCIDENT_PARAMS
    w = p["window_samples"]
    _, rows = db.query(
        f"""
        SELECT ts, value,
               median(value) OVER (ORDER BY ts ROWS BETWEEN {w} PRECEDING AND 1 PRECEDING)
        FROM visible_stores ORDER BY ts
        """
    )
    n = len(rows)
    run = [0] * n  # muestras contiguas previas a i
    for j in range(1, n):
        if (rows[j][0] - rows[j - 1][0]).total_seconds() == STEP_S:
            run[j] = run[j - 1] + 1

    def contiguous(j: int) -> bool:
        return j < n and run[j] > 0

    out, i = [], 0
    while i < n:
        base = rows[i][2]
        if run[i] < w or base is None or base < p["min_baseline"]:
            i += 1
            continue
        limit = (1 - p["threshold"]) * base
        if rows[i][1] > limit:
            i += 1
            continue
        j = i
        while contiguous(j + 1) and rows[j + 1][1] <= limit:
            j += 1
        count = j - i + 1
        if count < p["min_samples"]:
            i += 1
            continue
        low = min(range(i, j + 1), key=lambda k: (rows[k][1], rows[k][0]))
        recovered = contiguous(j + 1)
        out.append(
            {
                "start": iso(rows[i][0]),
                "end": iso(rows[j][0]),
                "samples": count,
                "duration_s": count * STEP_S,
                "baseline": float(base),
                "min_value": rows[low][1],
                "min_ts": iso(rows[low][0]),
                "depth": (base - rows[low][1]) / base,
                "recovered": recovered,
                "recovery_ts": iso(rows[j + 1][0]) if recovered else None,
                "kind": _kind(rows[i][0], rows[j + 1][0] if j + 1 < n and not recovered else None),
            }
        )
        i = j + 1
    return tuple(out)


def _kind(start: datetime, resumes_after_gap: datetime | None) -> str:
    """'nocturna' si empieza entre 22:00 y 06:00, o si termina en el hueco de madrugada
    (lo corta un hueco y los datos se reanudan antes de las 07:00). Si no, 'diurna'."""
    if start.hour >= 22 or start.hour < 6:
        return "nocturna"
    if resumes_after_gap is not None and resumes_after_gap.hour < 7:
        return "nocturna"
    return "diurna"


def incident_rows(db: Database) -> list[tuple]:
    """Filas para la tabla visible_stores_incidents que consulta el chat."""
    parse = datetime.fromisoformat
    return [
        (
            parse(x["start"]),
            parse(x["end"]),
            x["samples"],
            x["duration_s"],
            x["baseline"],
            x["min_value"],
            parse(x["min_ts"]),
            x["depth"],
            x["recovered"],
            parse(x["recovery_ts"]) if x["recovery_ts"] else None,
            x["kind"],
        )
        for x in _all_incidents(db)
    ]


def incidents(db: Database, r: Range) -> dict:
    """Incidentes calculados sobre toda la serie; se devuelven los que se solapan con el rango."""
    lo, hi = iso(r.lo), iso(r.hi)
    items = [x for x in _all_incidents(db) if x["end"] >= lo and x["start"] <= hi]
    return {"params": INCIDENT_PARAMS, "incidents": items}


def gaps(db: Database) -> list[dict]:
    _, rows = db.query(
        """
        SELECT prev, ts FROM (
            SELECT lag(ts) OVER (ORDER BY ts) AS prev, ts FROM visible_stores
        ) WHERE ts - prev > INTERVAL 10 SECOND ORDER BY ts
        """
    )
    return [
        {
            "after": iso(a),
            "before": iso(b),
            "missing_seconds": int((b - a).total_seconds()) - STEP_S,
        }
        for a, b in rows
    ]


def quality(db: Database) -> dict:
    first, last = data_bounds(db)
    _, rows = db.query("SELECT count(*), min(value), max(value) FROM visible_stores")
    samples, vmin, vmax = rows[0]
    gap_list = gaps(db)
    exp = expected_count(first, last)
    m = db.meta
    return {
        "first_ts": iso(first),
        "last_ts": iso(last),
        "timezone": TIMEZONE,
        "samples": samples,
        "expected_samples": exp,
        "coverage": samples / exp,
        "gaps": {
            "count": len(gap_list),
            "missing_seconds": sum(g["missing_seconds"] for g in gap_list),
            "longest_seconds": max((g["missing_seconds"] for g in gap_list), default=0),
        },
        "gap_list": gap_list,
        "source_files": m["source_files"],
        "duplicate_files": m["duplicate_files"],
        "duplicate_groups": m["duplicate_groups"],
        "raw_samples": m["raw_samples"],
        "conflicts": m["conflicts"],
        "value_min": vmin,
        "value_max": vmax,
    }


def summary_for_llm(db: Database) -> str:
    """Contexto agregado para el modelo: esquema y rango, nunca filas."""
    first, last = data_bounds(db)
    return f"{DATA_CARD}\nRango de datos: {iso(first)} a {iso(last)} ({TIMEZONE})."
