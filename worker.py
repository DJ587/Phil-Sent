"""Background work. Labelling never runs on the interface thread (DECISIONS.md, "Fixed in the
earlier prototype"). It runs here through the contract call predict_records(texts,
batch_size, progress), one batch of BATCH_SIZE comments per call, so the analysis screen can
show the piles filling in and Cancel takes effect between batches. Every comment is labelled
independently of the others, so batching does not change any result; tests/app/test_m2.py
checks this path against the parity reference."""
from __future__ import annotations

import threading
import time
import traceback

from PySide6.QtCore import QObject, Signal, Slot

from app import constants as C


class ModelLoadWorker(QObject):
    loaded = Signal(object)          # (base LoadedModel, active LoadedModel, notice or "")
    failed = Signal(str, str)        # catalogue key, detail

    def __init__(self, path=None):
        super().__init__()
        self._path = path

    @Slot()
    def run(self):
        from app.lexicons import activate
        from app.model_loader import ModelLoadError, load_model, warm_up
        try:
            base = load_model(self._path)
            active, notice = activate(base)          # the user's slang and emoji lists, if any
            warm_up(active)                          # here, not in the user's first analysis
            self.loaded.emit((base, active, notice))
        except ModelLoadError as e:
            self.failed.emit(e.key, e.detail)
        except Exception:
            self.failed.emit("model.unexpected", traceback.format_exc())


class TaskWorker(QObject):
    """One slow, self-contained job off the interface thread: reading a file of comments or
    writing results. Nothing it touches is shared with the interface while it runs. A catalogue
    failure is passed on by key; anything unexpected becomes `unexpected_key`."""
    done = Signal(object)
    failed = Signal(str, str)            # catalogue key, detail

    def __init__(self, fn, args=(), unexpected_key: str = "analysis.failed"):
        super().__init__()
        self._fn, self._args, self._key = fn, tuple(args), unexpected_key

    @Slot()
    def run(self):
        from app.errors import ProgramError
        try:
            result = self._fn(*self._args)
        except ProgramError as e:
            self.failed.emit(e.key, e.detail)
            return
        except Exception:
            self.failed.emit(self._key, traceback.format_exc())
            return
        self.done.emit(result)


RAMP = (250, 500, 1000)


def batch_plan(total: int, batch_size: int = C.BATCH_SIZE):
    """(start, size) of each batch: three small batches first, then batch_size. The first
    batch on a new thread carries one-off costs that hold the interpreter lock, so a large
    first batch paused the window for about a quarter of a second (revision 1); small first
    batches also show the drawer filling sooner. Every comment is labelled independently, so the
    plan changes no result (the parity test runs batches of 777)."""
    start = 0
    for size in RAMP + (batch_size,) * max(1, -(-total // batch_size)):
        if start >= total:
            break
        size = min(size, batch_size)
        yield start, min(size, total - start)
        start += size


class LabelWorker(QObject):
    progress = Signal(int, int, float)   # done, total, comments per second
    # object, not list: a list signal is converted to Qt types and back when it crosses threads,
    # which for 75,000 records held the interface up for half a second (M5 performance test)
    batch = Signal(object)               # the records of the batch just finished
    finished = Signal(object)            # all records
    cancelled = Signal()
    failed = Signal(str, str)            # catalogue key, detail

    def __init__(self, model, texts: list[str], batch_size: int = C.BATCH_SIZE):
        super().__init__()
        self._model = model
        self._texts = texts
        self._bs = batch_size
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    @Slot()
    def run(self):
        t0 = time.perf_counter()
        out: list[dict] = []
        total = len(self._texts)
        try:
            for start, size in batch_plan(total, self._bs):
                if self._cancel.is_set():
                    self.cancelled.emit()
                    return
                chunk = self._texts[start:start + size]
                recs = self._model.predict_records(chunk, batch_size=size)
                out.extend(recs)
                self.batch.emit(recs)
                done = len(out)
                self.progress.emit(done, total, done / max(time.perf_counter() - t0, 1e-9))
        except Exception:
            self.failed.emit("analysis.failed", traceback.format_exc())
            return
        if self._cancel.is_set():
            self.cancelled.emit()
            return
        self.finished.emit(out)
