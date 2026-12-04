"""Embed a native D3D12 viewport window in the Qt widget tree.

The C++ module ``dynalink_viewport`` (built with ``build_viewport.cmd``) creates a
``QWindow`` that LuisaCompute renders into and Qt RHI presents on the same D3D12
device and queue. Python only holds the window in a ``createWindowContainer``.
Nothing can be painted over that container, so overlays belong in the RHI pass.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

NATIVE_DIR = Path(__file__).resolve().parent / "_native"
_dll_dirs: list = []


def load_viewport_module():
    """Import ``dynalink_viewport``, or raise ``ImportError`` when it is not built."""
    # The module links Qt; load PySide6's Qt DLLs first so it uses the same ones.
    import PySide6.QtGui  # noqa: F401

    if os.name == "nt" and NATIVE_DIR.is_dir() and not _dll_dirs:
        _dll_dirs.append(os.add_dll_directory(str(NATIVE_DIR)))
    from dynalink_ui._native import dynalink_viewport  # type: ignore[attr-defined]

    return dynalink_viewport


def is_viewport_available() -> bool:
    try:
        load_viewport_module()
    except ImportError:
        return False
    return True


class NativeViewportHost:
    """Owns a native viewport object and the window container that shows it.

    ``viewport`` is any object with ``window_address()``, such as
    ``dynalink_viewport.DemoViewport`` or an engine's own viewport class.
    """

    def __init__(self, viewport: Any, parent=None) -> None:
        import shiboken6
        from PySide6 import QtCore, QtGui, QtWidgets

        self.viewport = viewport
        # wrapInstance needs the QWindow's address, not its native winId().
        window = shiboken6.wrapInstance(int(viewport.window_address()), QtGui.QWindow)
        self.container = QtWidgets.QWidget.createWindowContainer(window, parent)
        self.container.setObjectName("nativeViewport")
        self.container.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.container.setMinimumSize(64, 64)

    @classmethod
    def demo(cls, parent=None) -> "NativeViewportHost":
        module = load_viewport_module()
        return cls(module.DemoViewport(str(NATIVE_DIR)), parent)

    def stats(self) -> dict:
        return dict(self.viewport.stats()) if self.viewport is not None else {}

    def release(self) -> None:
        """Destroy the window (and its GPU resources) before the engine goes away."""
        import shiboken6

        if self.container is not None and shiboken6.isValid(self.container):
            shiboken6.delete(self.container)
        self.container = None
        self.viewport = None


def main(argv: Optional[list] = None) -> int:
    """Open the demo viewport in its own window."""
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(argv or [])
    host = NativeViewportHost.demo()
    host.container.setWindowTitle("DynaLink D3D12 viewport demo")
    host.container.resize(960, 600)
    host.container.show()
    try:
        return app.exec()
    finally:
        host.release()


if __name__ == "__main__":
    raise SystemExit(main())
