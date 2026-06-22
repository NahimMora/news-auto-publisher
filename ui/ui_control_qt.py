import os
import re
import subprocess
import sys
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QPlainTextEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from utils.news_filters import load_blocked_body_keywords, save_blocked_body_keywords

SCRIPTS = [
    {
        "id": "scrape",
        "label": "Scrapear datos",
        "script": os.path.join(BASE_DIR, "run_all.py"),
        "args": [],
    },
    {
        "id": "web",
        "label": "Publicar sitio web",
        "script": os.path.join(BASE_DIR, "pipeline", "publish_web.py"),
        "args": [],
    },
    {
        "id": "instagram",
        "label": "Subir a Instagram",
        "script": os.path.join(BASE_DIR, "meta", "run_ig.py"),
        "args": [],
    },
    {
        "id": "facebook",
        "label": "Subir a Facebook",
        "script": os.path.join(BASE_DIR, "meta", "run_fb.py"),
        "args": [],
    },
    {
        "id": "wpp",
        "label": "Enviar WhatsApp",
        "script": os.path.join(BASE_DIR, "meta", "run_wpp_x.py"),
        "args": ["--wpp"],
    },
    {
        "id": "x",
        "label": "Publicar en X",
        "script": os.path.join(BASE_DIR, "meta", "run_x.py"),
        "args": ["--x"],
    },
]


def infer_script_progress(line, fallback_counter):
    match = re.search(r"(\d+)\s*/\s*(\d+)", line)
    if match:
        done = int(match.group(1))
        total = int(match.group(2))
        if total > 0 and done <= total:
            return int((done / total) * 100)

    lowered = line.lower()
    if "completado" in lowered or "finalizado ok" in lowered:
        return 100

    return min(95, int((fallback_counter / 120.0) * 100))


