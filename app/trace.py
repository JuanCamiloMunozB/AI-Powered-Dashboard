import time
from dataclasses import dataclass, field


@dataclass
class Trace:
    steps: list[dict] = field(default_factory=list)
    _t0: float = field(default_factory=time.perf_counter)

    def add(self, name: str, **data) -> None:
        elapsed = int((time.perf_counter() - self._t0) * 1000)
        self.steps.append({"t_ms": elapsed, "name": name, **data})
