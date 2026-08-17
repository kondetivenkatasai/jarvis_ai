from __future__ import annotations

import math
import random
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget


class Particle:
    """Lightweight 2D orbital particle for Jarvis AI Core HUD."""

    def __init__(self, radius_range: tuple[float, float]) -> None:
        self.angle = random.uniform(0, 2 * math.pi)
        self.base_radius = random.uniform(radius_range[0], radius_range[1])
        self.radius = self.base_radius
        self.speed = random.uniform(0.01, 0.03)
        self.size = random.uniform(1.5, 3.5)
        self.alpha = random.uniform(80, 220)

    def update(self, state: str, speed_multiplier: float = 1.0) -> None:
        self.angle = (self.angle + self.speed * speed_multiplier) % (2 * math.pi)

        if state in ("LISTENING", "TRANSCRIBING"):
            # Particles contract inward
            target_r = self.base_radius * 0.7
            self.radius += (target_r - self.radius) * 0.05
        elif state == "EXECUTING":
            # Particles expand outward
            target_r = self.base_radius * 1.35
            self.radius += (target_r - self.radius) * 0.05
        else:
            # Subtle breathing drift
            target_r = self.base_radius + math.sin(self.angle * 2) * 4.0
            self.radius += (target_r - self.radius) * 0.05


