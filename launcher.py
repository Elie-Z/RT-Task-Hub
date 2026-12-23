"""The launcher: updates RTEM Task Hub if needed, then starts it.

This is the program that users open. It is packaged on its own, without Qt, so it
must not import anything from taskhub that uses PySide6.
"""

import ctypes
import logging
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import messagebox, ttk

from taskhub import APP_NAME, single_instance, updater
from taskhub.config import data_directory

_START_TIMEOUT_SECONDS = 60
_READING_SECONDS = 1.5  # how long a message stays that the user should notice

log = logging.getLogger("launcher")


class LauncherWindow:
    """A small progress window. The work runs in a thread, so it stays responsive."""

    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.resizable(False, False)
        self.root.configure(bg="#0E1E2A", padx=28, pady=22)
        try:
            self.root.iconbitmap(sys.executable)
        except tk.TclError:
            pass  # only the window icon is missing

        tk.Label(
            self.root, text=APP_NAME, bg="#0E1E2A", fg="#F3EEE8", font=("Bahnschrift", 17, "bold")
        ).pack(anchor="w")
        self._status = tk.Label(
            self.root, bg="#0E1E2A", fg="#A9B9C6", font=("Segoe UI", 10), width=46, anchor="w"
        )
        self._status.pack(anchor="w", pady=(4, 12))
        style = ttk.Style()
        style.theme_use("clam")  # the Windows style ignores colours
        style.configure(
            "Horizontal.TProgressbar",
            background="#FED140",
            lightcolor="#FED140",
            darkcolor="#FED140",
            troughcolor="#2B3E4E",
            bordercolor="#2B3E4E",
        )
        self._bar = ttk.Progressbar(self.root, length=370)
        self._bar.pack(fill="x")
        self._show("Starting…", None)

        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() - self.root.winfo_reqwidth()) // 2
        y = (self.root.winfo_screenheight() - self.root.winfo_reqheight()) // 3
        self.root.geometry(f"+{x}+{y}")
        self._messages: queue.Queue[tuple[str, float | None] | None] = queue.Queue()

    def run(self, work: Callable[[updater.Report], str | None]) -> str | None:
        """Show the progress of `work` and return its result.

        Closing the window stops the launcher. That is safe at any moment, because
        an unfinished update is never used.
        """
        result: list[str | None] = []

        def run_work() -> None:
            try:
                result.append(work(lambda *message: self._messages.put(message)))
            except Exception as error:
                log.exception("Unexpected error")
                result.append(f"Something went wrong.\n\n{error}")
            self._messages.put(None)

        threading.Thread(target=run_work, daemon=True).start()
        self._poll()
        self.root.mainloop()
        return result[0] if result else None

    def _poll(self) -> None:
        while not self._messages.empty():
            message = self._messages.get()
            if message is None:
                self.root.destroy()
                return
            self._show(*message)
        self.root.after(50, self._poll)

    def _show(self, text: str, fraction: float | None) -> None:
        self._status.config(text=text)
        if fraction is None:
            self._bar.config(mode="indeterminate")
            self._bar.start(12)
        else:
            self._bar.stop()
            self._bar.config(mode="determinate", value=fraction * 100)


def update_and_start(apps: Path, report: updater.Report) -> str | None:
    """Update if needed and start the application. Returns an error to show, if any."""
    installed = updater.installed_versions(apps)
    if not installed:
        return f"The program files are missing. Please install {APP_NAME} again. Your data is safe."
    version = installed[0]
    problem = None

    report("Checking for updates…", None)
    try:
        release = updater.fetch_latest_release()
        if updater.parse_version(release.version) > updater.parse_version(version):
            log.info("Updating %s to %s", version, release.version)
            report(f"Version {release.version} is available.", None)
            time.sleep(_READING_SECONDS)
            updater.install_update(apps, release, report)
            version = release.version
            log.info("Updated to %s", version)
            report(f"Updated to version {version}. Starting…", None)
        else:
            log.info("Version %s is up to date", version)
            report(f"Version {version} is up to date. Starting…", None)
    except updater.OfflineError as error:
        log.info("Offline: %s", error)
        report(f"No internet connection. Starting version {version}…", None)
        time.sleep(_READING_SECONDS)
    except updater.UpdateError as error:
        log.error("Update failed: %s", error)
        problem = (
            f"{APP_NAME} could not be updated, so version {version} was started instead. "
            f"It will try again next time.\n\n{error}"
        )
        report(f"The update did not work. Starting version {version}…", None)

    if not _start(apps / version / updater.APP_EXE):
        log.error("Version %s did not start", version)
        return f"{APP_NAME} version {version} did not start. Your data has not been changed."
    updater.remove_other_versions(apps, keep=version)
    return problem


def _start(app: Path) -> bool:
    """Start the application and wait until it is running."""
    process = subprocess.Popen([app], cwd=app.parent)
    deadline = time.monotonic() + _START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if single_instance.is_held(single_instance.app_lock()):
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.1)
    return False


def _set_up_log() -> None:
    folder = data_directory()
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        folder / "launcher.log", maxBytes=200_000, backupCount=1, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s"
    )


def _show_message(text: str, show: Callable[..., str]) -> None:
    root = tk.Tk()
    root.withdraw()
    show(APP_NAME, text, parent=root)
    root.destroy()


def main() -> int:
    if not getattr(sys, "frozen", False):
        print("The launcher only works in the packaged application. Run main.py instead.")
        return 1
    if not single_instance.acquire(single_instance.LAUNCHER_LOCK):
        return 0  # the first launcher is about to start the application
    _set_up_log()
    if single_instance.is_held(single_instance.app_lock()):
        log.info("Already open")
        _show_message(
            f"{APP_NAME} is already open. Look for it on the taskbar.", messagebox.showinfo
        )
        return 0

    # A packaged program passes its own library folder on to programs it starts,
    # which would make the application load the launcher's libraries.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    apps = Path(sys.executable).parent / "app"
    problem = LauncherWindow().run(lambda report: update_and_start(apps, report))
    if problem:
        _show_message(problem, messagebox.showwarning)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
