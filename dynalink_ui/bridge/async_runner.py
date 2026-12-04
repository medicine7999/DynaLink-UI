"""Asynchronous QThread evaluation runner and configurable DebounceController."""

from __future__ import annotations

import inspect
import time
import traceback
from typing import Any, Callable, Dict, Optional, Tuple

from PySide6 import QtCore

from dynalink_ui.bridge.base import BackendBridge

ParameterOverrides = Tuple[Tuple[str, str, Any], ...]

class DebounceController(QtCore.QObject):
    """Coalesces high-frequency UI parameter changes before dispatching to BackendBridge.

    Supports both:
      - Delayed dispatch (default 100 ms after last drag/edit event)
      - Immediate flush (e.g., on slider release / editingFinished)
    """

    flushed = QtCore.Signal(str, str, object)  # (node_id, param_name, value)

    def __init__(self, delay_ms: int = 100, parent: Optional[QtCore.QObject] = None) -> None:
        super().__init__(parent)
        self._delay_ms = max(0, int(delay_ms))
        self._pending: Dict[Tuple[str, str], Any] = {}
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush_now)

    @property
    def delay_ms(self) -> int:
        return self._delay_ms

    @delay_ms.setter
    def delay_ms(self, ms: int) -> None:
        self._delay_ms = max(0, int(ms))

    def schedule(self, node_id: str, param_name: str, value: Any, immediate: bool = False) -> None:
        """Queue a parameter change; triggers flush immediately if `immediate` or `delay_ms == 0`."""
        self._pending[(node_id, param_name)] = value
        if immediate or self._delay_ms == 0:
            self._timer.stop()
            self.flush_now()
        else:
            self._timer.start(self._delay_ms)

    def flush_now(self) -> None:
        """Immediately emit all pending coalesced parameter changes."""
        if not self._pending:
            return
        items = list(self._pending.items())
        self._pending.clear()
        for (node_id, param_name), val in items:
            self.flushed.emit(node_id, param_name, val)

    def cancel(self) -> None:
        self._timer.stop()
        self._pending.clear()


class _EvalWorker(QtCore.QThread):
    node_status = QtCore.Signal(str, str, str)  # (node_id, status, message)
    finished_result = QtCore.Signal(dict)

    def __init__(
        self,
        backend: BackendBridge,
        target_node_id: str,
        frame: int = 0,
        parent: Optional[QtCore.QObject] = None,
        overrides: ParameterOverrides = (),
        write_image: bool = False,
    ) -> None:
        super().__init__(parent)
        self._backend = backend
        self._target_node_id = target_node_id
        self._frame = frame
        self._overrides = overrides
        self._write_image = write_image

    def run(self) -> None:
        self.node_status.emit(self._target_node_id, "running", "")
        try:
            for node_id, name, value in self._overrides:
                self._backend.set_param(node_id, name, value)
            if self._write_image:
                result = self._backend.write_image(self._target_node_id, self._frame)
            elif "status_callback" in inspect.signature(self._backend.evaluate).parameters:
                result = self._backend.evaluate(
                    self._target_node_id,
                    self._frame,
                    status_callback=lambda nid, st, msg: self.node_status.emit(nid, st, msg),
                )
            else:
                result = self._backend.evaluate(self._target_node_id, self._frame)
        except Exception as exc:
            result = {
                "status": "error",
                "target_node_id": self._target_node_id,
                "error_node_id": self._target_node_id,
                "frame": self._frame,
                "vertex_count": 0,
                "face_count": 0,
                "eval_ms": 0.0,
                "error": f"{exc}\n{traceback.format_exc()}",
            }

        if result.get("status") == "ok":
            self.node_status.emit(self._target_node_id, "done", "")
        else:
            err_nid = result.get("error_node_id") or self._target_node_id
            self.node_status.emit(err_nid, "error", str(result.get("error", "Unknown error")))
        self.finished_result.emit(result)


class AsyncEvalRunner(QtCore.QObject):
    """Non-blocking QThread evaluation coordinator for all backends."""

    node_status_changed = QtCore.Signal(str, str, str)  # (node_id, running|done|error, msg)
    evaluation_started = QtCore.Signal(str, int)        # (target_node_id, frame)
    evaluation_finished = QtCore.Signal(dict)           # eval result dict

    def __init__(self, parent: Optional[QtCore.QObject] = None) -> None:
        super().__init__(parent)
        self._worker: Optional[_EvalWorker] = None
        self._queued: Optional[Tuple[BackendBridge, str, int, ParameterOverrides]] = None
        self._shutting_down = False

    @property
    def is_running(self) -> bool:
        # A worker counts as busy until its `finished` signal has been handled, not merely
        # until run() returns; otherwise a new worker could be launched in that gap.
        return self._worker is not None

    def submit(self, backend: BackendBridge, target_node_id: str, frame: int = 0,
               overrides: ParameterOverrides = (), *, write_image: bool = False) -> None:
        """Start async evaluation; if already running, keep only the latest queued request."""
        if self._shutting_down:
            return
        if self.is_running:
            if write_image:
                raise RuntimeError("Wait for the current evaluation to finish")
            self._queued = (backend, target_node_id, frame, overrides)
            return
        self._launch(backend, target_node_id, frame, overrides, write_image)

    def _launch(self, backend: BackendBridge, target_node_id: str, frame: int, overrides: ParameterOverrides,
                write_image: bool = False) -> None:
        self.evaluation_started.emit(target_node_id, frame)
        worker = _EvalWorker(backend, target_node_id, frame, parent=self, overrides=overrides, write_image=write_image)
        worker.node_status.connect(self.node_status_changed)
        worker.finished_result.connect(self._on_worker_result)
        # Bound method of a main-thread QObject → queued connection; sender() is the worker.
        worker.finished.connect(self._on_worker_thread_done)
        self._worker = worker
        worker.start()

    def _on_worker_result(self, result: Dict[str, Any]) -> None:
        self.evaluation_finished.emit(result)

    def discard_pending(self) -> None:
        """Drop the queued request while letting an active backend call finish."""
        self._queued = None

    @QtCore.Slot()
    def _on_worker_thread_done(self) -> None:
        worker = self.sender()
        if not isinstance(worker, _EvalWorker):
            return
        # Only delete the thread that actually finished, never a newer running one.
        worker.wait()
        worker.deleteLater()
        if self._worker is not worker:
            return
        self._worker = None
        if self._queued is not None and not self._shutting_down:
            nxt = self._queued
            self._queued = None
            self._launch(*nxt)

    def wait(self, timeout_ms: int = 10000) -> bool:
        """Block until the running evaluation and any queued one have finished.

        A queued request only starts when the worker's `finished` signal is delivered,
        so events are pumped between waits; otherwise a caller that quits right after
        wait() could tear down a QThread that is still evaluating on the GPU.
        """
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            worker = self._worker
            busy = worker is not None and worker.isRunning()
            if worker is None and self._queued is None:
                return True
            remaining_ms = int((deadline - time.monotonic()) * 1000.0)
            if remaining_ms <= 0:
                return False
            if busy:
                worker.wait(remaining_ms)
            QtCore.QCoreApplication.processEvents()

    def shutdown(self) -> None:
        """Drop queued work and block until the running worker thread has exited.

        Must be called after the event loop ends and before the runner is destroyed:
        destroying a QThread that is still running makes Qt call qFatal (0xC0000409).
        """
        self._shutting_down = True
        self._queued = None
        worker = self._worker
        if worker is not None:
            worker.wait()
