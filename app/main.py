#!/usr/bin/env python3
"""Folder launcher for separate DJ/SDJ and raw-force CMJ reports."""

from __future__ import annotations

import subprocess
import sys
import threading
import webbrowser
from datetime import date
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app.utils import jump_report_stem, next_report_path, safe_filename


APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
CLI_MODULE = APP_DIR / "cli.py"
REPORTS_DIR = PROJECT_DIR / "reports"
DEFAULT_DATA_DIR = PROJECT_DIR / "data"
FEMACL_REFERENCE_DIR = DEFAULT_DATA_DIR / "references" / "cmj_femacl"
NO_REFERENCE = "No reference"
FEMACL_OPTION = "CMJ FemACL"
CUSTOM_CMJ_OPTION = "CMJ – custom reference folder"
DJ_REFERENCE_OPTIONS = {
    "DJ/SDJ – all": "all",
    "DJ/SDJ – women": "women",
    "DJ/SDJ – men": "men",
}


def session_reports(output_html: Path) -> list[Path]:
    """Mixed sessions retain the DJ HTML and open the CMJ PDF separately."""
    pdf = output_html.with_suffix('.pdf')
    companion = output_html.with_name(output_html.stem+'_cmj.pdf')
    paired_html = output_html.with_name(output_html.stem + '_cmj.html')
    if pdf.is_file() and paired_html.is_file() and output_html.is_file():
        return [output_html, pdf]
    reports = [pdf] if pdf.is_file() else ([output_html] if output_html.is_file() else [])
    if companion.is_file():
        reports.append(companion)
    return reports


class JumputilsApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Jumputils – Create report")
        self.root.resizable(False, False)

        initial_data = DEFAULT_DATA_DIR if DEFAULT_DATA_DIR.exists() else PROJECT_DIR
        self.folder_var = tk.StringVar(value=str(initial_data))
        self.subject_var = tk.StringVar()
        self.reference_var = tk.StringVar(value=NO_REFERENCE)
        self.cmj_reference_var = tk.StringVar()
        self.cmj_var = tk.BooleanVar(value=True)
        self.dj_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Select the measurement folder and enter a name.")

        frame = ttk.Frame(root, padding=22)
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="Jump reports · DJ / SDJ / CMJ", font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 18)
        )

        ttk.Label(frame, text="Measurement folder").grid(row=1, column=0, columnspan=2, sticky="w")
        folder_entry = ttk.Entry(frame, textvariable=self.folder_var, width=62)
        folder_entry.grid(row=2, column=0, sticky="ew", pady=(4, 14), padx=(0, 8))
        ttk.Button(frame, text="Browse…", command=self.choose_folder).grid(row=2, column=1, pady=(4, 14))

        ttk.Label(frame, text="Measured person").grid(row=3, column=0, columnspan=2, sticky="w")
        subject_entry = ttk.Entry(frame, textvariable=self.subject_var, width=62)
        subject_entry.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(4, 18))

        protocol_frame = ttk.Frame(frame)
        protocol_frame.grid(row=5, column=0, columnspan=2, sticky="w", pady=(0, 14))
        ttk.Label(protocol_frame, text="Report types").grid(row=0, column=0, sticky="w", pady=(0, 4))
        ttk.Checkbutton(protocol_frame, text="CMJ", variable=self.cmj_var).grid(row=1, column=0, sticky="w", padx=(0, 18))
        ttk.Checkbutton(protocol_frame, text="DJ/SDJ", variable=self.dj_var).grid(row=1, column=1, sticky="w")

        ttk.Label(frame, text="Reference group").grid(row=6, column=0, sticky="w")
        reference_menu = ttk.Combobox(
            frame, textvariable=self.reference_var, state="readonly",
            values=(NO_REFERENCE, *DJ_REFERENCE_OPTIONS, FEMACL_OPTION, CUSTOM_CMJ_OPTION),
        )
        reference_menu.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(4, 14))
        reference_menu.bind("<<ComboboxSelected>>", self.reference_changed)

        self.custom_reference_frame = ttk.Frame(frame)
        self.custom_reference_frame.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        self.custom_reference_frame.columnconfigure(0, weight=1)
        ttk.Entry(self.custom_reference_frame, textvariable=self.cmj_reference_var).grid(
            row=0, column=0, sticky="ew", padx=(0, 8)
        )
        ttk.Button(self.custom_reference_frame, text="Browse…", command=self.choose_cmj_reference).grid(row=0, column=1)
        self.custom_reference_frame.grid_remove()

        self.create_button = ttk.Button(frame, text="Create report", command=self.create_report)
        self.create_button.grid(row=9, column=0, columnspan=2, sticky="ew", ipady=5)

        ttk.Label(frame, textvariable=self.status_var, foreground="#53565a", wraplength=500).grid(
            row=10, column=0, columnspan=2, sticky="w", pady=(14, 0)
        )

        subject_entry.focus_set()
        root.bind("<Return>", lambda _event: self.create_report())

    def choose_folder(self) -> None:
        current = Path(self.folder_var.get().strip())
        initial = current if current.is_dir() else PROJECT_DIR
        selected = filedialog.askdirectory(title="Select measurement folder", initialdir=str(initial))
        if selected:
            self.folder_var.set(selected)

    def reference_changed(self, _event=None) -> None:
        choice = self.reference_var.get()
        if choice in DJ_REFERENCE_OPTIONS:
            self.dj_var.set(True)
        elif choice in (FEMACL_OPTION, CUSTOM_CMJ_OPTION):
            self.cmj_var.set(True)
        if choice == CUSTOM_CMJ_OPTION:
            self.custom_reference_frame.grid()
        else:
            self.custom_reference_frame.grid_remove()

    def choose_cmj_reference(self) -> None:
        current = Path(self.cmj_reference_var.get().strip() or PROJECT_DIR)
        selected = filedialog.askdirectory(title="Select CMJ reference folder",
                                           initialdir=str(current if current.is_dir() else PROJECT_DIR))
        if selected:
            self.cmj_reference_var.set(selected)

    def create_report(self) -> None:
        if self.create_button.instate(["disabled"]):
            return
        folder = Path(self.folder_var.get().strip())
        subject = self.subject_var.get().strip()
        cmj_selected = self.cmj_var.get()
        dj_selected = self.dj_var.get()

        if not folder.is_dir():
            messagebox.showerror("Folder not found", "Select an existing measurement folder.")
            return
        if not subject:
            messagebox.showerror("Name missing", "Enter the measured person's name.")
            return
        if not (cmj_selected or dj_selected):
            messagebox.showerror("Report type missing", "Select CMJ, DJ/SDJ, or both.")
            return
        reference = self.reference_var.get()
        dj_group = DJ_REFERENCE_OPTIONS.get(reference)
        cmj_directory = FEMACL_REFERENCE_DIR if reference == FEMACL_OPTION else None
        if reference == CUSTOM_CMJ_OPTION:
            folder_text = self.cmj_reference_var.get().strip()
            if not folder_text or not Path(folder_text).is_dir():
                messagebox.showerror("Reference folder missing", "Select an existing CMJ reference folder.")
                return
            cmj_directory = Path(folder_text)
        if (dj_group and not dj_selected) or (cmj_directory and not cmj_selected):
            messagebox.showerror("Report type missing", "Select the report type that matches the reference group.")
            return
        if not CLI_MODULE.is_file():
            messagebox.showerror("Program file missing", f"Could not find:\n{CLI_MODULE}")
            return

        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        output_html = next_report_path(REPORTS_DIR, jump_report_stem(subject, date.today()))

        command = [
            sys.executable,
            "-X", "utf8",
            "-m",
            "app.cli",
            str(folder),
            "--recursive",
            "--protocol",
            "auto" if cmj_selected and dj_selected else "cmj" if cmj_selected else "dj",
            "--subject",
            subject,
            "--output",
            str(output_html),
        ]
        if cmj_selected:
            command.extend(["--cmj-report", "performance", "--cmj-force-source", "csv", "--canonical-pdf-name"])
            if cmj_directory:
                command.extend(["--cmj-reference", str(cmj_directory)])
        if dj_group:
            command.extend(["--dj-reference-group", dj_group])

        self.create_button.configure(state="disabled")
        self.status_var.set("Creating report… This may take a moment.")
        threading.Thread(
            target=self._run_report,
            args=(command, output_html),
            daemon=True,
        ).start()

    def _run_report(self, command: list[str], output_html: Path) -> None:
        try:
            completed = subprocess.run(
                command,
                cwd=PROJECT_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except Exception as exc:
            self.root.after(0, self._report_failed, str(exc))
            return

        if completed.returncode == 0 and session_reports(output_html):
            notes = '\n'.join(line for line in completed.stdout.splitlines()
                              if line.startswith(('Skipped ', 'Warnings / skipped files:', ' - ')))
            self.root.after(0, self._report_finished, output_html, notes)
            return

        details = '\n\n'.join(part.strip() for part in (completed.stderr, completed.stdout) if part.strip())
        if not details:
            details = (
                "The report process exited without a text error.\n\n"
                f"Exit code: {completed.returncode}\n"
                f"Python: {sys.executable}\n"
                f"Project: {PROJECT_DIR}\n\n"
                "This can indicate a native library problem or a missing input file."
            )
        self.root.after(0, self._report_failed, details)

    def _report_finished(self, output_html: Path, notes: str = '') -> None:
        reports = session_reports(output_html)
        self.create_button.configure(state="normal")
        self.status_var.set(f"Created {len(reports)} report(s) in {output_html.parent}")
        for report in reports:
            webbrowser.open(report.resolve().as_uri())
        details = 'Reports saved to:\n'+'\n'.join(str(p) for p in reports)
        if notes:
            messagebox.showwarning('Reports created with analysis notes', details+'\n\n'+notes[:3000])
        else:
            messagebox.showinfo('Reports created', details)

    def _report_failed(self, details: str) -> None:
        self.create_button.configure(state="normal")
        self.status_var.set("Report creation failed.")
        messagebox.showerror("Could not create report", details[:4000])


def main() -> int:
    root = tk.Tk()
    JumputilsApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
