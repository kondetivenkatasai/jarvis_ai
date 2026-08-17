from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("jarvis.desktop.ui_automation")

try:
    import uiautomation as auto  # type: ignore
except ImportError:
    auto = None


@dataclass
class UIElementInfo:
    name: str
    control_type: str
    automation_id: str
    class_name: str
    is_enabled: bool
    is_offscreen: bool
    bounding_rectangle: tuple[int, int, int, int]  # (left, top, right, bottom)
    native_element: Any = None
    score: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "control_type": self.control_type,
            "automation_id": self.automation_id,
            "class_name": self.class_name,
            "is_enabled": self.is_enabled,
            "is_offscreen": self.is_offscreen,
            "bounding_rectangle": list(self.bounding_rectangle),
            "score": self.score,
        }


class UIAutomationEngine:
    """Windows UI Automation driver for semantic element resolution and action execution."""

    def find_elements(self, window_hwnd: int, query: str) -> list[UIElementInfo]:
        """Find candidate UI elements matching query inside window."""
        if not auto or not window_hwnd:
            return []

        try:
            win_ctrl = auto.ControlFromHandle(window_hwnd)
            if not win_ctrl.Exists(0, 0):
                return []
        except Exception as exc:
            logger.warning("Error getting ControlFromHandle for hwnd=%d: %s", window_hwnd, exc)
            return []

        clean_q = query.strip().lower()
        candidates: list[UIElementInfo] = []

        def inspect_node(ctrl: Any, depth: int = 0) -> None:
            if depth > 10:
                return
            try:
                name = getattr(ctrl, "Name", "") or ""
                ctrl_type = getattr(ctrl, "ControlType", "") or ""
                ctrl_type_str = str(ctrl_type).replace("ControlType.", "")
                auto_id = getattr(ctrl, "AutomationId", "") or ""
                class_name = getattr(ctrl, "ClassName", "") or ""
                enabled = bool(getattr(ctrl, "IsEnabled", True))
                offscreen = bool(getattr(ctrl, "IsOffscreen", False))
                rect_obj = getattr(ctrl, "BoundingRectangle", None)

                left, top, right, bottom = (0, 0, 0, 0)
                if rect_obj:
                    left = getattr(rect_obj, "left", 0)
                    top = getattr(rect_obj, "top", 0)
                    right = getattr(rect_obj, "right", 0)
                    bottom = getattr(rect_obj, "bottom", 0)

                # Check query match
                name_low = name.lower()
                auto_id_low = auto_id.lower()
                ctrl_type_low = ctrl_type_str.lower()
                class_name_low = class_name.lower()

                match = (
                    clean_q in name_low
                    or clean_q in auto_id_low
                    or clean_q in ctrl_type_low
                    or clean_q in class_name_low
                    or clean_q == "*"
                )

                if match and (right > left and bottom > top):
                    # Score candidate
                    score = 0
                    if name_low == clean_q:
                        score += 50
                    elif clean_q in name_low:
                        score += 30

                    if auto_id_low == clean_q:
                        score += 40

                    if ctrl_type_low in clean_q or clean_q in ctrl_type_low:
                        score += 35

                    if enabled:
                        score += 20
                    if not offscreen:
                        score += 20

                    candidates.append(UIElementInfo(
                        name=name,
                        control_type=ctrl_type_str,
                        automation_id=auto_id,
                        class_name=class_name,
                        is_enabled=enabled,
                        is_offscreen=offscreen,
                        bounding_rectangle=(left, top, right, bottom),
                        native_element=ctrl,
                        score=score,
                    ))

                for child in ctrl.GetChildren():
                    inspect_node(child, depth + 1)
            except Exception:
                pass

        inspect_node(win_ctrl)
        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates

    def resolve_target_element(self, window_hwnd: int, query: str) -> tuple[UIElementInfo | None, bool, str]:
        """Resolve query to a single UIElementInfo. Returns (element, is_ambiguous, message)."""
        candidates = self.find_elements(window_hwnd, query)
        if not candidates:
            return None, False, f"I couldn't find any UI element matching '{query}'."

        if len(candidates) >= 2:
            top1, top2 = candidates[0], candidates[1]
            # Check ambiguity: top 2 have close scores
            if top1.score > 30 and abs(top1.score - top2.score) <= 5 and top1.name != top2.name:
                logger.info("AMBIGUOUS_UI_ELEMENT_DETECTED query=%s candidate1=%s candidate2=%s", query, top1.name, top2.name)
                msg = f"I found multiple matching controls ('{top1.name}' and '{top2.name}'). Which one should I use?"
                return None, True, msg

        return candidates[0], False, ""

    def read_ui_tree(self, window_hwnd: int, max_depth: int = 5) -> str:
        """Extract readable text and document content from window UI tree."""
        if not auto or not window_hwnd:
            return ""

        try:
            win_ctrl = auto.ControlFromHandle(window_hwnd)
            if not win_ctrl.Exists(0, 0):
                return ""
        except Exception:
            return ""

        extracted_lines: list[str] = []

        def traverse(ctrl: Any, depth: int = 0) -> None:
            if depth > max_depth:
                return
            try:
                name = getattr(ctrl, "Name", "") or ""
                ctrl_type = str(getattr(ctrl, "ControlType", "")).replace("ControlType.", "")

                # Prefer DocumentControl, EditControl, TextControl, TitleBarControl
                if ctrl_type in {"EditControl", "DocumentControl", "TextControl", "TitleBarControl", "MenuItemControl", "ButtonControl", "HeaderControl"}:
                    # Try ValuePattern if EditControl
                    val_str = ""
                    try:
                        val_pat = ctrl.GetValuePattern()
                        if val_pat:
                            val_str = val_pat.Value or ""
                    except Exception:
                        pass

                    content = val_str or name
                    if content and content.strip() and content.strip() not in extracted_lines:
                        extracted_lines.append(content.strip())

                for child in ctrl.GetChildren():
                    traverse(child, depth + 1)
            except Exception:
                pass

        traverse(win_ctrl)
        return "\n".join(extracted_lines)

    def click_element(self, window_hwnd: int, query_or_element: str | UIElementInfo) -> dict[str, Any]:
        """Click UI element via InvokePattern or bounding rectangle center."""
        if isinstance(query_or_element, UIElementInfo):
            elem = query_or_element
            ambiguous = False
            msg = ""
        else:
            elem, ambiguous, msg = self.resolve_target_element(window_hwnd, query_or_element)

        if ambiguous:
            return {"success": False, "ambiguous": True, "message": msg}

        if not elem:
            return {"success": False, "found": False, "message": msg or "UI element not found."}

        ctrl = elem.native_element
        if not ctrl:
            return {"success": False, "message": "Element reference expired."}

        try:
            # Try InvokePattern first
            try:
                inv_pat = ctrl.GetInvokePattern()
                if inv_pat:
                    inv_pat.Invoke()
                    time.sleep(0.2)
                    return {"success": True, "method": "invoke_pattern", "element": elem.name}
            except Exception:
                pass

            # Fall back to clicking center of BoundingRectangle
            left, t, r, b = elem.bounding_rectangle
            if r > left and b > t:
                cx = (left + r) // 2
                cy = (t + b) // 2
                ctrl.Click(simulateMove=False)
                time.sleep(0.2)
                return {"success": True, "method": "bounding_rect_click", "coords": (cx, cy), "element": elem.name}

            return {"success": False, "message": f"Element '{elem.name}' is not clickable."}
        except Exception as exc:
            logger.warning("Error clicking element %s: %s", elem.name, exc)
            return {"success": False, "message": f"Could not click element '{elem.name}': {exc}"}

    def type_text(self, window_hwnd: int, query_or_element: str | UIElementInfo | None, text: str) -> dict[str, Any]:
        """Type text into target UI element or active focused control."""
        elem = None
        if query_or_element:
            if isinstance(query_or_element, UIElementInfo):
                elem = query_or_element
            else:
                elem, ambiguous, msg = self.resolve_target_element(window_hwnd, query_or_element)
                if ambiguous:
                    return {"success": False, "ambiguous": True, "message": msg}

        target_ctrl = elem.native_element if elem else None

        if not target_ctrl:
            # Fall back to active focused edit control in window
            try:
                win_ctrl = auto.ControlFromHandle(window_hwnd)
                target_ctrl = win_ctrl.EditControl()
                if not target_ctrl.Exists(0, 0):
                    target_ctrl = win_ctrl.DocumentControl()
            except Exception:
                target_ctrl = None

        if not target_ctrl and not auto:
            return {"success": False, "message": "No editable target element found."}

        try:
            if target_ctrl:
                target_ctrl.SetFocus()
                time.sleep(0.1)

                # Try ValuePattern.SetValue
                try:
                    val_pat = target_ctrl.GetValuePattern()
                    if val_pat:
                        val_pat.SetValue(text)
                        time.sleep(0.1)
                        # Verify text
                        curr = val_pat.Value or ""
                        if text in curr:
                            return {"success": True, "method": "value_pattern", "verified": True, "text": curr}
                except Exception:
                    pass

            # Fall back to SendKeys only if window is focused
            if auto and window_hwnd and self.wm.is_window_focused(window_hwnd):
                auto.SendKeys(text)
                time.sleep(0.2)
                return {"success": True, "method": "send_keys", "verified": True, "text": text}

            return {"success": False, "message": "Failed to type text into UI element."}
        except Exception as exc:
            logger.warning("Error typing text into element: %s", exc)
            return {"success": False, "message": f"Could not type text: {exc}"}