class ScriptWorker(QObject):
    log = Signal(str, str)
    status = Signal(str)
    overall_progress = Signal(int)
    script_progress = Signal(int)
    finished = Signal(int, int, bool)

    def __init__(self, scripts):
        super().__init__()
        self.scripts = scripts
        self._stop_requested = False
        self._current_process = None

    def stop(self):
        self._stop_requested = True
        if self._current_process and self._current_process.poll() is None:
            try:
                self._current_process.terminate()
            except Exception:
                pass

    def run(self):
        if not self.scripts:
            self.log.emit("No hay scripts seleccionados.", "WARNING")
            self.finished.emit(0, 0, False)
            return

        total = len(self.scripts)
        success_count = 0
        stopped = False

        self.log.emit("=" * 50, "INFO")
        self.log.emit("Iniciando ejecucion completa...", "INFO")
        self.log.emit("=" * 50, "INFO")
        self.overall_progress.emit(0)
        self.script_progress.emit(0)

        for idx, script in enumerate(self.scripts, start=1):
            if self._stop_requested:
                stopped = True
                self.log.emit("Ejecucion detenida por el usuario.", "WARNING")
                break

            name = script["label"]
            path = script["script"]
            args = script.get("args") or []

            self.status.emit(f"Ejecutando ({idx}/{total}): {name}")
            self.log.emit(f"Ejecutando {name}...", "INFO")
            self.overall_progress.emit(int(((idx - 1) / total) * 100))
            self.script_progress.emit(0)

            if not os.path.exists(path):
                self.log.emit(f"No se encontro {path}", "ERROR")
                continue

            cmd = [sys.executable, "-u", path] + args
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"

            try:
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    cwd=os.path.dirname(path),
                    env=env,
                )
                self._current_process = process
            except Exception as exc:
                self.log.emit(f"Excepcion en {name}: {exc}", "ERROR")
                continue

            line_counter = 0
            last_progress = 0
            try:
                while True:
                    if self._stop_requested:
                        stopped = True
                        try:
                            process.terminate()
                        except Exception:
                            pass
                        break

                    line = process.stdout.readline() if process.stdout else ""
                    if not line and process.poll() is not None:
                        break
                    if not line:
                        continue

                    clean = line.rstrip()
                    if not clean:
                        continue

                    line_counter += 1
                    self.log.emit(clean, "INFO")
                    last_progress = max(last_progress, infer_script_progress(clean, line_counter))
                    self.script_progress.emit(last_progress)
            finally:
                if process.stdout:
                    process.stdout.close()

            return_code = process.wait()
            self._current_process = None

            if stopped:
                self.log.emit(f"{name} detenido.", "WARNING")
                break

            if return_code == 0:
                success_count += 1
                self.script_progress.emit(100)
                self.overall_progress.emit(int((idx / total) * 100))
                self.log.emit(f"{name} completado", "SUCCESS")
            else:
                self.log.emit(f"Error en {name} (Codigo {return_code})", "ERROR")

        self.log.emit("=" * 50, "INFO")
        level = "SUCCESS" if success_count == total and not stopped else "WARNING"
        self.log.emit(f"Completado: {success_count}/{total} exitosos", level)
        self.log.emit("=" * 50, "INFO")
        self.finished.emit(success_count, total, stopped)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HolaSalta - Panel de Control")
        self.resize(1200, 900)

        self.worker_thread = None
        self.worker = None
        self.running = False
        self.auto_enabled = False
        self.next_run_dt = None

        self.auto_timer = QTimer(self)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.auto_execute)

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.refresh_next_run_label)
        self.tick_timer.start(1000)

        self.checkboxes = {}
        self.script_buttons = []
        self.quick_buttons = []
        self.keyword_remove_buttons = []
        self.blocked_body_keywords = []
        self.setStyleSheet(self.build_styles())
        self.build_ui()
        self.load_keyword_tags(log_result=False)
        self.log("Panel iniciado.", "INFO")

    def build_styles(self):
        return """
            QWidget {
                background-color: #0b1220;
                color: #e2e8f0;
                font-family: "Segoe UI";
                font-size: 12px;
            }
            QFrame#card {
                background-color: #111827;
                border: 1px solid #253347;
                border-radius: 12px;
            }
            QPushButton {
                border: none;
                border-radius: 10px;
                padding: 10px 14px;
                font-weight: 600;
                background-color: #334155;
                color: #f8fafc;
            }
            QPushButton:hover {
                background-color: #3f5168;
            }
            QPushButton:disabled {
                background-color: #1e293b;
                color: #64748b;
            }
            QProgressBar {
                border: 1px solid #334155;
                border-radius: 8px;
                text-align: center;
                background-color: #0f172a;
                height: 20px;
            }
            QProgressBar::chunk {
                border-radius: 8px;
                background-color: #14b8a6;
            }
            QPlainTextEdit {
                background-color: #0f172a;
                border: 1px solid #334155;
                border-radius: 10px;
                color: #e2e8f0;
                font-family: Consolas, "Courier New", monospace;
                font-size: 11px;
            }
            QCheckBox {
                spacing: 8px;
                padding: 4px 0;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
            }
            QCheckBox::indicator:unchecked {
                border: 1px solid #475569;
                border-radius: 4px;
                background: #0f172a;
            }
            QCheckBox::indicator:checked {
                border: 1px solid #14b8a6;
                border-radius: 4px;
                background: #14b8a6;
            }
            QSpinBox {
                background: #0f172a;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 4px 8px;
                min-height: 24px;
            }
        """

    def build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(12)

        title = QLabel("HolaSalta Control Panel")
        title_font = QFont()
        title_font.setPointSize(20)
        title_font.setBold(True)
        title.setFont(title_font)
        subtitle = QLabel("UI nativa con logs en tiempo real y progreso de ejecucion")
        subtitle.setStyleSheet("color: #94a3b8;")
        main_layout.addWidget(title)
        main_layout.addWidget(subtitle)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(12)
        main_layout.addLayout(top_layout, 1)

        left_card = QFrame()
        left_card.setObjectName("card")
        left_card_layout = QVBoxLayout(left_card)
        left_card_layout.setContentsMargins(14, 14, 14, 14)
        left_card_layout.setSpacing(10)

        scripts_title = QLabel("Scripts")
        scripts_title.setStyleSheet("font-weight: 700; font-size: 14px;")
        left_card_layout.addWidget(scripts_title)

        for script in SCRIPTS:
            chk = QCheckBox(script["label"])
            chk.setChecked(True)
            self.checkboxes[script["id"]] = chk
            left_card_layout.addWidget(chk)

        row_select = QHBoxLayout()
        btn_all = self.make_button("Seleccionar todo", "#0ea5e9", self.select_all)
        btn_none = self.make_button("Limpiar seleccion", "#334155", self.clear_selection)
        row_select.addWidget(btn_all)
        row_select.addWidget(btn_none)
        self.quick_buttons.extend([btn_all, btn_none])
        left_card_layout.addLayout(row_select)

        row_run = QHBoxLayout()
        self.btn_run_selected = self.make_button("Ejecutar seleccionados", "#16a34a", self.run_selected)
        self.btn_run_all = self.make_button("Ejecutar todo", "#2563eb", self.run_all)
        self.btn_stop = self.make_button("Detener", "#dc2626", self.stop_execution)
        self.btn_stop.setEnabled(False)
        row_run.addWidget(self.btn_run_selected)
        row_run.addWidget(self.btn_run_all)
        row_run.addWidget(self.btn_stop)
        self.quick_buttons.extend([self.btn_run_selected, self.btn_run_all, self.btn_stop])
        left_card_layout.addLayout(row_run)

        auto_title = QLabel("Auto-ejecucion")
        auto_title.setStyleSheet("font-weight: 700; font-size: 14px;")
        left_card_layout.addWidget(auto_title)

        auto_row = QHBoxLayout()
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(15, 360)
        self.interval_spin.setValue(60)
        self.interval_spin.setSuffix(" min")
        self.btn_toggle_auto = self.make_button("Iniciar auto", "#d97706", self.toggle_auto)
        auto_row.addWidget(self.interval_spin)
        auto_row.addWidget(self.btn_toggle_auto)
        self.quick_buttons.append(self.btn_toggle_auto)
        left_card_layout.addLayout(auto_row)

        self.next_run_label = QLabel("Proxima ejecucion: --:--:--")
        self.next_run_label.setStyleSheet("color: #94a3b8;")
        left_card_layout.addWidget(self.next_run_label)
        left_card_layout.addStretch(1)

        right_column = QWidget()
        right_column_layout = QVBoxLayout(right_column)
        right_column_layout.setContentsMargins(0, 0, 0, 0)
        right_column_layout.setSpacing(12)

        right_card = QFrame()
        right_card.setObjectName("card")
        right_card_layout = QVBoxLayout(right_card)
        right_card_layout.setContentsMargins(14, 14, 14, 14)
        right_card_layout.setSpacing(10)

        self.status_label = QLabel("Estado: Listo")
        self.status_label.setStyleSheet("font-weight: 700; font-size: 14px;")
        right_card_layout.addWidget(self.status_label)

        self.overall_progress_label = QLabel("Progreso general")
        right_card_layout.addWidget(self.overall_progress_label)
        self.overall_progress = QProgressBar()
        self.overall_progress.setValue(0)
        right_card_layout.addWidget(self.overall_progress)

        self.script_progress_label = QLabel("Progreso script actual")
        right_card_layout.addWidget(self.script_progress_label)
        self.script_progress = QProgressBar()
        self.script_progress.setValue(0)
        right_card_layout.addWidget(self.script_progress)

        summary_row = QHBoxLayout()
        self.summary_label = QLabel("Resultado: --")
        self.summary_label.setStyleSheet("color: #94a3b8;")
        self.btn_clear_log = self.make_button("Limpiar log", "#334155", self.clear_log)
        summary_row.addWidget(self.summary_label)
        summary_row.addStretch(1)
        summary_row.addWidget(self.btn_clear_log)
        self.quick_buttons.append(self.btn_clear_log)
        right_card_layout.addLayout(summary_row)

        filter_card = QFrame()
        filter_card.setObjectName("card")
        filter_layout = QVBoxLayout(filter_card)
        filter_layout.setContentsMargins(14, 14, 14, 14)
        filter_layout.setSpacing(10)

        filter_title = QLabel("Filtro de cuerpo")
        filter_title.setStyleSheet("font-weight: 700; font-size: 14px;")
        filter_layout.addWidget(filter_title)

        filter_desc = QLabel("Agrega nombres o frases como etiquetas. Si aparecen en el cuerpo, la noticia se omite.")
        filter_desc.setWordWrap(True)
        filter_desc.setStyleSheet("color: #94a3b8;")
        filter_layout.addWidget(filter_desc)

        input_row = QHBoxLayout()
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("Ej: Juan Perez, Maria Gomez")
        self.keyword_input.returnPressed.connect(self.add_keywords_from_input)
        input_row.addWidget(self.keyword_input, 1)

        self.btn_add_keyword = self.make_button("Agregar", "#14b8a6", self.add_keywords_from_input)
        self.btn_reload_keywords = self.make_button("Recargar", "#334155", self.load_keyword_tags)
        input_row.addWidget(self.btn_add_keyword)
        input_row.addWidget(self.btn_reload_keywords)
        self.quick_buttons.extend([self.btn_add_keyword, self.btn_reload_keywords])
        filter_layout.addLayout(input_row)

        self.keyword_summary = QLabel("Etiquetas bloqueadas: 0")
        self.keyword_summary.setStyleSheet("color: #94a3b8;")
        filter_layout.addWidget(self.keyword_summary)

        self.keyword_tags_container = QWidget()
        self.keyword_tags_layout = QGridLayout(self.keyword_tags_container)
        self.keyword_tags_layout.setContentsMargins(0, 0, 0, 0)
        self.keyword_tags_layout.setHorizontalSpacing(8)
        self.keyword_tags_layout.setVerticalSpacing(8)
        filter_layout.addWidget(self.keyword_tags_container)

        filter_hint = QLabel("Consejo: puedes pegar varias separadas por coma o Enter.")
        filter_hint.setWordWrap(True)
        filter_hint.setStyleSheet("color: #64748b; font-size: 11px;")
        filter_layout.addWidget(filter_hint)

        top_layout.addWidget(left_card, 0)
        right_column_layout.addWidget(right_card)
        right_column_layout.addWidget(filter_card)
        right_column_layout.addStretch(1)
        top_layout.addWidget(right_column, 1)

        log_card = QFrame()
        log_card.setObjectName("card")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(14, 14, 14, 14)
        log_layout.setSpacing(8)

        log_title = QLabel("Logs en tiempo real")
        log_title.setStyleSheet("font-weight: 700; font-size: 14px;")
        log_layout.addWidget(log_title)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.log_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        log_layout.addWidget(self.log_box, 1)

        main_layout.addWidget(log_card, 2)

    def make_button(self, text, color, callback):
        btn = QPushButton(text)
        btn.clicked.connect(callback)
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {color};
                color: #f8fafc;
                border: none;
                border-radius: 10px;
                padding: 10px 14px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background-color: {color};
                opacity: 0.9;
            }}
            QPushButton:disabled {{
                background-color: #1e293b;
                color: #64748b;
            }}
            """
        )
        return btn

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            child_layout = item.layout()
            if widget is not None:
                widget.deleteLater()
            elif child_layout is not None:
                self._clear_layout(child_layout)

    def _parse_keywords_input(self, raw_text):
        return [item.strip() for item in re.split(r"[,;\n]+", raw_text or "") if item.strip()]

    def _render_keyword_tags(self):
        self._clear_layout(self.keyword_tags_layout)
        self.keyword_remove_buttons = []

        if not self.blocked_body_keywords:
            empty = QLabel("No hay etiquetas configuradas.")
            empty.setStyleSheet("color: #64748b;")
            self.keyword_tags_layout.addWidget(empty, 0, 0)
            self.keyword_summary.setText("Etiquetas bloqueadas: 0")
            return

        columns = 3
        for index, keyword in enumerate(self.blocked_body_keywords):
            row = index // columns
            col = index % columns

            tag = QFrame()
            tag.setStyleSheet(
                """
                QFrame {
                    background-color: #0f172a;
                    border: 1px solid #1f9d8f;
                    border-radius: 14px;
                }
                """
            )
            tag_layout = QHBoxLayout(tag)
            tag_layout.setContentsMargins(10, 6, 6, 6)
            tag_layout.setSpacing(6)

            label = QLabel(keyword)
            label.setStyleSheet("color: #ccfbf1; font-weight: 600;")
            tag_layout.addWidget(label)

            remove_btn = QPushButton("x")
            remove_btn.setFixedWidth(24)
            remove_btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #134e4a;
                    color: #ccfbf1;
                    border: none;
                    border-radius: 10px;
                    padding: 2px 4px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #115e59;
                }
                QPushButton:disabled {
                    background-color: #1e293b;
                    color: #64748b;
                }
                """
            )
            remove_btn.clicked.connect(lambda _checked=False, value=keyword: self.remove_keyword(value))
            remove_btn.setEnabled(not self.running)
            self.keyword_remove_buttons.append(remove_btn)
            tag_layout.addWidget(remove_btn)

            self.keyword_tags_layout.addWidget(tag, row, col)

        self.keyword_summary.setText(f"Etiquetas bloqueadas: {len(self.blocked_body_keywords)}")

    def load_keyword_tags(self, log_result=True):
        self.blocked_body_keywords = load_blocked_body_keywords()
        self._render_keyword_tags()
        if log_result:
            self.log(f"Etiquetas recargadas: {len(self.blocked_body_keywords)}", "INFO")

    def _save_keyword_tags(self, keywords, action_label):
        self.blocked_body_keywords = save_blocked_body_keywords(keywords)
        self._render_keyword_tags()
        self.log(f"{action_label}. Total etiquetas: {len(self.blocked_body_keywords)}", "SUCCESS")

    def add_keywords_from_input(self):
        if self.running:
            return

        incoming = self._parse_keywords_input(self.keyword_input.text())
        if not incoming:
            self.log("No hay etiquetas para agregar.", "WARNING")
            return

        self._save_keyword_tags(self.blocked_body_keywords + incoming, "Etiquetas actualizadas")
        self.keyword_input.clear()

    def remove_keyword(self, keyword):
        if self.running:
            return

        remaining = [item for item in self.blocked_body_keywords if item != keyword]
        self._save_keyword_tags(remaining, f"Etiqueta eliminada: {keyword}")

    def log(self, message, level="INFO"):
        now = datetime.now().strftime("%H:%M:%S")
        line = f"[{now}] [{level}] {message}"
        self.log_box.appendPlainText(line)
        self.log_box.verticalScrollBar().setValue(self.log_box.verticalScrollBar().maximum())

    def clear_log(self):
        if self.running:
            return
        self.log_box.clear()
        self.log("Log limpiado.", "INFO")

    def select_all(self):
        if self.running:
            return
        for chk in self.checkboxes.values():
            chk.setChecked(True)

    def clear_selection(self):
        if self.running:
            return
        for chk in self.checkboxes.values():
            chk.setChecked(False)

    def selected_scripts(self):
        out = []
        for script in SCRIPTS:
            if self.checkboxes[script["id"]].isChecked():
                out.append(script)
        return out

    def set_running_state(self, running):
        self.running = running
        for chk in self.checkboxes.values():
            chk.setEnabled(not running)
        self.btn_run_selected.setEnabled(not running)
        self.btn_run_all.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.btn_clear_log.setEnabled(not running)
        self.interval_spin.setEnabled(not running)
        self.btn_toggle_auto.setEnabled(not running)
        self.keyword_input.setEnabled(not running)
        self.btn_add_keyword.setEnabled(not running)
        self.btn_reload_keywords.setEnabled(not running)
        for btn in self.keyword_remove_buttons:
            btn.setEnabled(not running)

    def start_worker(self, scripts):
        if self.running:
            self.log("Ya hay una ejecucion en curso.", "WARNING")
            return

        if not scripts:
            self.log("No hay scripts seleccionados.", "WARNING")
            return

        self.set_running_state(True)
        self.overall_progress.setValue(0)
        self.script_progress.setValue(0)
        self.status_label.setText("Estado: Ejecutando...")
        self.summary_label.setText("Resultado: en progreso...")

        self.worker_thread = QThread(self)
        self.worker = ScriptWorker(scripts)
        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.run)
        self.worker.log.connect(self.log)
        self.worker.status.connect(self.on_status)
        self.worker.overall_progress.connect(self.overall_progress.setValue)
        self.worker.script_progress.connect(self.script_progress.setValue)
        self.worker.finished.connect(self.on_finished)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self.worker.deleteLater)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)
        self.worker_thread.start()

    def run_selected(self):
        self.start_worker(self.selected_scripts())

    def run_all(self):
        self.start_worker(list(SCRIPTS))

    def stop_execution(self):
        if self.worker and self.running:
            self.log("Solicitando detencion...", "WARNING")
            self.worker.stop()

    def on_status(self, text):
        self.status_label.setText(f"Estado: {text}")

    def on_finished(self, success_count, total_count, stopped):
        self.set_running_state(False)
        self.status_label.setText("Estado: Listo")

        if stopped:
            self.summary_label.setText(f"Resultado: detenido ({success_count}/{total_count})")
            self.log("Ejecucion detenida por usuario.", "WARNING")
        elif success_count == total_count:
            self.summary_label.setText(f"Resultado: OK ({success_count}/{total_count})")
            self.log("Ejecucion finalizada correctamente.", "SUCCESS")
        else:
            self.summary_label.setText(f"Resultado: parcial ({success_count}/{total_count})")
            self.log("Ejecucion finalizada con errores parciales.", "WARNING")

        if self.auto_enabled:
            self.schedule_next_run()

    def toggle_auto(self):
        self.auto_enabled = not self.auto_enabled
        if self.auto_enabled:
            self.btn_toggle_auto.setText("Detener auto")
            self.log("Auto-ejecucion activada.", "INFO")
            self.schedule_next_run()
        else:
            self.btn_toggle_auto.setText("Iniciar auto")
            self.auto_timer.stop()
            self.next_run_dt = None
            self.next_run_label.setText("Proxima ejecucion: --:--:--")
            self.log("Auto-ejecucion detenida.", "INFO")

    def schedule_next_run(self):
        if not self.auto_enabled:
            return

        minutes = self.interval_spin.value()
        self.next_run_dt = datetime.now() + timedelta(minutes=minutes)
        delay_ms = max(1000, int((self.next_run_dt - datetime.now()).total_seconds() * 1000))
        self.auto_timer.start(delay_ms)
        self.next_run_label.setText(f"Proxima ejecucion: {self.next_run_dt.strftime('%H:%M:%S')}")
        self.log(f"Proxima ejecucion: {self.next_run_dt.strftime('%H:%M:%S')}", "INFO")

    def refresh_next_run_label(self):
        if not self.auto_enabled or not self.next_run_dt:
            return

        remaining = self.next_run_dt - datetime.now()
        if remaining.total_seconds() < 0:
            self.next_run_label.setText("Proxima ejecucion: iniciando...")
            return
        self.next_run_label.setText(
            f"Proxima ejecucion: {self.next_run_dt.strftime('%H:%M:%S')} ({int(remaining.total_seconds())}s)"
        )

    def auto_execute(self):
        if not self.auto_enabled:
            return
        if self.running:
            self.log("Se omite auto-ejecucion porque ya hay una corrida activa.", "WARNING")
            self.schedule_next_run()
            return
        self.log("Iniciando ejecucion automatica...", "INFO")
        self.start_worker(self.selected_scripts())

    def closeEvent(self, event):
        if self.running:
            response = QMessageBox.question(
                self,
                "Cerrar aplicacion",
                "Hay una ejecucion en curso. Deseas detenerla y salir?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if response == QMessageBox.No:
                event.ignore()
                return
            self.stop_execution()
        event.accept()


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
