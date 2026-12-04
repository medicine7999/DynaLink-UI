"""Luisa Node Graph frontend and backends."""

from __future__ import annotations

import re
import sys
import types

__version__ = "1.0.0"


def _ensure_distutils_compat() -> None:
    """Provide minimal distutils.version.LooseVersion shim for NodeGraphQt on Python 3.12+."""
    if "distutils" in sys.modules:
        return
    try:
        import distutils.version  # noqa: F401
        return
    except ModuleNotFoundError:
        pass

    class _LooseVersion:
        _re = re.compile(r"(\d+|[a-zA-Z]+|\.)")

        def __init__(self, vstring: str = "") -> None:
            self.vstring = str(vstring)
            self.version = [
                int(tok) if tok.isdigit() else tok
                for tok in self._re.findall(self.vstring)
                if tok != "."
            ]

        def _cmp_key(self):
            return [(0, x) if isinstance(x, int) else (1, str(x)) for x in self.version]

        def __eq__(self, other: object) -> bool:
            return isinstance(other, _LooseVersion) and self._cmp_key() == other._cmp_key()

        def __lt__(self, other: "_LooseVersion") -> bool:
            return self._cmp_key() < other._cmp_key()

        def __le__(self, other: "_LooseVersion") -> bool:
            return self._cmp_key() <= other._cmp_key()

        def __gt__(self, other: "_LooseVersion") -> bool:
            return self._cmp_key() > other._cmp_key()

        def __ge__(self, other: "_LooseVersion") -> bool:
            return self._cmp_key() >= other._cmp_key()

        def __repr__(self) -> str:
            return f"LooseVersion('{self.vstring}')"

    distutils_mod = types.ModuleType("distutils")
    version_mod = types.ModuleType("distutils.version")
    version_mod.LooseVersion = _LooseVersion  # type: ignore[attr-defined]
    distutils_mod.version = version_mod  # type: ignore[attr-defined]
    sys.modules["distutils"] = distutils_mod
    sys.modules["distutils.version"] = version_mod


_ensure_distutils_compat()
