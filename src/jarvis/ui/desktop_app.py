from __future__ import annotations

import logging
import os
import sys
from typing import TYPE_CHECKING, Any


def ensure_dpi_logging_configured() -> None:
    if os.name == "nt":
        os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")

ensure_dpi_logging_configured()

from PySide6.QtCore import Qt, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QAction, QColor, QIcon, QPixmap  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from jarvis.application.factory import create_runtime  # noqa: E402
from jarvis.config import Settings  # noqa: E402
from jarvis.domain.events import Event, EventType  # noqa: E402
from jarvis.ui.desktop.autostart import AutostartManager  # noqa: E402
from jarvis.ui.desktop.core_widget import JarvisCoreWidget  # noqa: E402
from jarvis.ui.desktop.sparkline import MetricHudRow  # noqa: E402
from jarvis.ui.desktop.system_monitor import SystemMonitor  # noqa: E402
from jarvis.voice.controller import VoiceController  # noqa: E402

if TYPE_CHECKING:
    from jarvis.agents.runtime import AgentRuntime

logger = logging.getLogger("jarvis.ui.desktop_app")

DARK_STYLE = """
QMainWindow, QWidget#centralWidget {
    background-color: #050505;
    color: #ededed;
    font-family: 'Consolas', 'Segoe UI', sans-serif;
}

QFrame.hud-card {
    background-color: rgba(10, 10, 10, 0.75);
    border: 1px solid rgba(245, 158, 11, 0.2);
    border-radius: 10px;
}

QLabel {
    color: #ededed;
}

QLabel.title {
    font-weight: 700;
    font-size: 15px;
    letter-spacing: 1px;
    color: #ffb000;
    font-family: 'Consolas', monospace;
}

QLabel.status {
    color: #f59e0b;
    font-weight: 600;
    font-size: 11px;
    font-family: 'Consolas', monospace;
}

QPushButton.nav-btn {
    background-color: transparent;
    color: #a8a29e;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 8px 12px;
    font-family: 'Consolas', monospace;
    font-size: 12px;
    text-align: left;
}

QPushButton.nav-btn:hover {
    background-color: rgba(245, 158, 11, 0.12);
    color: #f59e0b;
    border: 1px solid rgba(245, 158, 11, 0.3);
}

QPushButton.nav-btn.active {
    background-color: rgba(245, 158, 11, 0.18);
    color: #ffb000;
    border: 1px solid #f59e0b;
    font-weight: bold;
}

QPushButton.mic-hud-btn {
    background-color: rgba(245, 158, 11, 0.12);
    color: #ffb000;
    border: 2px solid #f59e0b;
    border-radius: 22px;
    font-size: 18px;
    min-width: 44px;
    min-height: 44px;
}

QPushButton.mic-hud-btn:hover {
    background-color: #f59e0b;
    color: #050505;
}

QPushButton.send-hud-btn {
    background-color: #f59e0b;
    color: #050505;
    font-weight: 700;
    border: none;
    border-radius: 8px;
    padding: 8px 16px;
    font-family: 'Consolas', monospace;
    font-size: 13px;
}

QPushButton.send-hud-btn:hover {
    background-color: #d97706;
}

QLineEdit.hud-input {
    background-color: rgba(15, 15, 15, 0.85);
    border: 1px solid rgba(245, 158, 11, 0.3);
    border-radius: 8px;
    color: #fef3c7;
    padding: 10px 14px;
    font-family: 'Consolas', 'Segoe UI', monospace;
    font-size: 13px;
}

QLineEdit.hud-input:focus {
    border: 1px solid #f59e0b;
    background-color: rgba(20, 15, 10, 0.95);
}

QScrollArea, QTextEdit, QListWidget, QTableWidget {
    border: none;
    background: transparent;
    color: #ededed;
}

QTextEdit, QListWidget, QTableWidget {
    background-color: rgba(10, 10, 10, 0.5);
    border: 1px solid rgba(245, 158, 11, 0.15);
    border-radius: 8px;
    font-family: 'Consolas', monospace;
    font-size: 12px;
}
"""


