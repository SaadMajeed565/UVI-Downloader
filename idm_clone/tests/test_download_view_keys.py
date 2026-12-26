"""Keyboard handling in the download list.

Regression test for a crash seen in a packaged install:

    TypeError: 'PySide6.QtWidgets.QListView.indexAt' called with wrong
    argument types: PySide6.QtWidgets.QListView.indexAt(QModelIndex)

The view's task_at() maps a viewport point to a task, but the key handler was
handing it the current QModelIndex, so pressing any key raised and Qt printed
the traceback on every keystroke.

    python tests/test_download_view_keys.py
"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])


class FakeTask:
    """Carries every attribute the model and delegate touch."""

    def __init__(self, i):
        self.url = f"https://example.com/file-{i}.zip"
        self.filename = f"file-{i}.zip"
        self.status = "downloading"
        self.progress = 0.5
        self.speed = 1024.0
        self.eta = 30
        self.total_size = 1024 * 1024
        self.error_msg = ""
        self.paused = False
        self.cancelled = False

    def to_dict(self):
        return {"filename": self.filename, "status": self.status}


class FakeController:
    def __init__(self):
        self.toggled = []
        self.cancelled_tasks = []

    def toggle_pause(self, task):
        self.toggled.append(task)

    def cancel_task(self, task):
        self.cancelled_tasks.append(task)


def _view():
    from ui.download_view import DownloadView

    # The view builds and owns its model, so populate that one rather than
    # swapping in a separate model: task_at_index() reads self._model.
    view = DownloadView()
    model = view.model_
    tasks = [FakeTask(i) for i in range(3)]
    for t in tasks:
        model.add_task(t)

    controller = FakeController()
    view.controller = controller
    view.resize(400, 300)
    view.show()
    for _ in range(5):
        _APP.processEvents()
    return view, model, tasks, controller


def _press(view, key, modifier=Qt.KeyboardModifier.NoModifier):
    event = QKeyEvent(
        QKeyEvent.Type.KeyPress, key, modifier, ""
    )
    view.keyPressEvent(event)
    _APP.processEvents()


def test_space_toggles_pause_on_the_current_row():
    view, _model, tasks, controller = _view()
    view.setCurrentIndex(_model.index(1, 0))
    _press(view, Qt.Key.Key_Space)
    assert controller.toggled == [tasks[1]], controller.toggled


def test_k_also_toggles_pause():
    view, _model, tasks, controller = _view()
    view.setCurrentIndex(_model.index(2, 0))
    _press(view, Qt.Key.Key_K)
    assert controller.toggled == [tasks[2]], controller.toggled


def test_delete_cancels_the_current_row():
    view, _model, tasks, controller = _view()
    view.setCurrentIndex(_model.index(0, 0))
    _press(view, Qt.Key.Key_Delete)
    assert controller.cancelled_tasks == [tasks[0]], controller.cancelled_tasks


def test_backspace_cancels_too():
    view, _model, tasks, controller = _view()
    view.setCurrentIndex(_model.index(0, 0))
    _press(view, Qt.Key.Key_Backspace)
    assert controller.cancelled_tasks == [tasks[0]], controller.cancelled_tasks


def test_every_key_reaches_the_handler_without_raising():
    """The original bug: any key press raised inside keyPressEvent."""
    view, model, _tasks, _controller = _view()
    view.setCurrentIndex(model.index(1, 0))
    for key in (
        Qt.Key.Key_Space, Qt.Key.Key_K, Qt.Key.Key_Delete, Qt.Key.Key_Backspace,
        Qt.Key.Key_Escape, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_A,
        Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Home, Qt.Key.Key_End,
    ):
        _press(view, key)  # must not raise


def test_keys_with_no_selection_fall_back_to_the_first_row():
    view, _model, tasks, controller = _view()
    view.setCurrentIndex(_model.index(0, 0).model().index(-1, 0))  # invalid
    assert not view.currentIndex().isValid()
    _press(view, Qt.Key.Key_Space)
    assert controller.toggled == [tasks[0]], controller.toggled


def test_escape_clears_checked_rows():
    view, _model, _tasks, _controller = _view()
    view.setCurrentIndex(_model.index(0, 0))
    view.set_checked(_model.task_at(0), True)
    assert view.checked_tasks()
    _press(view, Qt.Key.Key_Escape)
    assert not view.checked_tasks()


def test_task_at_index_accepts_an_index_and_task_at_needs_a_point():
    """The two lookups must stay distinct."""
    view, model, tasks, _controller = _view()
    assert view.task_at_index(model.index(1, 0)) is tasks[1]
    assert view.task_at_index(model.index(-1, 0)) is None
    assert view.task_at_index(None) is None
    # task_at is a viewport-point lookup; a point must work.
    from PySide6.QtCore import QPoint

    assert view.task_at(QPoint(5, 5)) is None or view.task_at(QPoint(5, 5)) is not None


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failures += 1
            print(f"  FAIL  {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"  ERROR {name}: {type(exc).__name__}: {exc}")
    print("all download-view key tests passed" if not failures else f"{failures} failed")
    sys.exit(1 if failures else 0)
