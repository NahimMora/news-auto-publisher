import tkinter as tk
from tkinter import ttk, scrolledtext
import subprocess
import threading
import os
import re
import sys
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.news_filters import load_blocked_body_keywords, save_blocked_body_keywords


class ScriptRunner:
    def __init__(self, root):
        self.root = root
        self.root.title("HolaSalta - Panel de Control")
        self.root.geometry("980x900")
        self.root.resizable(True, True)

        # Colores
        self.bg_color = "#0f172a"
        self.panel_color = "#111827"
        self.card_color = "#1f2937"
        self.accent_color = "#14b8a6"
        self.accent_alt = "#f59e0b"
        self.button_hover = "#0ea5e9"
        self.success_color = "#22c55e"
        self.error_color = "#ef4444"
        self.muted_text = "#94a3b8"
        self.text_color = "#f8fafc"
        self.disabled_color = "#334155"
        self.wpp_color = "#22c55e"
        self.x_color = "#0f172a"

        self.root.configure(bg=self.bg_color)
        self.running = False
        self.auto_run_enabled = False
        self.auto_run_interval = 3600  # segundos
        self.after_id = None

        # Base dir
        self.base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        self.scripts = [
            {
                "id": "scrape",
                "label": "Scrapear datos",
                "script": os.path.join(self.base_dir, "run_all.py"),
                "args": None,
                "color": "#38bdf8",
            },
            {
                "id": "web",
                "label": "Publicar sitio web",
                "script": os.path.join(self.base_dir, "pipeline", "publish_web.py"),
                "args": None,
                "color": "#6366f1",
            },
            {
                "id": "instagram",
                "label": "Subir a Instagram",
                "script": os.path.join(self.base_dir, "meta", "run_ig.py"),
                "args": None,
                "color": "#ec4899",
            },
            {
                "id": "facebook",
                "label": "Subir a Facebook",
                "script": os.path.join(self.base_dir, "meta", "run_fb.py"),
                "args": None,
                "color": "#3b82f6",
            },
            {
                "id": "wpp",
                "label": "Enviar WhatsApp",
                "script": os.path.join(self.base_dir, "meta", "run_wpp_x.py"),
                "args": ["--wpp"],
                "color": self.wpp_color,
            },
            {
                "id": "x",
                "label": "Publicar en X",
                "script": os.path.join(self.base_dir, "meta", "run_x.py"),
                "args": ["--x"],
                "color": "#111827",
            },
        ]

        self.script_vars = {}
        self.button_widgets = []
        self.check_widgets = []
        self.quick_widgets = []
        self.keyword_remove_buttons = []
        self.blocked_body_keywords = []

        self.setup_ui()
        self.load_keyword_tags(log_result=False)

    def toggle_auto_run(self):
        self.auto_run_enabled = not self.auto_run_enabled
        if self.auto_run_enabled:
            self.auto_btn.config(text="Detener auto-ejecucion", bg=self.error_color)
            self.schedule_next_run()
        else:
            self.auto_btn.config(text="Iniciar auto-ejecucion", bg=self.accent_alt)
            if self.after_id:
                self.root.after_cancel(self.after_id)
                self.after_id = None
            self.next_run_value.config(text="--:--")

    def schedule_next_run(self):
        if self.auto_run_enabled:
            if self.after_id:
                self.root.after_cancel(self.after_id)
            self.after_id = self.root.after(self.auto_run_interval * 1000, self.auto_execute)
            next_time = datetime.now() + timedelta(seconds=self.auto_run_interval)
            self.next_run_value.config(text=next_time.strftime("%H:%M:%S"))
            self.log(f"Proxima ejecucion: {next_time.strftime('%H:%M:%S')}", "INFO")

    def auto_execute(self):
        if self.running:
            self.log("Ya hay una ejecucion en curso, se omite esta iteracion", "WARNING")
            self.schedule_next_run()
            return

        self.log("Iniciando ejecucion automatica...", "INFO")
        self.run_selected()
        self.schedule_next_run()

    def setup_ui(self):
        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        # Header
        header = tk.Frame(self.root, bg=self.bg_color)
        header.pack(fill="x", padx=24, pady=(20, 10))

        title_label = tk.Label(
            header,
            text="HolaSalta",
            font=("Segoe UI", 26, "bold"),
            bg=self.bg_color,
            fg=self.text_color
        )
        title_label.pack(anchor="w")

        subtitle_label = tk.Label(
            header,
            text="Panel de control para scraping y publicaciones",
            font=("Segoe UI", 11),
            bg=self.bg_color,
            fg=self.muted_text
        )
        subtitle_label.pack(anchor="w")

        main_frame = tk.Frame(self.root, bg=self.bg_color)
        main_frame.pack(fill="both", expand=True, padx=24, pady=(10, 5))

        left_frame = tk.Frame(main_frame, bg=self.bg_color)
        left_frame.pack(side="left", fill="both", expand=True, padx=(0, 12))

        right_frame = tk.Frame(main_frame, bg=self.bg_color)
        right_frame.pack(side="right", fill="both", expand=True, padx=(12, 0))

        # Card: seleccion
        select_card = tk.Frame(left_frame, bg=self.card_color, bd=0, highlightthickness=1,
                               highlightbackground="#263042")
        select_card.pack(fill="x", pady=(0, 14))

        select_title = tk.Label(
            select_card,
            text="Seleccionar scripts",
            font=("Segoe UI", 12, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        select_title.pack(anchor="w", padx=16, pady=(14, 6))

        select_sub = tk.Label(
            select_card,
            text="Tilda lo que quieras ejecutar",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text
        )
        select_sub.pack(anchor="w", padx=16, pady=(0, 8))

        for script in self.scripts:
            var = tk.BooleanVar(value=True)
            self.script_vars[script["id"]] = var
            chk = tk.Checkbutton(
                select_card,
                text=script["label"],
                variable=var,
                font=("Segoe UI", 10, "bold"),
                bg=self.card_color,
                fg=self.text_color,
                activebackground=self.card_color,
                activeforeground=self.text_color,
                selectcolor=self.card_color,
                cursor="hand2"
            )
            chk._normal_bg = self.card_color
            chk._normal_fg = self.text_color
            chk.pack(anchor="w", padx=16, pady=4)
            self.check_widgets.append(chk)

        quick_select_frame = tk.Frame(select_card, bg=self.card_color)
        quick_select_frame.pack(anchor="w", padx=16, pady=(10, 14))

        btn_all = tk.Button(
            quick_select_frame,
            text="Todo",
            command=self.select_all_scripts,
            font=("Segoe UI", 9, "bold"),
            bg=self.accent_color,
            fg="white",
            relief="flat",
            cursor="hand2",
            width=10
        )
        btn_all._normal_bg = self.accent_color
        btn_all._normal_fg = "white"
        btn_all.pack(side="left", padx=(0, 8))
        self.quick_widgets.append(btn_all)

        btn_none = tk.Button(
            quick_select_frame,
            text="Ninguno",
            command=self.clear_all_scripts,
            font=("Segoe UI", 9, "bold"),
            bg=self.disabled_color,
            fg=self.text_color,
            relief="flat",
            cursor="hand2",
            width=10
        )
        btn_none._normal_bg = self.disabled_color
        btn_none._normal_fg = self.text_color
        btn_none.pack(side="left")
        self.quick_widgets.append(btn_none)

        run_select_frame = tk.Frame(select_card, bg=self.card_color)
        run_select_frame.pack(fill="x", padx=16, pady=(0, 14))

        run_selected_btn = tk.Button(
            run_select_frame,
            text="Ejecutar seleccionados",
            command=self.run_selected,
            font=("Segoe UI", 11, "bold"),
            bg=self.success_color,
            fg="white",
            relief="flat",
            cursor="hand2",
            height=2
        )
        run_selected_btn._normal_bg = self.success_color
        run_selected_btn._normal_fg = "white"
        run_selected_btn.pack(fill="x")
        self.quick_widgets.append(run_selected_btn)

        # Card: acciones rapidas
        actions_card = tk.Frame(left_frame, bg=self.card_color, bd=0, highlightthickness=1,
                                highlightbackground="#263042")
        actions_card.pack(fill="x", pady=(0, 14))

        actions_title = tk.Label(
            actions_card,
            text="Acciones rapidas",
            font=("Segoe UI", 12, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        actions_title.pack(anchor="w", padx=16, pady=(14, 6))

        actions_grid = tk.Frame(actions_card, bg=self.card_color)
        actions_grid.pack(fill="x", padx=16, pady=(0, 16))

        for idx, script in enumerate(self.scripts):
            btn = tk.Button(
                actions_grid,
                text=script["label"],
                command=lambda s=script: self.run_single(s),
                font=("Segoe UI", 10, "bold"),
                bg=script["color"],
                fg="white",
                relief="flat",
                cursor="hand2",
                height=2
            )
            btn._normal_bg = script["color"]
            btn._normal_fg = "white"
            row = idx // 2
            col = idx % 2
            btn.grid(row=row, column=col, padx=6, pady=6, sticky="ew")
            self.button_widgets.append(btn)

        actions_grid.grid_columnconfigure(0, weight=1)
        actions_grid.grid_columnconfigure(1, weight=1)

        run_all_btn = tk.Button(
            actions_card,
            text="Ejecutar todo (completo)",
            command=self.run_all,
            font=("Segoe UI", 11, "bold"),
            bg=self.accent_color,
            fg="white",
            relief="flat",
            cursor="hand2",
            height=2
        )
        run_all_btn._normal_bg = self.accent_color
        run_all_btn._normal_fg = "white"
        run_all_btn.pack(fill="x", padx=16, pady=(0, 16))
        self.run_all_btn = run_all_btn

        # Card: auto ejecucion
        auto_card = tk.Frame(right_frame, bg=self.card_color, bd=0, highlightthickness=1,
                             highlightbackground="#263042")
        auto_card.pack(fill="x", pady=(0, 14))

        auto_title = tk.Label(
            auto_card,
            text="Auto ejecucion",
            font=("Segoe UI", 12, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        auto_title.pack(anchor="w", padx=16, pady=(14, 6))

        auto_desc = tk.Label(
            auto_card,
            text="Programa la ejecucion automatica de los seleccionados",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text
        )
        auto_desc.pack(anchor="w", padx=16, pady=(0, 8))

        auto_controls = tk.Frame(auto_card, bg=self.card_color)
        auto_controls.pack(fill="x", padx=16, pady=(0, 10))

        interval_label = tk.Label(
            auto_controls,
            text="Intervalo",
            font=("Segoe UI", 9, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        interval_label.grid(row=0, column=0, sticky="w")

        self.interval_var = tk.StringVar(value="60")
        interval_combo = ttk.Combobox(
            auto_controls,
            textvariable=self.interval_var,
            values=["30", "60", "90", "120", "180"],
            width=8,
            state="readonly"
        )
        interval_combo.grid(row=0, column=1, padx=8, sticky="w")
        interval_combo.bind("<<ComboboxSelected>>", self.on_interval_change)

        mins_label = tk.Label(
            auto_controls,
            text="minutos",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text
        )
        mins_label.grid(row=0, column=2, sticky="w")

        self.auto_btn = tk.Button(
            auto_card,
            text="Iniciar auto-ejecucion",
            command=self.toggle_auto_run,
            font=("Segoe UI", 10, "bold"),
            bg=self.accent_alt,
            fg="white",
            relief="flat",
            cursor="hand2",
            height=2
        )
        self.auto_btn._normal_bg = self.accent_alt
        self.auto_btn._normal_fg = "white"
        self.auto_btn.pack(fill="x", padx=16, pady=(4, 10))
        self.quick_widgets.append(self.auto_btn)

        next_run_frame = tk.Frame(auto_card, bg=self.card_color)
        next_run_frame.pack(fill="x", padx=16, pady=(0, 14))

        next_run_label = tk.Label(
            next_run_frame,
            text="Proxima ejecucion",
            font=("Segoe UI", 9, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        next_run_label.pack(side="left")

        self.next_run_value = tk.Label(
            next_run_frame,
            text="--:--",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text
        )
        self.next_run_value.pack(side="right")

        # Card: estado
        status_card = tk.Frame(right_frame, bg=self.card_color, bd=0, highlightthickness=1,
                               highlightbackground="#263042")
        status_card.pack(fill="x", pady=(0, 14))

        status_title = tk.Label(
            status_card,
            text="Estado",
            font=("Segoe UI", 12, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        status_title.pack(anchor="w", padx=16, pady=(14, 6))

        self.status_label = tk.Label(
            status_card,
            text="Listo para ejecutar",
            font=("Segoe UI", 10),
            bg=self.card_color,
            fg=self.muted_text
        )
        self.status_label.pack(anchor="w", padx=16, pady=(0, 14))

        # Card: filtro cuerpo
        filter_card = tk.Frame(right_frame, bg=self.card_color, bd=0, highlightthickness=1,
                               highlightbackground="#263042")
        filter_card.pack(fill="x", pady=(0, 14))

        filter_title = tk.Label(
            filter_card,
            text="Filtro de cuerpo",
            font=("Segoe UI", 12, "bold"),
            bg=self.card_color,
            fg=self.text_color
        )
        filter_title.pack(anchor="w", padx=16, pady=(14, 6))

        filter_desc = tk.Label(
            filter_card,
            text="Agrega nombres o frases como etiquetas. Si aparecen en el cuerpo, la noticia se omite.",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text,
            wraplength=360,
            justify="left"
        )
        filter_desc.pack(anchor="w", padx=16, pady=(0, 8))

        filter_input_row = tk.Frame(filter_card, bg=self.card_color)
        filter_input_row.pack(fill="x", padx=16, pady=(0, 8))

        self.keyword_entry = tk.Entry(
            filter_input_row,
            font=("Segoe UI", 10),
            bg="#0f172a",
            fg=self.text_color,
            insertbackground=self.text_color,
            relief="flat"
        )
        self.keyword_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.keyword_entry.bind("<Return>", self.add_keywords_from_entry)

        add_keyword_btn = tk.Button(
            filter_input_row,
            text="Agregar",
            command=self.add_keywords_from_entry,
            font=("Segoe UI", 9, "bold"),
            bg=self.accent_color,
            fg="white",
            relief="flat",
            cursor="hand2",
            width=10
        )
        add_keyword_btn._normal_bg = self.accent_color
        add_keyword_btn._normal_fg = "white"
        add_keyword_btn.pack(side="left", padx=(0, 8))
        self.quick_widgets.append(add_keyword_btn)
        self.add_keyword_btn = add_keyword_btn

        reload_keywords_btn = tk.Button(
            filter_input_row,
            text="Recargar",
            command=self.load_keyword_tags,
            font=("Segoe UI", 9, "bold"),
            bg=self.disabled_color,
            fg=self.text_color,
            relief="flat",
            cursor="hand2",
            width=10
        )
        reload_keywords_btn._normal_bg = self.disabled_color
        reload_keywords_btn._normal_fg = self.text_color
        reload_keywords_btn.pack(side="left")
        self.quick_widgets.append(reload_keywords_btn)
        self.reload_keywords_btn = reload_keywords_btn

        self.keyword_summary_label = tk.Label(
            filter_card,
            text="Etiquetas bloqueadas: 0",
            font=("Segoe UI", 9),
            bg=self.card_color,
            fg=self.muted_text
        )
        self.keyword_summary_label.pack(anchor="w", padx=16, pady=(0, 8))

        self.keyword_tags_frame = tk.Frame(filter_card, bg=self.card_color)
        self.keyword_tags_frame.pack(fill="x", padx=16, pady=(0, 8))

        filter_hint = tk.Label(
            filter_card,
            text="Consejo: puedes pegar varias separadas por coma.",
            font=("Segoe UI", 8),
            bg=self.card_color,
            fg="#64748b",
            wraplength=360,
            justify="left"
        )
        filter_hint.pack(anchor="w", padx=16, pady=(0, 14))

        # Log
        log_label = tk.Label(
            self.root,
            text="Registro de Actividad:",
            font=("Segoe UI", 11, "bold"),
            bg=self.bg_color,
            fg=self.text_color
        )
        log_label.pack(pady=(10, 5))

        self.log_text = scrolledtext.ScrolledText(
            self.root,
            height=12,
            width=110,
            font=("Consolas", 9),
            bg="#1c2833",
            fg="#ecf0f1",
            insertbackground="white",
            state="disabled"
        )
        self.log_text.pack(pady=5, padx=24, fill="both", expand=True)
        self.log_text.tag_configure("INFO", foreground="#e2e8f0")
        self.log_text.tag_configure("SUCCESS", foreground="#22c55e")
        self.log_text.tag_configure("WARNING", foreground="#f59e0b")
        self.log_text.tag_configure("ERROR", foreground="#ef4444")

        # Boton limpiar
        clear_btn = tk.Button(
            self.root,
            text="Limpiar Log",
            command=self.clear_log,
            font=("Segoe UI", 9),
            bg=self.disabled_color,
            fg=self.text_color,
            relief="flat",
            cursor="hand2"
        )
        clear_btn.pack(pady=5)
        clear_btn._normal_bg = self.disabled_color
        clear_btn._normal_fg = self.text_color
        self.quick_widgets.append(clear_btn)

    def log(self, message, level="INFO"):
        self.log_text.config(state="normal")
        time_str = datetime.now().strftime("%H:%M:%S")
        formatted_msg = f"[{time_str}] [{level}] {message}\n"
        self.log_text.insert(tk.END, formatted_msg, level)
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    def clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete(1.0, tk.END)
        self.log_text.config(state="disabled")
        self.log("Log limpiado", "INFO")

    def _parse_keywords_input(self, raw_text):
        return [item.strip() for item in re.split(r"[,;]+", raw_text or "") if item.strip()]

    def render_keyword_tags(self):
        for widget in self.keyword_tags_frame.winfo_children():
            widget.destroy()

        self.keyword_remove_buttons = []
        if not self.blocked_body_keywords:
            self.keyword_summary_label.config(text="Etiquetas bloqueadas: 0")
            empty_label = tk.Label(
                self.keyword_tags_frame,
                text="No hay etiquetas configuradas.",
                font=("Segoe UI", 9),
                bg=self.card_color,
                fg="#64748b"
            )
            empty_label.grid(row=0, column=0, sticky="w")
            return

        columns = 2
        for index, keyword in enumerate(self.blocked_body_keywords):
            row = index // columns
            col = index % columns

            tag_frame = tk.Frame(
                self.keyword_tags_frame,
                bg="#0f172a",
                highlightthickness=1,
                highlightbackground="#1f9d8f"
            )
            tag_frame.grid(row=row, column=col, padx=4, pady=4, sticky="w")

            tag_label = tk.Label(
                tag_frame,
                text=keyword,
                font=("Segoe UI", 9, "bold"),
                bg="#0f172a",
                fg="#ccfbf1"
            )
            tag_label.pack(side="left", padx=(10, 6), pady=6)

            remove_btn = tk.Button(
                tag_frame,
                text="x",
                command=lambda value=keyword: self.remove_keyword(value),
                font=("Segoe UI", 8, "bold"),
                bg="#134e4a",
                fg="#ccfbf1",
                relief="flat",
                cursor="hand2",
                width=2
            )
            remove_btn._normal_bg = "#134e4a"
            remove_btn._normal_fg = "#ccfbf1"
            remove_btn.pack(side="left", padx=(0, 6), pady=4)
            self.keyword_remove_buttons.append(remove_btn)

        self.keyword_summary_label.config(text=f"Etiquetas bloqueadas: {len(self.blocked_body_keywords)}")

    def load_keyword_tags(self, _event=None, log_result=True):
        self.blocked_body_keywords = load_blocked_body_keywords()
        self.render_keyword_tags()
        if log_result:
            self.log(f"Etiquetas recargadas: {len(self.blocked_body_keywords)}", "INFO")

    def _save_keyword_tags(self, keywords, action_label):
        self.blocked_body_keywords = save_blocked_body_keywords(keywords)
        self.render_keyword_tags()
        self.log(f"{action_label}. Total etiquetas: {len(self.blocked_body_keywords)}", "SUCCESS")

    def add_keywords_from_entry(self, _event=None):
        if self.running:
            return

        incoming = self._parse_keywords_input(self.keyword_entry.get())
        if not incoming:
            self.log("No hay etiquetas para agregar", "WARNING")
            return

        self._save_keyword_tags(self.blocked_body_keywords + incoming, "Etiquetas actualizadas")
        self.keyword_entry.delete(0, tk.END)

    def remove_keyword(self, keyword):
        if self.running:
            return

        remaining = [item for item in self.blocked_body_keywords if item != keyword]
        self._save_keyword_tags(remaining, f"Etiqueta eliminada: {keyword}")

    def disable_buttons(self):
        for btn in self.button_widgets + self.check_widgets + self.quick_widgets + self.keyword_remove_buttons:
            self._set_widget_state(btn, "disabled")
        self.keyword_entry.config(state="disabled", disabledbackground=self.disabled_color, disabledforeground=self.muted_text)

    def enable_buttons(self):
        for btn in self.button_widgets + self.check_widgets + self.quick_widgets + self.keyword_remove_buttons:
            self._set_widget_state(btn, "normal")
        self.keyword_entry.config(state="normal", bg="#0f172a", fg=self.text_color, insertbackground=self.text_color)

    def _set_widget_state(self, widget, state):
        try:
            widget.config(state=state)
        except tk.TclError:
            return
        if isinstance(widget, (tk.Button, tk.Checkbutton)):
            if state == "disabled":
                widget.config(bg=self.disabled_color, fg=self.muted_text)
            else:
                bg = getattr(widget, "_normal_bg", None)
                fg = getattr(widget, "_normal_fg", None)
                if bg is not None:
                    widget.config(bg=bg)
                if fg is not None:
                    widget.config(fg=fg)

    def run_script(self, script_path, script_name, extra_args=None, manage_ui=True):
        if not os.path.exists(script_path):
            self.log(f"No se encontro {script_path}", "ERROR")
            return False

        if manage_ui:
            self.running = True
            self.status_label.config(text=f"Ejecutando: {script_name}", fg=self.accent_alt)
            self.log(f"Ejecutando {script_name}...", "INFO")
            self.disable_buttons()

        try:
            base_dir = os.path.dirname(script_path)
            cmd = ["python", script_path]
            if extra_args:
                cmd.extend(extra_args)

            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=base_dir
            )

            for line in process.stdout:
                if line.strip():
                    self.log(line.strip(), "INFO")

            process.stdout.close()
            return_code = process.wait()

            if return_code == 0:
                self.log(f"{script_name} completado", "SUCCESS")
                return True

            self.log(f"Error en {script_name} (Codigo {return_code})", "ERROR")
            return False

        except Exception as e:
            self.log(f"Excepcion en {script_name}: {str(e)}", "ERROR")
            return False
        finally:
            if manage_ui:
                self.running = False
                self.status_label.config(text="Listo para ejecutar", fg=self.muted_text)
                self.enable_buttons()

    def run_in_thread(self, func):
        thread = threading.Thread(target=func)
        thread.daemon = True
        thread.start()

    def on_interval_change(self, _event=None):
        try:
            minutes = int(self.interval_var.get())
        except ValueError:
            minutes = 60
            self.interval_var.set("60")
        self.auto_run_interval = minutes * 60
        if self.auto_run_enabled:
            self.schedule_next_run()

    def select_all_scripts(self):
        for var in self.script_vars.values():
            var.set(True)

    def clear_all_scripts(self):
        for var in self.script_vars.values():
            var.set(False)

    def get_selected_scripts(self):
        return [s for s in self.scripts if self.script_vars[s["id"]].get()]

    def run_single(self, script):
        if self.running:
            self.log("Ya hay una ejecucion en curso", "WARNING")
            return
        self.run_in_thread(lambda: self.run_script(script["script"], script["label"], script["args"]))

    def execute_scripts(self, scripts, title):
        if not scripts:
            self.log("No hay scripts seleccionados", "WARNING")
            return

        self.running = True
        self.status_label.config(text=f"Ejecutando: {title}", fg=self.accent_alt)
        self.disable_buttons()
        self.log("=" * 40, "INFO")
        self.log(f"Iniciando {title}...", "INFO")
        self.log("=" * 40, "INFO")

        success = 0
        for script in scripts:
            if self.run_script(script["script"], script["label"], script["args"], manage_ui=False):
                success += 1

        self.log("=" * 40, "INFO")
        level = "SUCCESS" if success == len(scripts) else "WARNING"
        self.log(f"Completado: {success}/{len(scripts)} exitosos", level)
        self.log("=" * 40, "INFO")
        self.status_label.config(text="Listo para ejecutar", fg=self.muted_text)
        self.running = False
        self.enable_buttons()

    def run_selected(self):
        if self.running:
            self.log("Ya hay una ejecucion en curso", "WARNING")
            return
        scripts = self.get_selected_scripts()
        self.run_in_thread(lambda: self.execute_scripts(scripts, "ejecucion seleccionada"))

    def run_all(self):
        if self.running:
            self.log("Ya hay una ejecucion en curso", "WARNING")
            return
        self.run_in_thread(lambda: self.execute_scripts(self.scripts, "ejecucion completa"))


if __name__ == "__main__":
    root = tk.Tk()
    app = ScriptRunner(root)
    root.mainloop()