class JarvisCoreWidget(QWidget):
    """Futuristic Native PySide6 Animated AI Core HUD Widget."""

    state_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 320)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

        self.state = "READY"
        self.status_text = "How can I help?"
        self.sub_text = "SYSTEM ONLINE — AGENT RUNTIME ACTIVE"
        self.task_summary = ""

        # Animation counters
        self.angle_ring1 = 0.0
        self.angle_ring2 = 0.0
        self.angle_ring3 = 0.0
        self.scan_angle = 0.0
        self.pulse_phase = 0.0
        self.waveform_phase = 0.0
        self.audio_level = 0.05

        # Pre-generated particles
        self.particles = [Particle((75.0, 140.0)) for _ in range(24)]

        # 60 FPS animation timer (~16ms)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._on_animate)
        self.timer.start()

    def set_state(self, state: str, status_text: str | None = None, task_summary: str = "") -> None:
        """Update AI core state and trigger repaint."""
        old_state = self.state
        self.state = state.upper()
        if status_text:
            self.status_text = status_text
        elif self.state == "READY":
            self.status_text = "How can I help?"
        elif self.state == "LISTENING":
            self.status_text = "Listening for voice input..."
        elif self.state == "TRANSCRIBING":
            self.status_text = "Transcribing speech..."
        elif self.state == "THINKING":
            self.status_text = "Thinking..."
        elif self.state == "EXECUTING":
            self.status_text = task_summary or "Executing task..."
        elif self.state == "SPEAKING":
            self.status_text = "Speaking response..."
        elif self.state == "ERROR":
            self.status_text = "Task failed or error occurred."

        self.task_summary = task_summary
        if old_state != self.state:
            self.state_changed.emit(self.state)
        self.update()

    def set_audio_level(self, level: float) -> None:
        """Set real-time audio amplitude for waveform animation (0.0 to 1.0)."""
        self.audio_level = max(0.05, min(1.0, level))
        self.update()

    def _on_animate(self) -> None:
        """60 FPS animation step."""
        speed_mult = 1.0
        if self.state in ("LISTENING", "TRANSCRIBING"):
            speed_mult = 2.2
        elif self.state == "THINKING":
            speed_mult = 1.8
        elif self.state == "EXECUTING":
            speed_mult = 2.5

        self.angle_ring1 = (self.angle_ring1 + 0.6 * speed_mult) % 360.0
        self.angle_ring2 = (self.angle_ring2 - 0.9 * speed_mult) % 360.0
        self.angle_ring3 = (self.angle_ring3 + 1.2 * speed_mult) % 360.0
        self.scan_angle = (self.scan_angle + 2.5 * speed_mult) % 360.0
        self.pulse_phase = (self.pulse_phase + 0.04 * speed_mult) % (2 * math.pi)
        self.waveform_phase = (self.waveform_phase + 0.12) % (2 * math.pi)

        for p in self.particles:
            p.update(self.state, speed_multiplier=speed_mult)

        self.update()

    def paintEvent(self, event: Any) -> None:
        """Render futuristic multi-layered HUD AI Core with QPainter."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        w = self.width()
        h = self.height()
        cx = w / 2.0
        cy = h / 2.0 - 20.0
        min_dim = min(w, h)
        core_r = min_dim * 0.22

        # 1. Background Radial Glow
        glow_gradient = QRadialGradient(cx, cy, core_r * 2.2)
        glow_color = QColor("#f59e0b")
        if self.state == "ERROR":
            glow_color = QColor("#ef4444")
        elif self.state == "LISTENING":
            glow_color = QColor("#3b82f6")
        elif self.state == "EXECUTING":
            glow_color = QColor("#10b981")

        glow_gradient.setColorAt(0.0, QColor(glow_color.red(), glow_color.green(), glow_color.blue(), int(45 + 15 * math.sin(self.pulse_phase))))
        glow_gradient.setColorAt(0.6, QColor(glow_color.red(), glow_color.green(), glow_color.blue(), 10))
        glow_gradient.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(QBrush(glow_gradient))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(cx, cy), core_r * 2.2, core_r * 2.2)

        # 2. Outer Orbiting Particles
        for p in self.particles:
            px = cx + p.radius * math.cos(p.angle)
            py = cy + p.radius * math.sin(p.angle)
            p_color = QColor("#ffb000")
            p_color.setAlpha(int(p.alpha))
            painter.setBrush(QBrush(p_color))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(px, py), p.size, p.size)

        # 3. Concentric Rotating Rings
        painter.save()
        painter.translate(cx, cy)

        # Outer Segmented Ring 1
        painter.save()
        painter.rotate(self.angle_ring1)
        pen1 = QPen(QColor("#f59e0b"), 1.8, Qt.DashLine)
        painter.setPen(pen1)
        painter.drawEllipse(QPointF(0, 0), core_r * 1.4, core_r * 1.4)
        painter.restore()

        # Ring 2 (Counter Rotating Arc Ring)
        painter.save()
        painter.rotate(self.angle_ring2)
        pen2 = QPen(QColor("#ffb000"), 1.2)
        painter.setPen(pen2)
        r2 = core_r * 1.2
        painter.drawArc(QRectF(-r2, -r2, r2 * 2, r2 * 2), 0, 120 * 16)
        painter.drawArc(QRectF(-r2, -r2, r2 * 2, r2 * 2), 180 * 16, 120 * 16)
        painter.restore()

        # Ring 3 (Fast Thin Ring with Tick Marks)
        painter.save()
        painter.rotate(self.angle_ring3)
        pen3 = QPen(QColor("#d97706"), 1.0)
        painter.setPen(pen3)
        r3 = core_r * 1.05
        painter.drawEllipse(QPointF(0, 0), r3, r3)
        # Draw 12 radial tick marks
        for i in range(12):
            rad = math.radians(i * 30)
            x1 = (r3 - 4) * math.cos(rad)
            y1 = (r3 - 4) * math.sin(rad)
            x2 = (r3 + 4) * math.cos(rad)
            y2 = (r3 + 4) * math.sin(rad)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        painter.restore()

        # 4. Scanning Arc Sweep (TRANSCRIBING / THINKING)
        if self.state in ("TRANSCRIBING", "THINKING", "EXECUTING"):
            painter.save()
            painter.rotate(self.scan_angle)
            scan_grad = QConicalGradient(0, 0, 0)
            scan_grad.setColorAt(0.0, QColor(255, 176, 0, 180))
            scan_grad.setColorAt(0.2, QColor(245, 158, 11, 40))
            scan_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(QBrush(scan_grad))
            painter.setPen(Qt.NoPen)
            r_scan = core_r * 1.45
            painter.drawPie(QRectF(-r_scan, -r_scan, r_scan * 2, r_scan * 2), 0, 60 * 16)
            painter.restore()

        # 5. Inner Pulsing Core Sphere
        pulse_scale = 1.0 + 0.04 * math.sin(self.pulse_phase)
        curr_r = core_r * 0.85 * pulse_scale

        core_gradient = QRadialGradient(0, 0, curr_r)
        core_gradient.setColorAt(0.0, QColor("#fff7ed"))
        core_gradient.setColorAt(0.35, QColor("#ffb000"))
        core_gradient.setColorAt(0.8, QColor("#f59e0b"))
        core_gradient.setColorAt(1.0, QColor("#b45309"))

        painter.setBrush(QBrush(core_gradient))
        painter.setPen(QPen(QColor("#fef3c7"), 1.5))
        painter.drawEllipse(QPointF(0, 0), curr_r, curr_r)

        # Horizontal Scanning Line inside core
        scan_y = math.sin(self.pulse_phase * 2) * (curr_r * 0.7)
        painter.setPen(QPen(QColor(255, 255, 255, 180), 1.0))
        scan_w = math.sqrt(max(0.0, curr_r * curr_r - scan_y * scan_y))
        painter.drawLine(QPointF(-scan_w, scan_y), QPointF(scan_w, scan_y))

        # 6. Audio Waveform Display (around core)
        num_bars = 28
        bar_max_h = 24.0
        wave_r = curr_r + 14.0
        pen_wave = QPen(QColor("#f59e0b"), 2.0, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(pen_wave)

        for i in range(num_bars):
            angle = (i / num_bars) * 2 * math.pi
            if self.state in ("LISTENING", "SPEAKING"):
                h_val = math.sin(angle * 4 + self.waveform_phase) * (bar_max_h * (0.4 + 0.6 * self.audio_level))
            else:
                h_val = math.sin(angle * 3 + self.waveform_phase) * 6.0

            h_val = abs(h_val) + 3.0
            x1 = wave_r * math.cos(angle)
            y1 = wave_r * math.sin(angle)
            x2 = (wave_r + h_val) * math.cos(angle)
            y2 = (wave_r + h_val) * math.sin(angle)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        painter.restore()

        # 7. State Badge & Text Display below Core
        text_y = cy + core_r * 1.7 + 10.0

        # State Badge Pill
        badge_bg = QColor("#1c1917")
        badge_border = QColor("#f59e0b")
        if self.state == "READY":
            badge_border = QColor("#f59e0b")
        elif self.state == "LISTENING":
            badge_border = QColor("#3b82f6")
        elif self.state == "EXECUTING":
            badge_border = QColor("#10b981")
        elif self.state == "ERROR":
            badge_border = QColor("#ef4444")

        badge_rect = QRectF(cx - 75.0, text_y, 150.0, 26.0)
        painter.setBrush(QBrush(badge_bg))
        painter.setPen(QPen(badge_border, 1.2))
        painter.drawRoundedRect(badge_rect, 13.0, 13.0)

        # Badge Text
        font_badge = QFont("Consolas", 10, QFont.Bold)
        painter.setFont(font_badge)
        painter.setPen(QPen(QColor("#fef3c7")))
        badge_text = f"● {self.state}"
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # Status & Response Text
        font_status = QFont("Segoe UI", 12, QFont.Medium)
        painter.setFont(font_status)
        painter.setPen(QPen(QColor("#e7e5e4")))
        status_rect = QRectF(cx - 200.0, text_y + 32.0, 400.0, 30.0)
        painter.drawText(status_rect, Qt.AlignCenter, self.status_text)

        # Subtext / Execution summary
        if self.task_summary:
            font_sub = QFont("Consolas", 9)
            painter.setFont(font_sub)
            painter.setPen(QPen(QColor("#a8a29e")))
            sub_rect = QRectF(cx - 220.0, text_y + 60.0, 440.0, 24.0)
            painter.drawText(sub_rect, Qt.AlignCenter, self.task_summary[:70])
