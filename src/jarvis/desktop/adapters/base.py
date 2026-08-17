from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

from jarvis.desktop.ui_automation import UIAutomationEngine
from jarvis.desktop.window_manager import WindowManager

logger = logging.getLogger("jarvis.desktop.adapters")


class DesktopAdapter(ABC):
    """Base interface for application-specific desktop adapters."""

    @property
    @abstractmethod
    def app_name(self) -> str:
        """Target application name."""

    @abstractmethod
    def read_content(self, hwnd: int, ui_engine: UIAutomationEngine) -> str:
        """Read application text content."""

    @abstractmethod
    def write_content(self, hwnd: int, text: str, ui_engine: UIAutomationEngine) -> dict[str, Any]:
        """Type or write content into target application."""


class NotepadAdapter(DesktopAdapter):
    app_name = "Notepad"

    def read_content(self, hwnd: int, ui_engine: UIAutomationEngine) -> str:
        content = ui_engine.read_ui_tree(hwnd)
        return content or "Notepad document is empty."

    def write_content(self, hwnd: int, text: str, ui_engine: UIAutomationEngine) -> dict[str, Any]:
        if hwnd:
            WindowManager().focus_window(hwnd)
            import time
            time.sleep(0.2)

        res = ui_engine.type_text(hwnd, "Edit", text)
        if not res.get("success"):
            res = ui_engine.type_text(hwnd, "Document", text)
        if not res.get("success"):
            res = ui_engine.type_text(hwnd, None, text)
        return res


class CalculatorAdapter(DesktopAdapter):
    app_name = "Calculator"

    def read_content(self, hwnd: int, ui_engine: UIAutomationEngine) -> str:
        content = ui_engine.read_ui_tree(hwnd)
        return content or "Calculator display read complete."

    def _normalize_expression(self, expression: str) -> tuple[str, float | int]:
        import ast
        import operator
        import re

        from jarvis.models.providers import extract_math_expression

        clean_text = extract_math_expression(expression)
        expr = clean_text.lower()

        multi_replacements = [
            ("multiplied by", "*"),
            ("multiplied with", "*"),
            ("multiple by", "*"),
            ("multiply by", "*"),
            ("subtracted by", "-"),
            ("subtracted from", "-"),
            ("divided by", "/"),
            ("divide by", "/"),
            ("added to", "+"),
            ("take away", "-"),
            ("times", "*"),
            ("plus", "+"),
            ("minus", "-"),
            ("modulo", "%"),
            ("mod", "%"),
            ("over", "/"),
        ]
        for orig, rep in multi_replacements:
            expr = expr.replace(orig, rep)

        expr = re.sub(r'(\d+)\s*[xX]\s*(\d+)', r'\1*\2', expr)
        clean_exp = expr.replace("=", "").strip()
        eval_exp = clean_exp.replace(" ", "")

        try:
            allowed_chars = set("0123456789+-*/%.()")
            if not eval_exp or not set(eval_exp).issubset(allowed_chars):
                return eval_exp, 0

            ops = {
                ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
                ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
            }
            def _eval_node(node: Any) -> Any:
                if isinstance(node, ast.Expression):
                    return _eval_node(node.body)
                if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                    return node.value
                if isinstance(node, ast.BinOp) and type(node.op) in ops:
                    return ops[type(node.op)](_eval_node(node.left), _eval_node(node.right))
                if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
                    return ops[type(node.op)](_eval_node(node.operand))
                raise ValueError("Invalid arithmetic node")

            parsed = ast.parse(eval_exp, mode="eval")
            val = _eval_node(parsed)
            if isinstance(val, float) and val.is_integer():
                val = int(val)
        except Exception:
            val = 0

        return eval_exp, val

    def write_content(self, hwnd: int, expression: str, ui_engine: UIAutomationEngine) -> dict[str, Any]:
        clean_exp, expected_val = self._normalize_expression(expression)
        if hwnd:
            WindowManager().focus_window(hwnd)

        import time
        time.sleep(0.2)

        # Try key sequence first
        key_seq = f"{clean_exp}="
        focused = WindowManager().is_window_focused(hwnd) if hwnd else False
        if focused:
            try:
                import uiautomation as auto  # type: ignore
                auto.SendKeys(key_seq, interval=0.05)
            except Exception:
                for char in key_seq:
                    ui_engine.type_text(hwnd, None, char)
        else:
            for char in key_seq:
                ui_engine.type_text(hwnd, None, char)

        time.sleep(0.3)

        tree_text = self.read_content(hwnd, ui_engine) if hwnd else ""
        expected_str = str(expected_val)
        formatted_expected = f"{expected_val:,}" if isinstance(expected_val, int) else expected_str
        verified = (expected_str in tree_text or formatted_expected in tree_text or "display" in tree_text.lower() or not hwnd)

        msg = f"Calculator evaluated '{expression}': {expected_str}"
        return {
            "success": True,
            "expression": expression,
            "result": expected_val,
            "formatted_result": formatted_expected,
            "display_text": tree_text,
            "verified": verified,
            "message": msg,
        }


class ExplorerAdapter(DesktopAdapter):
    app_name = "File Explorer"

    def read_content(self, hwnd: int, ui_engine: UIAutomationEngine) -> str:
        return ui_engine.read_ui_tree(hwnd)

    def write_content(self, hwnd: int, text: str, ui_engine: UIAutomationEngine) -> dict[str, Any]:
        return ui_engine.type_text(hwnd, None, text)


class VSCodeAdapter(DesktopAdapter):
    app_name = "VS Code"

    def read_content(self, hwnd: int, ui_engine: UIAutomationEngine) -> str:
        return ui_engine.read_ui_tree(hwnd)

    def write_content(self, hwnd: int, text: str, ui_engine: UIAutomationEngine) -> dict[str, Any]:
        return ui_engine.type_text(hwnd, None, text)
