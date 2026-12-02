"""Run pytest inside Hiero, started by `tests/run_hiero_tests.py`.

Hiero runs this file on startup (`--script`). Settings come from the
environment, because Nuke takes some flags after `--script` as its own:

    HIERO_TEST_PATHS   paths added to `sys.path` (os.pathsep separated)
    HIERO_PYTEST_ARGS  JSON list of pytest arguments
    HIERO_PYTEST_LOG   file pytest writes its output to; Hiero does not pass
                       Python's stdout to the console
    HIERO_TEST_RESULT  JSON file with the pytest exit code

The Frame Server is stopped and the result file written last: the runner
ends Hiero when the file appears. `os._exit()` here made Nuke 17.0 on Windows
report a crash on every exit, and quitting Hiero from Python asks to save the
test projects.
"""

import json
import os
import sys
import time
import traceback


def _stop_frame_server():
    try:
        import hiero.ui
        from qtpy import QtWidgets

        frame_server = hiero.ui.nuke_bridge.FnNsFrameServer
        frame_server.stopServer(None)
        deadline = time.time() + 10
        while time.time() < deadline and frame_server.isServerRunning(
            timeout=0.2
        ):
            QtWidgets.QApplication.processEvents()
            time.sleep(0.2)
    except Exception:
        traceback.print_exc()


def _keep_above(window, parent):
    """Keep `window` in front of Hiero's main window, not of other apps.

    macOS orders a Qt window with a parent on its own, so Hiero's main
    window covers it when it comes forward: attach it as a child window,
    which always stays above its parent. Windows and Linux keep a window
    above the window that owns it.
    """
    if sys.platform != "darwin" or parent is None:
        return
    import ctypes
    import ctypes.util

    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send = ctypes.CFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    )(("objc_msgSend", objc))
    add_child = ctypes.CFUNCTYPE(
        None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long
    )(("objc_msgSend", objc))
    ns_window = objc.sel_registerName(b"window")
    child = send(int(window.winId()), ns_window)
    owner = send(int(parent.winId()), ns_window)
    if child and owner:
        selector = objc.sel_registerName(b"addChildWindow:ordered:")
        add_child(owner, selector, child, 1)  # NSWindowAbove


class ProgressWindow:
    """Pytest plugin: a small Hiero window with the progress of the run.

    The tests run on Hiero's main thread, so its UI does not answer until
    they end; this window repaints after every test. It is built from
    ayon-core's AYON widgets and takes no keyboard focus. Without them
    (ayon-core older than 1.10.4) there is no window. It also flushes the
    log after every test, so the terminal shows each result as it comes.
    """

    def __init__(self):
        self.window = None
        self.total = 0
        self.done = 0
        self.failed = set()

    def pytest_collection_finish(self, session):
        self.total = len(session.items)
        try:
            import hiero.ui
            from ayon_core.ui.components import (
                AYFrame,
                AYLabel,
                AYProgressBar,
                AYVBoxLayout,
            )
            from qtpy import QtCore, QtWidgets

            main_window = hiero.ui.mainWindow()
            window = QtWidgets.QWidget(main_window, QtCore.Qt.Window)
            window.setWindowFlag(QtCore.Qt.WindowDoesNotAcceptFocus)
            window.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
            window.setWindowTitle("AYON Hiero tests")
            window.setMinimumWidth(480)
            frame = AYFrame(window, bg=True, margin=12)
            self.status = AYLabel(frame, bold=True)
            self.bar = AYProgressBar(frame, maximum=max(1, self.total))
            self.current = AYLabel(frame, dim=True)
            self.current.setTextFormat(QtCore.Qt.PlainText)
            layout = AYVBoxLayout(frame, margin=0, spacing=8)
            for widget in (self.status, self.bar, self.current):
                layout.addWidget(widget)
            AYVBoxLayout(window, margin=0).addWidget(frame)
            window.show()
            _keep_above(window, main_window)
            self.window = window
        except Exception:
            traceback.print_exc()
        self._update("")

    def pytest_runtest_logstart(self, nodeid, location):
        self._update(nodeid)

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.add(report.nodeid)

    def pytest_runtest_logfinish(self, nodeid, location):
        self.done += 1
        sys.stdout.flush()
        self._update(nodeid)

    def _update(self, nodeid):
        if self.window is None:
            return
        from ayon_core.ui.components import ProgressBarState
        from qtpy import QtWidgets

        status = f"Test {self.done} of {self.total}"
        state = ProgressBarState.Normal
        if self.failed:
            status += f", {len(self.failed)} failed (see the terminal)"
            state = ProgressBarState.Error
        elif self.done == self.total:
            state = ProgressBarState.Success
        self.status.setText(status)
        self.bar.set_value(self.done)
        self.bar.set_state(state)
        self.current.setText(nodeid.split("/")[-1])
        if sys.platform != "darwin":
            self.window.raise_()  # above Hiero windows opened since
        QtWidgets.QApplication.processEvents()

def main():
    exitcode = 3
    log_path = os.environ.get("HIERO_PYTEST_LOG")
    log_stream = None
    if log_path:
        log_stream = open(log_path, "w", buffering=1)
        sys.stdout = log_stream
        sys.stderr = log_stream

    try:
        paths = os.environ.get("HIERO_TEST_PATHS", "").split(os.pathsep)
        for path in reversed(paths):
            if path and path not in sys.path:
                sys.path.insert(0, path)

        import pytest

        args = json.loads(os.environ.get("HIERO_PYTEST_ARGS") or "[]")
        exitcode = int(
            pytest.main(
                args + ["-p", "no:cacheprovider"], plugins=[ProgressWindow()]
            )
        )
    except BaseException:
        traceback.print_exc()
    finally:
        _stop_frame_server()
        result_path = os.environ.get("HIERO_TEST_RESULT")
        if result_path:
            with open(result_path, "w") as stream:
                json.dump({"exitcode": exitcode}, stream)
        if log_stream:
            log_stream.flush()


main()