class TaskWorker(QThread):
    """Background worker thread for running AgentRuntime tasks without blocking PySide6 UI."""

    finished_signal = Signal(dict)

    def __init__(self, runtime: AgentRuntime, command: str, is_voice: bool = False) -> None:
        super().__init__()
        self.runtime = runtime
        self.command = command
        self.is_voice = is_voice

    def run(self) -> None:
        try:
            res = self.runtime.run(self.command)
            summary = ""
            error = None
            task_state = "completed"
            if res and hasattr(res, "task") and res.task:
                summary = res.task.summary or ""
                error = res.task.error
                task_state = res.task.state.value if hasattr(res.task.state, "value") else str(res.task.state)
            elif res and hasattr(res, "tool_results"):
                outputs = [r.content for r in res.tool_results if r.content]
                summary = "\n".join(outputs)

            self.finished_signal.emit({
                "command": self.command,
                "summary": summary,
                "error": error,
                "state": task_state,
                "is_voice": self.is_voice,
            })
        except Exception as exc:
            logger.error("BACKGROUND_TASK_FAILED: %s", exc)
            self.finished_signal.emit({
                "command": self.command,
                "summary": "",
                "error": str(exc),
                "state": "failed",
                "is_voice": self.is_voice,
            })


class VoiceListenWorker(QThread):
    """Background worker thread for capturing microphone audio and STT transcription."""

    transcription_signal = Signal(str)

    def __init__(self, voice_controller: VoiceController) -> None:
        super().__init__()
        self.voice_controller = voice_controller

    def run(self) -> None:
        try:
            self.voice_controller.set_state("LISTENING")
            audio_data = self.voice_controller.stt.listen(timeout=self.voice_controller.settings.voice_max_record_seconds)
            self.voice_controller.set_state("TRANSCRIBING")
            command_text = self.voice_controller.stt.transcribe(audio_data).strip()
            self.transcription_signal.emit(command_text)
        except Exception as exc:
            logger.error("VOICE_LISTEN_WORKER_FAILED: %s", exc)
            self.voice_controller.set_state("READY")
            self.transcription_signal.emit("")


