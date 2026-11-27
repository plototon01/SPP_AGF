"""Small Tkinter editor and build/run panel for S++ files."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


KEYWORDS = {
    "import", "declare", "function", "struct", "if", "else", "for", "while",
    "return", "run", "global", "attempt", "catch", "sabotage", "overwrite",
    "and", "or", "not", "true", "false", "nil",
}
TYPES = {"int", "float", "str", "bool", "path", "array", "undef", "var"}


class SppIDE:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("S++ IDE")
        self.root.geometry("1040x720")
        self.path: Path | None = None
        self.busy = False

        self._make_menu()
        self._make_toolbar()
        self._make_editor()
        self._make_build_panel()
        self._make_output()
        self.editor.bind("<<Modified>>", self._on_modified)
        self.editor.bind("<KeyRelease>", lambda _event: self._schedule_highlight())
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._update_title()

    def _make_menu(self) -> None:
        menu = tk.Menu(self.root)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Новый", accelerator="Ctrl+N", command=self.new_file)
        file_menu.add_command(label="Открыть…", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_command(label="Сохранить", accelerator="Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Сохранить как…", command=self.save_as)
        file_menu.add_separator()
        file_menu.add_command(label="Выход", command=self._close)
        menu.add_cascade(label="Файл", menu=file_menu)
        self.root.config(menu=menu)
        self.root.bind_all("<Control-n>", lambda _e: self.new_file())
        self.root.bind_all("<Control-o>", lambda _e: self.open_file())
        self.root.bind_all("<Control-s>", lambda _e: self.save_file())

    def _make_toolbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Button(bar, text="Новый", command=self.new_file).pack(side="left", padx=2)
        ttk.Button(bar, text="Открыть", command=self.open_file).pack(side="left", padx=2)
        ttk.Button(bar, text="Сохранить", command=self.save_file).pack(side="left", padx=2)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=7)
        self.build_button = ttk.Button(bar, text="Собрать", command=lambda: self._build(False))
        self.build_button.pack(side="left", padx=2)
        self.run_button = ttk.Button(bar, text="Собрать и запустить", command=lambda: self._build(True))
        self.run_button.pack(side="left", padx=2)
        self.status = ttk.Label(bar, text="Готово")
        self.status.pack(side="right")

    def _make_editor(self) -> None:
        frame = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        frame.pack(fill="both", expand=True)
        self.editor = tk.Text(frame, wrap="none", undo=True, font=("Consolas", 11),
                              background="#1e1e1e", foreground="#d4d4d4",
                              insertbackground="white", padx=8, pady=8,
                              tabs=("4c",))
        ybar = ttk.Scrollbar(frame, orient="vertical", command=self.editor.yview)
        xbar = ttk.Scrollbar(frame, orient="horizontal", command=self.editor.xview)
        self.editor.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        self.editor.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        for tag, color in (("keyword", "#569cd6"), ("type", "#4ec9b0"),
                           ("string", "#ce9178"), ("comment", "#6a9955"),
                           ("function", "#dcdcaa")):
            self.editor.tag_configure(tag, foreground=color)

    def _make_build_panel(self) -> None:
        panel = ttk.LabelFrame(self.root, text="Сборка", padding=6)
        panel.pack(fill="x", padx=8, pady=4)
        ttk.Label(panel, text="Компилятор:").grid(row=0, column=0, sticky="w")
        self.compiler = tk.StringVar(value="sppc")
        ttk.Entry(panel, textvariable=self.compiler).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(panel, text="Обзор…", command=self._choose_compiler).grid(row=0, column=2)
        ttk.Label(panel, text="C-компилятор:").grid(row=1, column=0, sticky="w", pady=(5, 0))
        self.cc = tk.StringVar(value=os.environ.get("CC", "gcc"))
        ttk.Entry(panel, textvariable=self.cc).grid(row=1, column=1, columnspan=2,
                                                    sticky="ew", padx=6, pady=(5, 0))
        ttk.Label(panel, text="Флаги GCC:").grid(row=2, column=0, sticky="w", pady=(5, 0))
        self.arguments = tk.StringVar(value="-O2")
        ttk.Entry(panel, textvariable=self.arguments).grid(row=2, column=1, columnspan=2,
                                                          sticky="ew", padx=6, pady=(5, 0))
        panel.columnconfigure(1, weight=1)

    def _make_output(self) -> None:
        frame = ttk.LabelFrame(self.root, text="Вывод компилятора", padding=5)
        frame.pack(fill="x", padx=8, pady=(2, 8))
        self.output = tk.Text(frame, height=7, wrap="word", font=("Consolas", 9), state="disabled")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        self.output.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    def _on_modified(self, _event: tk.Event) -> None:
        if self.editor.edit_modified():
            self._update_title()
            self.editor.edit_modified(False)

    def _schedule_highlight(self) -> None:
        if hasattr(self, "highlight_job"):
            self.root.after_cancel(self.highlight_job)
        self.highlight_job = self.root.after(120, self._highlight)

    def _highlight(self) -> None:
        text = self.editor.get("1.0", "end-1c")
        for tag in ("keyword", "type", "string", "comment", "function"):
            self.editor.tag_remove(tag, "1.0", "end")
        patterns = [
            ("comment", r"//[^\n]*|/\*[\s\S]*?\*/"),
            ("string", r'r?"(?:\\.|[^"\\])*"'),
            ("keyword", r"\b(?:" + "|".join(sorted(KEYWORDS)) + r")\b"),
            ("type", r"\b(?:" + "|".join(sorted(TYPES)) + r")\b"),
            ("function", r"\b[A-Za-z_]\w*(?=\s*\()"),
        ]
        for tag, pattern in patterns:
            for match in re.finditer(pattern, text):
                start = f"1.0+{match.start()}c"
                end = f"1.0+{match.end()}c"
                self.editor.tag_add(tag, start, end)

    def _update_title(self) -> None:
        name = self.path.name if self.path else "Новый файл"
        dirty = "*" if self.editor.edit_modified() else ""
        self.root.title(f"{dirty}{name} — S++ IDE")

    def _confirm_discard(self) -> bool:
        if not self.editor.edit_modified():
            return True
        answer = messagebox.askyesnocancel("Несохранённые изменения", "Сохранить изменения перед продолжением?")
        if answer is None:
            return False
        if answer:
            return self.save_file()
        return True

    def new_file(self) -> None:
        if self._confirm_discard():
            self.editor.delete("1.0", "end")
            self.path = None
            self.editor.edit_modified(False)
            self._update_title()

    def open_file(self) -> None:
        if not self._confirm_discard():
            return
        chosen = filedialog.askopenfilename(filetypes=[("S++ source", "*.spp"), ("All files", "*.*")])
        if not chosen:
            return
        try:
            self.path = Path(chosen)
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", self.path.read_text(encoding="utf-8"))
            self.editor.edit_modified(False)
            self._update_title()
            self._highlight()
        except OSError as exc:
            messagebox.showerror("Не удалось открыть файл", str(exc))

    def save_file(self) -> bool:
        if self.path is None:
            return self.save_as()
        try:
            with self.path.open("w", encoding="utf-8", newline="\n") as source_file:
                source_file.write(self.editor.get("1.0", "end-1c"))
            self.editor.edit_modified(False)
            self._update_title()
            return True
        except OSError as exc:
            messagebox.showerror("Не удалось сохранить файл", str(exc))
            return False

    def save_as(self) -> bool:
        chosen = filedialog.asksaveasfilename(defaultextension=".spp",
                                              filetypes=[("S++ source", "*.spp"), ("All files", "*.*")])
        if not chosen:
            return False
        self.path = Path(chosen)
        return self.save_file()

    def _choose_compiler(self) -> None:
        chosen = filedialog.askopenfilename(title="Выбрать spp-native",
                                            filetypes=[("Executable", "*.exe"), ("All files", "*.*")])
        if chosen:
            self.compiler.set(chosen)

    def _append_output(self, value: str) -> None:
        self.output.configure(state="normal")
        self.output.insert("end", value)
        self.output.see("end")
        self.output.configure(state="disabled")

    def _build(self, launch: bool) -> None:
        if self.busy:
            return
        if self.path is None and not self.save_as():
            return
        if self.editor.edit_modified() and not self.save_file():
            return
        assert self.path is not None
        project_root = Path(__file__).resolve().parents[1]
        try:
            source_rel = self.path.resolve().relative_to(project_root)
        except ValueError:
            messagebox.showerror("Файл вне проекта", "Сохраните файл внутри папки SPP-AGF, чтобы собрать его с AGF.")
            return
        compiler = self._resolve_tool(self.compiler.get(), project_root)
        cc = self._resolve_tool(self.cc.get(), project_root)
        if not compiler or not cc:
            messagebox.showerror("Не указан компилятор", "Укажите sppc и GCC.")
            return
        try:
            extra = shlex.split(self.arguments.get(), posix=(os.name != "nt"))
            if os.name == "nt":
                extra = [arg[1:-1] if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in "\"'" else arg
                         for arg in extra]
        except ValueError as exc:
            messagebox.showerror("Ошибка аргументов", str(exc))
            return
        build_dir = project_root / "build"
        build_dir.mkdir(exist_ok=True)
        output = build_dir / (self.path.stem + (".exe" if os.name == "nt" else ""))
        generated = build_dir / (self.path.stem + ".c")
        self.busy = True
        self.build_button.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.status.configure(text="Сборка…")
        self._append_output(f"\nСборка {source_rel} → {output.name}\n")
        threading.Thread(target=self._build_worker,
                         args=(project_root, str(compiler), str(cc), str(source_rel), generated,
                               output, extra, launch), daemon=True).start()

    @staticmethod
    def _resolve_tool(value: str, project_root: Path) -> str:
        value = value.strip().strip('"')
        if not value:
            return ""
        tool_path = Path(value)
        if tool_path.is_absolute():
            return str(tool_path)
        if "/" in value or "\\" in value:
            return str((project_root / tool_path).resolve())
        return shutil.which(value) or value

    def _build_worker(self, project_root: Path, sppc: str, cc: str, source_rel: str,
                      generated: Path, output: Path, extra: list[str], launch: bool) -> None:
        try:
            report = ""
            translate = [sppc, source_rel, "--allow-foreign", "--emit-c", str(generated)]
            result = subprocess.run(translate, cwd=project_root, text=True,
                                    capture_output=True, shell=False)
            report += result.stdout + result.stderr
            if result.returncode != 0:
                report += f"\nsppc завершился с кодом {result.returncode}.\n"
                self.root.after(0, self._finish_build, report, False)
                return

            sdl_include = os.environ.get("SDL2_INCLUDE", r"C:\msys64\ucrt64\include\SDL2")
            sdl_lib = os.environ.get("SDL2_LIB", r"C:\msys64\ucrt64\lib")
            sdl_bin = os.environ.get("SDL2_BIN", r"C:\msys64\ucrt64\bin")
            command = [cc, "-std=c99", *extra, "-Iinclude", f"-I{sdl_include}", str(generated),
                       "src/agf.c", f"-L{sdl_lib}", "-lmingw32", "-lSDL2main", "-lSDL2", "-o", str(output)]
            report += f"\n$ {' '.join(command)}\n"
            result = subprocess.run(command, cwd=project_root, text=True,
                                    capture_output=True, shell=False)
            report += result.stdout + result.stderr
            if result.returncode != 0:
                report += f"\nGCC завершился с кодом {result.returncode}.\n"
                self.root.after(0, self._finish_build, report, False)
                return
            dll = Path(sdl_bin) / "SDL2.dll"
            if dll.is_file():
                shutil.copy2(dll, output.parent / dll.name)
            report += f"\nСборка завершилась успешно: {output}\n"
            if launch:
                subprocess.Popen([str(output)], cwd=project_root, shell=False)
                report += "Программа запущена.\n"
            self.root.after(0, self._finish_build, report, True)
        except (OSError, subprocess.SubprocessError) as exc:
            self.root.after(0, self._finish_build, f"Ошибка запуска: {exc}\n", False)

    def _finish_build(self, report: str, success: bool) -> None:
        self._append_output(report)
        self.busy = False
        self.build_button.configure(state="normal")
        self.run_button.configure(state="normal")
        self.status.configure(text="Готово" if success else "Ошибка")

    def _close(self) -> None:
        if self._confirm_discard():
            self.root.destroy()


def main() -> None:
    root = tk.Tk()
    SppIDE(root)
    root.mainloop()


if __name__ == "__main__":
    main()
