"""Contrato del CSV derivado data/visible_stores.csv (lo genera scripts/build_dataset.py)."""

import csv
from datetime import datetime
from pathlib import Path

from tests.contract._expected import EXPECTED

DERIVED = Path(__file__).resolve().parents[2] / "data" / "visible_stores.csv"
FMT = "%Y-%m-%d %H:%M:%S"


def _rows():
    with DERIVED.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        return header, [(datetime.strptime(ts, FMT), int(v)) for ts, v in reader]


def test_derivado_existe_con_columnas_ts_value():
    header, _ = _rows()
    assert header == ["ts", "value"]


def test_derivado_coincide_con_oraculo():
    _, rows = _rows()
    exp = EXPECTED["dataset"]
    assert len(rows) == exp["rows"] == 67141
    assert rows[0][0].strftime("%Y-%m-%dT%H:%M:%S") == exp["first_ts"]
    assert rows[-1][0].strftime("%Y-%m-%dT%H:%M:%S") == exp["last_ts"]
    assert rows[0][1] == exp["first_value"]
    assert rows[-1][1] == exp["last_value"]
    assert sum(v for _, v in rows) == exp["value_sum"]


def test_derivado_ordenado_y_sin_duplicados():
    _, rows = _rows()
    ts = [t for t, _ in rows]
    assert all(a < b for a, b in zip(ts, ts[1:], strict=False))
