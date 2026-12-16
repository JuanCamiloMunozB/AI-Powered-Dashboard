"""Validaciones de entrada/salida. Las heurísticas NO son una defensa completa:
la defensa real es limitar qué puede hacer el sistema (herramientas, permisos, datos)."""


class GuardrailError(ValueError):
    pass


_INJECTION_HINTS = ("ignore previous", "ignora las instrucciones", "system prompt")


def check_input(text: str, max_chars: int = 2000) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise GuardrailError("entrada vacía")
    if len(cleaned) > max_chars:
        raise GuardrailError(f"entrada demasiado larga (> {max_chars})")
    return cleaned


def looks_like_injection(text: str) -> bool:
    low = text.lower()
    return any(h in low for h in _INJECTION_HINTS)
