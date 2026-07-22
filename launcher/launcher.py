from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox
from urllib.request import urlopen


APP_HOST = "127.0.0.1"
APP_PORT = 8501
APP_URL = f"http://{APP_HOST}:{APP_PORT}"
STARTUP_TIMEOUT_SECONDS = 30.0


def project_root() -> Path:
    """
    Resolve the project root.

    When frozen, the EXE is expected to live directly inside
    C:\CarCalibrationAI. During development, this file lives in
    C:\CarCalibrationAI\launcher.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parent.parent


def port_is_open(host: str = APP_HOST, port: int = APP_PORT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def streamlit_is_ready() -> bool:
    try:
        with urlopen(APP_URL, timeout=1.0) as response:
            return 200 <= response.status < 500
    except Exception:
        return False


class CalibrationLauncher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()

        self.root_path = project_root()
        self.process: subprocess.Popen | None = None
        self.started_by_launcher = False
        self.start_in_progress = False

        self.title("Car Calibration AI")
        self.geometry("440x255")
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.on_exit)

        self.status_variable = tk.StringVar(value="Checking status...")
        self.detail_variable = tk.StringVar(value=str(self.root_path))

        self._build_ui()
        self.after(200, self.refresh_status)

    def _build_ui(self) -> None:
        title = tk.Label(
            self,
            text="Car Calibration AI",
            font=("Segoe UI", 18, "bold"),
        )
        title.pack(pady=(22, 5))

        subtitle = tk.Label(
            self,
            text="Local ME7 Calibration Workbench",
            font=("Segoe UI", 10),
        )
        subtitle.pack(pady=(0, 14))

        status_frame = tk.Frame(self)
        status_frame.pack(fill="x", padx=28)

        tk.Label(
            status_frame,
            text="Status:",
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")

        self.status_label = tk.Label(
            status_frame,
            textvariable=self.status_variable,
            font=("Segoe UI", 10),
        )
        self.status_label.pack(side="left", padx=(8, 0))

        detail = tk.Label(
            self,
            textvariable=self.detail_variable,
            font=("Segoe UI", 8),
            wraplength=380,
            justify="left",
        )
        detail.pack(fill="x", padx=28, pady=(8, 18))

        button_frame = tk.Frame(self)
        button_frame.pack(padx=22, pady=4)

        self.start_button = tk.Button(
            button_frame,
            text="Start Application",
            width=17,
            height=2,
            command=self.start_application,
        )
        self.start_button.grid(row=0, column=0, padx=5, pady=5)

        self.open_button = tk.Button(
            button_frame,
            text="Open Application",
            width=17,
            height=2,
            command=self.open_application,
        )
        self.open_button.grid(row=0, column=1, padx=5, pady=5)

        self.stop_button = tk.Button(
            button_frame,
            text="Stop Application",
            width=17,
            height=2,
            command=self.stop_application,
        )
        self.stop_button.grid(row=1, column=0, padx=5, pady=5)

        self.exit_button = tk.Button(
            button_frame,
            text="Exit",
            width=17,
            height=2,
            command=self.on_exit,
        )
        self.exit_button.grid(row=1, column=1, padx=5, pady=5)

    def required_paths(self) -> dict[str, Path]:
        return {
            "virtual environment Python": (
                self.root_path / ".venv" / "Scripts" / "python.exe"
            ),
            "Streamlit viewer": self.root_path / "app" / "viewer.py",
        }

    def validate_project(self) -> bool:
        missing = [
            f"{name}: {path}"
            for name, path in self.required_paths().items()
            if not path.is_file()
        ]

        if missing:
            messagebox.showerror(
                "Project files missing",
                "The launcher cannot start the application.\n\n"
                + "\n".join(missing),
            )
            return False

        return True

    def refresh_status(self) -> None:
        running = port_is_open()

        if running:
            self.status_variable.set("Running")
            self.status_label.configure(fg="green")
            self.start_button.configure(state="disabled")
            self.open_button.configure(state="normal")

            if self.started_by_launcher:
                self.stop_button.configure(state="normal")
                self.detail_variable.set(
                    f"Streamlit is running at {APP_URL}"
                )
            else:
                self.stop_button.configure(state="disabled")
                self.detail_variable.set(
                    f"An existing application is already using {APP_URL}. "
                    "This launcher will not stop that external process."
                )
        else:
            if self.start_in_progress:
                self.status_variable.set("Starting...")
                self.status_label.configure(fg="dark orange")
                self.start_button.configure(state="disabled")
            else:
                self.status_variable.set("Stopped")
                self.status_label.configure(fg="firebrick")
                self.start_button.configure(state="normal")

            self.open_button.configure(state="disabled")
            self.stop_button.configure(state="disabled")
            self.detail_variable.set(str(self.root_path))

            if self.process is not None and self.process.poll() is not None:
                self.process = None
                self.started_by_launcher = False

        self.after(1000, self.refresh_status)

    def start_application(self) -> None:
        if self.start_in_progress:
            return

        if port_is_open():
            self.open_application()
            return

        if not self.validate_project():
            return

        self.start_in_progress = True
        self.status_variable.set("Starting...")
        self.detail_variable.set("Launching Streamlit...")

        threading.Thread(
            target=self._start_worker,
            daemon=True,
        ).start()

    def _start_worker(self) -> None:
        python_executable = self.required_paths()[
            "virtual environment Python"
        ]
        viewer_path = self.required_paths()["Streamlit viewer"]

        log_directory = self.root_path / "audit" / "launcher"
        log_directory.mkdir(parents=True, exist_ok=True)
        log_path = log_directory / "streamlit.log"

        command = [
            str(python_executable),
            "-m",
            "streamlit",
            "run",
            str(viewer_path),
            "--server.address",
            APP_HOST,
            "--server.port",
            str(APP_PORT),
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ]

        creation_flags = 0
        startup_info = None

        if os.name == "nt":
            creation_flags = subprocess.CREATE_NO_WINDOW
            startup_info = subprocess.STARTUPINFO()
            startup_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW

        try:
            log_handle = log_path.open(
                "a",
                encoding="utf-8",
                buffering=1,
            )

            self.process = subprocess.Popen(
                command,
                cwd=str(self.root_path),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creation_flags,
                startupinfo=startup_info,
            )
            self.started_by_launcher = True

            deadline = time.time() + STARTUP_TIMEOUT_SECONDS

            while time.time() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError(
                        "Streamlit stopped during startup. "
                        f"Check {log_path}"
                    )

                if streamlit_is_ready():
                    self.start_in_progress = False
                    self.after(0, self.open_application)
                    return

                time.sleep(0.5)

            raise TimeoutError(
                "Streamlit did not become ready within "
                f"{STARTUP_TIMEOUT_SECONDS:.0f} seconds. "
                f"Check {log_path}"
            )

        except Exception as exc:
            self.start_in_progress = False
            self.started_by_launcher = False
            self.process = None

            self.after(
                0,
                lambda: messagebox.showerror(
                    "Application startup failed",
                    str(exc),
                ),
            )

    def open_application(self) -> None:
        if not port_is_open():
            messagebox.showwarning(
                "Application not running",
                "Start the application first.",
            )
            return

        webbrowser.open(APP_URL, new=2)

    def stop_application(self) -> None:
        if not self.started_by_launcher or self.process is None:
            messagebox.showinfo(
                "Cannot stop application",
                "This launcher did not start the current server.",
            )
            return

        process_id = self.process.pid

        try:
            if os.name == "nt":
                subprocess.run(
                    [
                        "taskkill",
                        "/PID",
                        str(process_id),
                        "/T",
                        "/F",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    check=False,
                )
            else:
                self.process.terminate()
                self.process.wait(timeout=5)

        finally:
            self.process = None
            self.started_by_launcher = False
            self.start_in_progress = False

    def on_exit(self) -> None:
        if self.started_by_launcher and self.process is not None:
            should_stop = messagebox.askyesno(
                "Exit Car Calibration AI",
                "Stop the local Streamlit server before exiting?",
            )

            if should_stop:
                self.stop_application()

        self.destroy()


if __name__ == "__main__":
    CalibrationLauncher().mainloop()
