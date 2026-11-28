"""Background execution so the interface stays responsive during processing."""

from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, Signal

from magsurvey.core.errors import MagSurveyError


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str, str)  # message, traceback
    progress = Signal(float, str)


class Worker(QRunnable):
    """Runs ``fn(*args, progress=callback, **kwargs)`` in the global thread pool.

    The function must not touch Qt widgets; results are delivered to the main
    thread through the ``finished`` signal. After a failure, ``expected`` tells
    whether it was a scientific/user error raised deliberately by the toolkit
    (a clear message suffices) or an unexpected exception (keep the traceback).
    """

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = WorkerSignals()
        self.expected = False

    def run(self) -> None:
        try:
            res = self.fn(*self.args, progress=lambda f, m="": self.signals.progress.emit(f, m), **self.kwargs)
        except Exception as exc:  # noqa: BLE001 - report every failure to the user
            self.expected = isinstance(exc, MagSurveyError)
            self.signals.failed.emit(str(exc), traceback.format_exc())
        else:
            self.signals.finished.emit(res)
