"""Quant Levels domain package (lazy exports so submodules stay lightweight)."""

from typing import Any

__all__ = [
    "router",
    "get_expected_quant_levels_date",
    "compute_macro_correlation",
    "compute_move_conviction",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from app.quant_levels import router as _router_mod

        return getattr(_router_mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
