"""D3D12 viewport: LuisaCompute renders, Qt RHI presents on the same device and queue.

Skipped unless build_viewport.cmd has built dynalink_viewport.pyd.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import numpy as np
import pytest

from dynalink_ui.viewport import NativeViewportHost, is_viewport_available

pytestmark = pytest.mark.skipif(not is_viewport_available(), reason="dynalink_viewport.pyd is not built")


def pump(app, until, timeout=20.0):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def test_demo_viewport_draws_and_orbits():
    from PySide6 import QtCore, QtGui, QtWidgets

    app = QtWidgets.QApplication.instance()
    if (app.platformName() if app else os.environ.get("QT_QPA_PLATFORM", "")) == "offscreen":
        # The offscreen platform has no swap chain; rerun on the real one.
        env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
        env["QT_QPA_PLATFORM"] = "windows"
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               f"{__file__}::test_demo_viewport_draws_and_orbits"],
                              env=env, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
        return
    app = app or QtWidgets.QApplication([])

    host = NativeViewportHost.demo()
    frame = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(host.container)
    frame.resize(320, 240)
    frame.show()
    try:
        assert pump(app, lambda: host.stats()["frames_rendered"] > 0)
        assert host.stats()["backend"] == "D3D12"
        image = host.viewport.capture()
        assert image is not None and image.shape[2] == 4
        rgb = image[..., :3].astype(int)
        sphere = (rgb[..., 0] > rgb[..., 2] + 40) & (rgb[..., 0] > 120)
        assert sphere.sum() > 500          # the orange sphere fills part of the frame
        assert rgb[:8, :8].mean() < 80     # dark sky in the corner

        # Left-drag orbits: the view re-renders and the sphere's shading moves.
        import shiboken6

        window = shiboken6.wrapInstance(int(host.viewport.window_address()), QtGui.QWindow)
        frames = host.stats()["frames_rendered"]
        start = QtCore.QPointF(window.width() / 2, window.height() / 2)

        def send(kind, pos, which, held):
            QtCore.QCoreApplication.sendEvent(window, QtGui.QMouseEvent(
                kind, pos, window.mapToGlobal(pos), which, held, QtCore.Qt.NoModifier))

        send(QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton, QtCore.Qt.LeftButton)
        for i in range(1, 9):
            send(QtCore.QEvent.MouseMove, start + QtCore.QPointF(10 * i, 0), QtCore.Qt.NoButton, QtCore.Qt.LeftButton)
        send(QtCore.QEvent.MouseButtonRelease, start + QtCore.QPointF(80, 0), QtCore.Qt.LeftButton, QtCore.Qt.NoButton)
        assert pump(app, lambda: host.stats()["frames_rendered"] > frames)
        orbited = host.viewport.capture()[..., :3].astype(int)
        assert np.abs(orbited - rgb).mean() > 1.0
    finally:
        host.release()
        frame.close()
