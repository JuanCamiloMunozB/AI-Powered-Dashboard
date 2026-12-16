"""Capa de datos: DuckDB en memoria con la serie visible_stores, ya bloqueado.

Orden de arranque (importa para la seguridad):
1. Se cargan el CSV derivado y las vistas (único momento con acceso a archivos).
2. Se desactiva el acceso externo (archivos, red) y la autocarga e instalación de extensiones.
3. Se bloquea la configuración: ninguna consulta posterior puede volver a activarla.
"""

import json
import threading
from functools import lru_cache
from pathlib import Path

import duckdb

from app.metrics import INCIDENTS_DDL, VIEWS_SQL, incident_rows

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "data" / "visible_stores.csv"
META_PATH = ROOT / "data" / "visible_stores_meta.json"


class Database:
    def __init__(self, csv_path: Path = CSV_PATH, meta_path: Path = META_PATH) -> None:
        self._con = duckdb.connect(":memory:")
        self._lock = threading.Lock()
        path = str(csv_path).replace("'", "''")
        self._con.execute(
            "CREATE TABLE visible_stores AS "
            "SELECT CAST(ts AS TIMESTAMP) AS ts, CAST(value AS BIGINT) AS value "
            f"FROM read_csv('{path}', header = true, "
            "columns = {'ts': 'VARCHAR', 'value': 'BIGINT'}) ORDER BY ts"
        )
        for sql in VIEWS_SQL:
            self._con.execute(sql)
        self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self._con.execute(INCIDENTS_DDL)
        rows = incident_rows(self)
        if rows:
            self._con.executemany(
                "INSERT INTO visible_stores_incidents VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows
            )
        for stmt in (
            "SET autoinstall_known_extensions = false",
            "SET autoload_known_extensions = false",
            "SET enable_external_access = false",
            "SET lock_configuration = true",
        ):
            self._con.execute(stmt)

    def query(self, sql: str, params: list | None = None) -> tuple[list[str], list[tuple]]:
        """Consulta interna (SQL escrito por la app). Serializada: una conexión compartida."""
        with self._lock:
            cur = self._con.execute(sql, params or [])
            cols = [d[0] for d in cur.description] if cur.description else []
            return cols, cur.fetchall()

    def run_untrusted(self, sql: str, max_rows: int, timeout_s: float):
        """Ejecuta SQL YA VALIDADO por app.sql_guard, con tiempo máximo y filas acotadas."""
        with self._lock:
            timer = threading.Timer(timeout_s, self._con.interrupt)
            timer.start()
            try:
                cur = self._con.execute(sql)
                cols = [d[0] for d in cur.description] if cur.description else []
                return cols, cur.fetchmany(max_rows)
            finally:
                timer.cancel()

    def table_names(self, sql: str) -> set[str]:
        with self._lock:
            return self._con.get_table_names(sql, qualified=True)


@lru_cache(maxsize=1)
def get_db() -> Database:
    return Database()
