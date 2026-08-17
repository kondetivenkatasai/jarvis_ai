from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget


class MiniSparkline(QWidget):
    """Futuristic vector sparkline graph widget for HUD system metrics."""

    def __init__(self, max_points: int = 20, line_color: str = "#f59e0b", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(100, 24)
        self.max_points = max_points
        self.line_color = QColor(line_color)
        self.values: list[float] = [0.0] * max_points

    def add_value(self, val: float) -> None:
        """Add new metric value (0.0 to 100.0) and shift history buffer."""
        clamped = max(0.0, min(100.0, float(val)))
        self.values.pop(0)
        self.values.append(clamped)
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        padding = 2.0

        if not self.values or w <= 0 or h <= 0:
            return

        step_x = (w - 2 * padding) / float(self.max_points - 1)
        path = QPainterPath()
        fill_path = QPainterPath()

        points: list[QPointF] = []
        for i, val in enumerate(self.values):
            x = padding + i * step_x
            y = (h - padding) - (val / 100.0) * (h - 2 * padding)
            points.append(QPointF(x, y))

        if points:
            path.moveTo(points[0])
            fill_path.moveTo(QPointF(padding, h - padding))
            fill_path.lineTo(points[0])

            for pt in points[1:]:
                path.lineTo(pt)
                fill_path.lineTo(pt)

            fill_path.lineTo(QPointF(points[-1].x(), h - padding))
            fill_path.closeSubpath()

        # Gradient Fill below graph
        fill_grad = QLinearGradient(0, 0, 0, h)
        fill_grad.setColorAt(0.0, QColor(self.line_color.red(), self.line_color.green(), self.line_color.blue(), 60))
        fill_grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setBrush(QBrush(fill_grad))
        painter.setPen(Qt.NoPen)
        painter.drawPath(fill_path)

        # Line Stroke
        pen = QPen(self.line_color, 1.5)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)


class MetricHudRow(QFrame):
    """Single HUD system metric row with label, sparkline graph, and live percentage."""

    def __init__(self, title: str, color: str = "#f59e0b", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet("""
            QFrame {
                background-color: rgba(15, 15, 15, 0.6);
                border: 1px solid rgba(245, 158, 11, 0.15);
                border-radius: 6px;
                padding: 4px;
            }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(8)

        self.title_label = QLabel(title)
        self.title_label.setFont(QFont("Consolas", 9, QFont.Bold))
        self.title_label.setStyleSheet("color: #a8a29e; border: none;")

        self.sparkline = MiniSparkline(max_points=20, line_color=color)

        self.value_label = QLabel("0%")
        self.value_label.setFont(QFont("Consolas", 9, QFont.Bold))
        self.value_label.setStyleSheet("color: #fef3c7; border: none;")
        self.value_label.setFixedWidth(45)
        self.value_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        layout.addWidget(self.title_label)
        layout.addWidget(self.sparkline, 1)
        layout.addWidget(self.value_label)

    def update_metric(self, val: float, text: str | None = None) -> None:
        """Update sparkline graph and value label text."""
        self.sparkline.add_value(val)
        if text is not None:
            self.value_label.setText(text)
        else:
            self.value_label.setText(f"{val:.0f}%")
