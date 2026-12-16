"""Consolida los exports originales en un solo CSV largo y deduplicado.

Entrada: data/AVAILABILITY-data*.csv (formato ancho: 4 columnas de metadatos + una columna por
timestamp cada 10 s, una fila de datos con la métrica synthetic_monitoring_visible_stores).
Salida:
  data/visible_stores.csv        ts,value   (ts en hora de Colombia, UTC-5, "YYYY-MM-DD HH:MM:SS")
  data/visible_stores_meta.json  calidad de la consolidación (archivos, duplicados, descartes)

Reglas: los solapes entre ventanas deben tener el mismo valor (si no, falla); los timestamps
ilegibles o con offset distinto de -0500 y los valores vacíos se descartan y se cuentan.

Uso: uv run python -m scripts.build_dataset
"""

import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT_CSV = DATA / "visible_stores.csv"
OUT_META = DATA / "visible_stores_meta.json"
METRIC = "synthetic_monitoring_visible_stores"
TS_RE = re.compile(r"^\w{3} (\w{3} \d{2} \d{4} \d{2}:\d{2}:\d{2}) GMT([+-]\d{4})")


def parse_header_ts(col: str) -> datetime | None:
    m = TS_RE.match(col.strip())
    if not m or m.group(2) != "-0500":
        return None
    return datetime.strptime(m.group(1), "%b %d %Y %H:%M:%S")


def build(data_dir: Path = DATA) -> dict:
    files = sorted(data_dir.glob("AVAILABILITY-data*.csv"))
    if not files:
        raise SystemExit(f"No hay archivos originales en {data_dir}")
    series: dict[datetime, int] = {}
    hashes: dict[str, list[str]] = {}
    raw_samples = dropped_ts = dropped_values = 0
    for path in files:
        raw = path.read_bytes()
        hashes.setdefault(hashlib.sha256(raw).hexdigest(), []).append(path.name)
        header, *rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
        row = next(r for r in rows if len(r) > 1 and r[1] == METRIC)
        raw_samples += len(header) - 4
        for col, cell in zip(header[4:], row[4:], strict=True):
            ts = parse_header_ts(col)
            if ts is None:
                dropped_ts += 1
                continue
            if not cell.strip():
                dropped_values += 1
                continue
            value = int(float(cell))
            prev = series.setdefault(ts, value)
            if prev != value:
                raise SystemExit(f"Conflicto en {ts}: {prev} vs {value} ({path.name})")

    with OUT_CSV.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["ts", "value"])
        for ts in sorted(series):
            w.writerow([ts.strftime("%Y-%m-%d %H:%M:%S"), series[ts]])

    groups = sorted(sorted(g) for g in hashes.values() if len(g) > 1)
    meta = {
        "metric": METRIC,
        "timezone": "America/Bogota (UTC-5, sin horario de verano)",
        "source_files": len(files),
        "duplicate_files": sum(len(g) - 1 for g in groups),
        "duplicate_groups": groups,
        "raw_samples": raw_samples,
        "unique_samples": len(series),
        "conflicts": 0,
        "dropped_unparseable_ts": dropped_ts,
        "dropped_empty_values": dropped_values,
    }
    OUT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=1))
