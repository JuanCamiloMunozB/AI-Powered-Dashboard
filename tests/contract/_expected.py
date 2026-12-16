"""Carga de valores esperados (generados por _oracle.py) y comparación tolerante de floats."""

import json
import math
from pathlib import Path

EXPECTED = json.loads((Path(__file__).parent / "expected.json").read_text(encoding="utf-8"))


def same(a, b, rel=1e-9, abs_=1e-6) -> bool:
    """Igualdad estructural; los floats se comparan con tolerancia, None debe ser None."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() >= b.keys() and all(same(a[k], b[k], rel, abs_) for k in b)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y, rel, abs_) for x, y in zip(a, b, strict=True))
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=rel, abs_tol=abs_)
    return a == b