class JarvisDesktopWindow(QMainWindow):
    """Futuristic Animated Native Windows AI HUD Assistant Application Window."""

    def __init__(self, runtime: AgentRuntime, voice_controller: VoiceController | None = None) -> None:
        super().__init__()
        self.runtime = runtime
        self.voice_controller = voice_controller
        self.monitor = SystemMonitor()
        self.is_explicit_quit = False

        self.setWindowTitle("JARVIS — Native Windows Desktop AI HUD")
        self.resize(1024, 720)
        self.setMinimumSize(850, 600)
        self.setStyleSheet(DARK_STYLE)

        if self.voice_controller:
            orig_set_state = self.voice_controller.set_state
            def synced_set_state(st: str) -> None:
                orig_set_state(st)
                self.core_widget.set_state(st)
            self.voice_controller.set_state = synced_set_state

        self._init_ui()
        self._init_system_tray()
        self._init_event_subscriptions()
        self._init_metrics_timer()

    def _init_ui(self) -> None:
        central_widget = QWidget(self)
        central_widget.setObjectName("centralWidget")
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(8)

        # 1. Top HUD Header Bar
        header_card = QFrame()
        header_card.setProperty("class", "hud-card")
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(14, 8, 14, 8)

        brand_label = QLabel("JARVIS SYSTEM ONLINE")
        brand_label.setProperty("class", "title")

        self.header_status = QLabel("● SYSTEM ONLINE")
        self.header_status.setProperty("class", "status")

        self.header_metrics_summary = QLabel("CPU --%  RAM --%")
        self.header_metrics_summary.setStyleSheet("color: #a8a29e; font-family: 'Consolas', monospace; font-size: 11px;")

        header_layout.addWidget(brand_label)
        header_layout.addWidget(self.header_status)
        header_layout.addStretch()
        header_layout.addWidget(self.header_metrics_summary)
        root_layout.addWidget(header_card)

        # 2. Main Content Body (3-Column Layout: Left Nav | Center Views Stack | Right HUD Metrics)
        body_layout = QHBoxLayout()
        body_layout.setSpacing(10)

        # LEFT COLUMN: Compact Icon Navigation
        left_nav_card = QFrame()
        left_nav_card.setProperty("class", "hud-card")
        left_nav_card.setFixedWidth(150)
        nav_layout = QVBoxLayout(left_nav_card)
        nav_layout.setContentsMargins(6, 10, 6, 10)
        nav_layout.setSpacing(4)

        nav_title = QLabel("NAVIGATION")
        nav_title.setStyleSheet("color: #78716c; font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold; padding-left: 6px;")
        nav_layout.addWidget(nav_title)

        nav_items = [
            ("◉ Chat", 0),
            ("⚡ Tasks", 1),
            ("▣ Files", 2),
            ("◎ Browser", 3),
            (">_ Terminal", 4),
            ("▣ Desktop", 5),
            ("◉ Memory", 6),
            ("◌ System", 7),
            ("⚙ Settings", 8),
        ]

        self.nav_buttons: list[QPushButton] = []
        for text, idx in nav_items:
            btn = QPushButton(text)
            btn.setProperty("class", "nav-btn active" if idx == 0 else "nav-btn")
            btn.clicked.connect(lambda _, i=idx: self.switch_view(i))
            self.nav_buttons.append(btn)
            nav_layout.addWidget(btn)

        nav_layout.addStretch()
        body_layout.addWidget(left_nav_card)

        # CENTER COLUMN: Stacked Widget containing 9 Functional HUD Views
        self.views_stack = QStackedWidget(self)

        # Page 0: Main Chat HUD View (AI Core + Stepper + Floating Chat)
        chat_page = QWidget()
        chat_page_layout = QVBoxLayout(chat_page)
        chat_page_layout.setContentsMargins(0, 0, 0, 0)
        chat_page_layout.setSpacing(8)

        self.core_widget = JarvisCoreWidget(self)
        self.core_widget.state_changed.connect(self._on_core_state_changed)
        chat_page_layout.addWidget(self.core_widget, 3)

        self.task_stepper_card = QFrame()
        self.task_stepper_card.setProperty("class", "hud-card")
        self.task_stepper_card.setFixedHeight(75)
        stepper_layout = QVBoxLayout(self.task_stepper_card)
        stepper_layout.setContentsMargins(10, 6, 10, 6)

        stepper_header = QLabel("AUTONOMOUS TASK STEPPER")
        stepper_header.setStyleSheet("color: #f59e0b; font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold;")
        self.stepper_content = QLabel("NO ACTIVE TASK")
        self.stepper_content.setStyleSheet("color: #d6d3d1; font-family: 'Consolas', monospace; font-size: 11px;")

        stepper_layout.addWidget(stepper_header)
        stepper_layout.addWidget(self.stepper_content)
        chat_page_layout.addWidget(self.task_stepper_card)

        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setFixedHeight(120)

        self.chat_container = QWidget()
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(4, 4, 4, 4)
        self.chat_layout.setSpacing(6)
        self.chat_scroll.setWidget(self.chat_container)

        chat_page_layout.addWidget(self.chat_scroll, 1)
        self.views_stack.addWidget(chat_page)

        # Page 1: Tasks View
        tasks_page = QWidget()
        tasks_layout = QVBoxLayout(tasks_page)
        t_label = QLabel("⚡ TASKS & EXECUTION HISTORY")
        t_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.tasks_list = QListWidget()
        self.tasks_list.addItem("● Active Tasks: 0")
        self.tasks_list.addItem("✓ Completed Tasks: 0")
        tasks_layout.addWidget(t_label)
        tasks_layout.addWidget(self.tasks_list)
        self.views_stack.addWidget(tasks_page)

        # Page 2: Files View
        files_page = QWidget()
        files_layout = QVBoxLayout(files_page)
        f_label = QLabel("▣ WORKSPACE FILES & STORAGE")
        f_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.files_text = QTextEdit()
        self.files_text.setReadOnly(True)
        self.files_text.setText(f"Workspace Root: {self.runtime.settings.workspace_root}\nData Directory: {self.runtime.settings.data_dir}\n\nRecent Activity:\n- jarvis.sqlite3\n- config.json")
        files_layout.addWidget(f_label)
        files_layout.addWidget(self.files_text)
        self.views_stack.addWidget(files_page)

        # Page 3: Browser View
        browser_page = QWidget()
        browser_layout = QVBoxLayout(browser_page)
        b_label = QLabel("◎ BROWSER AUTOMATION STATUS")
        b_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.browser_text = QTextEdit()
        self.browser_text.setReadOnly(True)
        self.browser_text.setText(f"Playwright Engine: Ready\nHeadless Mode: {self.runtime.settings.browser_headless}\nUser Profile Protection: Active\nCDP Tunnel: Offline")
        browser_layout.addWidget(b_label)
        browser_layout.addWidget(self.browser_text)
        self.views_stack.addWidget(browser_page)

        # Page 4: Terminal View
        terminal_page = QWidget()
        terminal_layout = QVBoxLayout(terminal_page)
        term_label = QLabel(">_ TERMINAL LOGS & COMMAND HISTORY")
        term_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.terminal_output = QTextEdit()
        self.terminal_output.setReadOnly(True)
        self.terminal_output.setText("Jarvis Shell Runtime -- Command History Log\n----------------------------------------\n[system] AgentRuntime initialized cleanly.\n")
        terminal_layout.addWidget(term_label)
        terminal_layout.addWidget(self.terminal_output)
        self.views_stack.addWidget(terminal_page)

        # Page 5: Desktop View
        desktop_page = QWidget()
        desktop_layout = QVBoxLayout(desktop_page)
        d_label = QLabel("▣ DESKTOP WINDOW AUTOMATION")
        d_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.desktop_text = QTextEdit()
        self.desktop_text.setReadOnly(True)
        self.desktop_text.setText("Win32 Window Manager: Active\nApp Launcher: Calculator, Chrome, Explorer, Notepad\nWindow Reuse Protection: Enabled")
        desktop_layout.addWidget(d_label)
        desktop_layout.addWidget(self.desktop_text)
        self.views_stack.addWidget(desktop_page)

        # Page 6: Memory View
        memory_page = QWidget()
        memory_layout = QVBoxLayout(memory_page)
        m_label = QLabel("◉ MEMORY & PERSISTED CONTEXT")
        m_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.memory_text = QTextEdit()
        self.memory_text.setReadOnly(True)
        self.memory_text.setText("SQLite Persistent Store: Active\nSession Memories: 0\nUser Preferences: Preserved")
        memory_layout.addWidget(m_label)
        memory_layout.addWidget(self.memory_text)
        self.views_stack.addWidget(memory_page)

        # Page 7: System View
        system_page = QWidget()
        system_layout = QVBoxLayout(system_page)
        sys_label = QLabel("◌ DETAILED SYSTEM HARDWARE MONITOR")
        sys_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")
        self.system_details = QTextEdit()
        self.system_details.setReadOnly(True)
        system_layout.addWidget(sys_label)
        system_layout.addWidget(self.system_details)
        self.views_stack.addWidget(system_page)

        # Page 8: Settings View
        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        set_label = QLabel("⚙ JARVIS DESKTOP SETTINGS")
        set_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 13px;")

        self.chk_autostart = QCheckBox("Start Jarvis with Windows")
        self.chk_autostart.setChecked(AutostartManager.is_autostart_enabled())
        self.chk_autostart.toggled.connect(self._toggle_autostart)

        self.chk_voice = QCheckBox("Voice Interface Enabled")
        self.chk_voice.setChecked(self.runtime.settings.voice_enabled)

        settings_layout.addWidget(set_label)
        settings_layout.addWidget(self.chk_autostart)
        settings_layout.addWidget(self.chk_voice)
        settings_layout.addStretch()
        self.views_stack.addWidget(settings_page)

        body_layout.addWidget(self.views_stack, 1)

        # RIGHT COLUMN: System Monitor HUD Sparkline Graphs
        right_monitor_card = QFrame()
        right_monitor_card.setProperty("class", "hud-card")
        right_monitor_card.setFixedWidth(220)
        mon_layout = QVBoxLayout(right_monitor_card)
        mon_layout.setContentsMargins(8, 10, 8, 10)
        mon_layout.setSpacing(8)

        mon_title = QLabel("SYSTEM MONITOR")
        mon_title.setStyleSheet("color: #78716c; font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold; padding-left: 4px;")
        mon_layout.addWidget(mon_title)

        self.cpu_hud = MetricHudRow("CPU", "#f59e0b")
        self.ram_hud = MetricHudRow("RAM", "#3b82f6")
        self.gpu_hud = MetricHudRow("GPU", "#10b981")
        self.disk_hud = MetricHudRow("DISK", "#8b5cf6")
        self.net_hud = MetricHudRow("NET", "#ec4899")

        mon_layout.addWidget(self.cpu_hud)
        mon_layout.addWidget(self.ram_hud)
        mon_layout.addWidget(self.gpu_hud)
        mon_layout.addWidget(self.disk_hud)
        mon_layout.addWidget(self.net_hud)
        mon_layout.addStretch()

        body_layout.addWidget(right_monitor_card)
        root_layout.addLayout(body_layout, 1)

        # 3. Bottom Input Bar HUD
        input_card = QFrame()
        input_card.setProperty("class", "hud-card")
        input_layout = QHBoxLayout(input_card)
        input_layout.setContentsMargins(8, 6, 8, 6)
        input_layout.setSpacing(10)

        self.chat_input = QLineEdit()
        self.chat_input.setProperty("class", "hud-input")
        self.chat_input.setPlaceholderText("Ask Jarvis anything or type a command...")
        self.chat_input.returnPressed.connect(self.handle_typed_send)

        self.mic_btn = QPushButton("🎙")
        self.mic_btn.setProperty("class", "mic-hud-btn")
        self.mic_btn.setToolTip("Click or press Ctrl+Space to Speak")
        self.mic_btn.clicked.connect(self.handle_mic_click)

        self.send_btn = QPushButton("SEND →")
        self.send_btn.setProperty("class", "send-hud-btn")
        self.send_btn.clicked.connect(self.handle_typed_send)

        input_layout.addWidget(self.chat_input, 1)
        input_layout.addWidget(self.mic_btn)
        input_layout.addWidget(self.send_btn)
        root_layout.addWidget(input_card)

        # Initial Welcome Bubble
        self.add_chat_bubble("JARVIS", "Jarvis AI System Online. Ready for commands.", is_user=False)

    def switch_view(self, index: int) -> None:
        """Switch central content view via sidebar buttons."""
        self.views_stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            if i == index:
                btn.setProperty("class", "nav-btn active")
            else:
                btn.setProperty("class", "nav-btn")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _on_core_state_changed(self, state: str) -> None:
        """Reflect core state back onto window header status."""
        self.header_status.setText(f"● {state}")

    def _init_system_tray(self) -> None:
        """Initialize Windows System Tray icon with dark amber HUD styling."""
        self.tray_icon = QSystemTrayIcon(self)

        pixmap = QPixmap(16, 16)
        pixmap.fill(Qt.transparent)
        from PySide6.QtGui import QBrush, QPainter
        painter = QPainter(pixmap)
        painter.setBrush(QBrush(QColor("#f59e0b")))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(2, 2, 12, 12)
        painter.end()

        icon = QIcon(pixmap)
        self.tray_icon.setIcon(icon)
        self.setWindowIcon(icon)

        tray_menu = QMenu(self)
        title_action = QAction("JARVIS Desktop AI", self)
        title_action.setEnabled(False)
        tray_menu.addAction(title_action)
        tray_menu.addSeparator()

        open_action = QAction("Open Jarvis", self)
        open_action.triggered.connect(self.show_window)
        tray_menu.addAction(open_action)

        from PySide6.QtGui import QKeySequence, QShortcut
        self.voice_shortcut = QShortcut(QKeySequence("Ctrl+Space"), self)
        self.voice_shortcut.activated.connect(self.handle_mic_click)

        listen_action = QAction("Start Listening", self)
        listen_action.triggered.connect(self.handle_mic_click)
        tray_menu.addAction(listen_action)

        stop_listen_action = QAction("Stop Listening", self)
        stop_listen_action.triggered.connect(self._stop_listening)
        tray_menu.addAction(stop_listen_action)

        tray_menu.addSeparator()

        self.autostart_action = QAction("Start with Windows", self)
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(AutostartManager.is_autostart_enabled())
        self.autostart_action.toggled.connect(self._toggle_autostart)
        tray_menu.addAction(self.autostart_action)

        tray_menu.addSeparator()

        exit_action = QAction("Exit Jarvis", self)
        exit_action.triggered.connect(self.quit_app)
        tray_menu.addAction(exit_action)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _stop_listening(self) -> None:
        if self.voice_controller and self.voice_controller.state == "LISTENING":
            self.voice_controller.stt.stop()

    def _toggle_autostart(self, checked: bool) -> None:
        AutostartManager.set_autostart(checked)
        if hasattr(self, "chk_autostart"):
            self.chk_autostart.setChecked(checked)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def show_window(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _init_event_subscriptions(self) -> None:
        """Subscribe to runtime EventBus events."""
        def _on_event(evt: Event) -> None:
            if evt.type == EventType.VOICE_TRANSCRIPTION_COMPLETED and evt.payload and "text" in evt.payload:
                text = evt.payload["text"]
                if text.strip():
                    self.add_chat_bubble("USER 🎙️ VOICE", text, is_user=True)
            elif evt.type in (EventType.VOICE_LISTENING_STARTED, EventType.VOICE_SESSION_STARTED):
                self.core_widget.set_state("LISTENING")
            elif evt.type == EventType.VOICE_TRANSCRIPTION_STARTED:
                self.core_widget.set_state("TRANSCRIBING")
            elif evt.type == EventType.VOICE_TTS_STARTED:
                self.core_widget.set_state("SPEAKING")
            elif evt.type == EventType.VOICE_TTS_COMPLETED:
                self.core_widget.set_state("READY")
            elif evt.type in (EventType.TASK_STARTED, EventType.STEP_STARTED, EventType.STEP_COMPLETED) and evt.payload:
                step_text = evt.payload.get("step") or evt.payload.get("description") or "Executing task step..."
                self.stepper_content.setText(f"● {step_text}")
                self.core_widget.set_state("EXECUTING", task_summary=step_text)
                self.tasks_list.addItem(f"● {step_text}")
            elif evt.type == EventType.TASK_COMPLETED and evt.payload:
                summary = evt.payload.get("summary") or "Task completed."
                self.stepper_content.setText("NO ACTIVE TASK")
                self.core_widget.set_state("READY")
                self.tasks_list.addItem(f"✓ {summary}")
            elif evt.type == EventType.TASK_FAILED and evt.payload:
                err = evt.payload.get("error") or "Task failed."
                self.stepper_content.setText("NO ACTIVE TASK")
                self.core_widget.set_state("ERROR", status_text=f"Error: {err}")

        if self.runtime and hasattr(self.runtime, "events") and self.runtime.events:
            self.runtime.events.subscribe(_on_event)

    def _init_metrics_timer(self) -> None:
        """Timer for updating real-time hardware sparkline metrics every 1000ms."""
        self.metrics_timer = QTimer(self)
        self.metrics_timer.setInterval(1000)
        self.metrics_timer.timeout.connect(self._update_metrics)
        self.metrics_timer.start()

    def _update_metrics(self) -> None:
        m = self.monitor.get_metrics()
        cpu = m.get("cpu_percent", 0.0)
        ram = m.get("ram_percent", 0.0)
        gpu = m.get("gpu_percent", 0.0)
        disk = m.get("disk_percent", 0.0)
        net_recv = m.get("net_recv_kbps", 0.0)

        self.cpu_hud.update_metric(cpu)
        self.ram_hud.update_metric(ram)

        if gpu > 0.0:
            self.gpu_hud.update_metric(gpu)
        else:
            self.gpu_hud.update_metric(0.0, text="GPU --")

        self.disk_hud.update_metric(disk)
        self.net_hud.update_metric(min(100.0, net_recv), text=f"{net_recv:.0f}KB/s")

        self.header_metrics_summary.setText(f"CPU {cpu:.0f}%  RAM {ram:.0f}%")
        self.system_details.setText(f"CPU Utilization: {cpu}%\nRAM Usage: {ram}% ({m.get('ram_used_gb', 0)}GB / {m.get('ram_total_gb', 0)}GB)\nDisk Usage: {disk}%\nNetwork Rx: {net_recv} KB/s\nGPU Usage: {gpu if gpu > 0 else 'N/A'}")

    def add_chat_bubble(self, sender: str, text: str, is_user: bool = False) -> None:
        """Append HUD chat bubble into the conversation area."""
        wrapper = QHBoxLayout()
        wrapper.setContentsMargins(0, 0, 0, 0)

        bubble_frame = QFrame()
        bg_color = "rgba(245, 158, 11, 0.12)" if is_user else "rgba(20, 20, 20, 0.85)"
        border_color = "rgba(245, 158, 11, 0.4)" if is_user else "rgba(245, 158, 11, 0.2)"
        bubble_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_color};
                border: 1px solid {border_color};
                border-radius: 8px;
                padding: 6px 10px;
            }}
        """)

        b_layout = QVBoxLayout(bubble_frame)
        b_layout.setContentsMargins(6, 4, 6, 4)
        b_layout.setSpacing(2)

        sender_label = QLabel(sender)
        sender_label.setStyleSheet("color: #f59e0b; font-family: 'Consolas', monospace; font-size: 10px; font-weight: bold;")

        msg_label = QLabel(text)
        msg_label.setWordWrap(True)
        msg_label.setStyleSheet("color: #ededed; font-size: 12px; font-family: 'Consolas', 'Segoe UI', monospace;")

        b_layout.addWidget(sender_label)
        b_layout.addWidget(msg_label)

        if is_user:
            wrapper.addStretch()
            wrapper.addWidget(bubble_frame)
        else:
            wrapper.addWidget(bubble_frame)
            wrapper.addStretch()

        self.chat_layout.addLayout(wrapper)
        self.terminal_output.append(f"[{sender}] {text}")
        QTimer.singleShot(50, lambda: self.chat_scroll.verticalScrollBar().setValue(self.chat_scroll.verticalScrollBar().maximum()))

    def handle_typed_send(self) -> None:
        cmd = self.chat_input.text().strip()
        if not cmd:
            return
        self.chat_input.clear()
        self.add_chat_bubble("USER", cmd, is_user=True)
        self.core_widget.set_state("THINKING")

        self.worker = TaskWorker(self.runtime, cmd, is_voice=False)
        self.worker.finished_signal.connect(self._on_task_finished)
        self.worker.start()

    def handle_mic_click(self) -> None:
        if not self.voice_controller:
            self.add_chat_bubble("JARVIS", "Voice subsystem is offline.", is_user=False)
            return

        if self.voice_controller.state == "LISTENING" and hasattr(self, "voice_worker") and self.voice_worker and self.voice_worker.isRunning():
            self.voice_controller.stt.stop()
            return

        if self.voice_controller.state != "READY":
            return

        self.core_widget.set_state("LISTENING")
        self.voice_worker = VoiceListenWorker(self.voice_controller)
        self.voice_worker.transcription_signal.connect(self._on_transcription_completed)
        self.voice_worker.start()

    def _on_transcription_completed(self, transcript: str) -> None:
        if not transcript.strip():
            if self.voice_controller:
                self.voice_controller.set_state("READY")
            self.core_widget.set_state("READY")
            return

        # Display user voice transcript IMMEDIATELY in chat
        self.add_chat_bubble("USER 🎙️ VOICE", transcript, is_user=True)
        self.core_widget.set_state("THINKING")

        self.worker = TaskWorker(self.runtime, transcript, is_voice=True)
        self.worker.finished_signal.connect(self._on_task_finished)
        self.worker.start()

    def _on_task_finished(self, data: dict[str, Any]) -> None:
        summary = data.get("summary") or "Done."
        error = data.get("error")
        is_voice = data.get("is_voice", False)

        if error:
            self.add_chat_bubble("JARVIS", f"Error: {error}", is_user=False)
            self.core_widget.set_state("ERROR", status_text=f"Error: {error}")
        else:
            self.add_chat_bubble("JARVIS", summary, is_user=False)
            self.core_widget.set_state("READY", status_text=summary[:60])

        if is_voice and self.voice_controller and summary:
            self.voice_controller.speak(summary[:150])
        elif self.voice_controller:
            self.voice_controller.set_state("READY")

    def closeEvent(self, event: Any) -> None:
        """Override window close to minimize to system tray unless explicit quit."""
        if self.is_explicit_quit:
            event.accept()
        else:
            event.ignore()
            self.hide()
            self.tray_icon.showMessage("JARVIS AI", "Jarvis is running in the background.", QSystemTrayIcon.Information, 2000)

    def quit_app(self) -> None:
        """Explicit clean app shutdown."""
        self.is_explicit_quit = True
        if self.voice_controller:
            try:
                self.voice_controller.close()
            except Exception:
                pass
        self.runtime.shutdown()
        QApplication.quit()


def launch_native_desktop_gui(settings: Settings | None = None, minimized: bool = False, lock_name: str = "JarvisDesktopAI_SingleInstanceMutex") -> None:
    """Launch Native PySide6 Desktop Application."""
    from jarvis.ui.instance_lock import SingleInstanceLock

    logger.info("JARVIS_STARTUP_STARTED mode=%s", "minimized" if minimized else "normal")

    lock = SingleInstanceLock(lock_name)
    if not lock.acquire():
        logger.warning("JARVIS_DUPLICATE_LAUNCH_PREVENTED")
        return

    cfg = settings or Settings()
    runtime = create_runtime(cfg)
    logger.info("JARVIS_RUNTIME_INITIALIZED")

    voice_controller: VoiceController | None = None
    if cfg.voice_enabled:
        try:
            voice_controller = VoiceController(runtime, cfg)
            voice_controller.set_state("READY")
            logger.info("JARVIS_VOICE_READY state=READY active_session=False")
        except Exception as exc:
            logger.warning("VOICE_INIT_FAILED: %s", exc)
            voice_controller = None

    if AutostartManager.is_autostart_enabled():
        logger.info("JARVIS_AUTOSTART_DETECTED status=enabled")

    if os.name == "nt":
        if "QT_LOGGING_RULES" not in os.environ:
            os.environ["QT_LOGGING_RULES"] = "qt.qpa.window=false"

    app = QApplication.instance() or QApplication(sys.argv)
    window = JarvisDesktopWindow(runtime, voice_controller)
    logger.info("JARVIS_TRAY_READY")

    if not minimized:
        window.show()

    try:
        sys.exit(app.exec())
    finally:
        lock.release()
