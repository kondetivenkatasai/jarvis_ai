from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings

logger = logging.getLogger("jarvis.browser.daemon")

app = FastAPI(title="Jarvis Browser Daemon")
os.environ["JARVIS_IS_DAEMON"] = "1"
settings = Settings()
manager = BrowserManager(settings)




class ActionRequest(BaseModel):
    action: str
    args: dict[str, Any] = {}


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": True,
        "is_open": manager.is_open,
        "mode": getattr(settings, "browser_mode", "isolated"),
        "cdp_url": getattr(settings, "browser_cdp_url", "http://127.0.0.1:9222"),
    }


@app.post("/execute")
def execute(req: ActionRequest) -> dict[str, Any]:
    action = req.action
    args = req.args
    if "mode" in args and args["mode"]:
        settings.browser_mode = args["mode"]
    if "cdp_url" in args and args["cdp_url"]:
        settings.browser_cdp_url = args["cdp_url"]
    try:
        if action == "ensure_browser":
            page = manager.ensure_browser(headless=args.get("headless"))
            return {"url": page.url, "title": page.title()}
        elif action == "open_browser":
            return manager.open_browser(headless=args.get("headless"))
        elif action == "close_browser":
            return manager.close_browser(force=args.get("force", True))
        elif action == "open_url":
            return manager.open_url(
                url=args["url"],
                timeout=args.get("timeout"),
                wait_until=args.get("wait_until"),
                new_tab=args.get("new_tab", False),
            )
        elif action == "read_page":
            return manager.read_page(max_text=args.get("max_text"))
        elif action == "find_element":
            return manager.find_element(target=args["target"], by=args.get("by"))
        elif action == "click_element":
            return manager.click_element(
                target=args["target"],
                by=args.get("by"),
                timeout=args.get("timeout"),
            )
        elif action == "type_text":
            return manager.type_text(
                target=args["target"],
                text=args["text"],
                by=args.get("by"),
                press_enter=args.get("press_enter", True),
                timeout=args.get("timeout"),
            )
        elif action == "search_website":
            return manager.search_website(
                query=args["query"],
                timeout=args.get("timeout"),
            )
        elif action == "press_key":
            return manager.press_key(key=args["key"])
        elif action == "scroll_page":
            return manager.scroll_page(
                direction=args.get("direction", "down"),
                amount=args.get("amount", 200),
            )
        elif action == "get_page_title":
            return {"title": manager.get_page_title()}
        elif action == "get_current_url":
            return {"url": manager.get_current_url()}
        elif action == "extract_links":
            return {"links": manager.extract_links(limit=args.get("limit", 100))}
        elif action == "take_screenshot":
            path_obj = manager.take_screenshot(filename=args.get("filename"), path=args.get("path"))
            return {"path": str(path_obj), "filename": path_obj.name}
        elif action == "go_back":
            return manager.go_back()
        elif action == "go_forward":
            return manager.go_forward()
        elif action == "refresh_page":
            return manager.refresh_page()
        elif action == "list_tabs":
            return {"tabs": manager.list_tabs()}
        elif action == "switch_tab":
            return manager.switch_tab(index=args["index"])
        elif action == "open_new_tab" or action == "new_tab":
            return manager.open_new_tab(url=args.get("url"))
        elif action == "close_tab":
            return manager.close_tab(index=args.get("index"))
        elif action == "get_state":
            return manager.get_state()
        else:
            raise HTTPException(status_code=400, detail=f"Unknown action: {action}")
    except Exception as exc:
        logger.exception("Daemon action error: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/shutdown")
def shutdown() -> dict[str, str]:
    try:
        manager.close_browser(force=True)
    except Exception:
        pass

    def stop_server() -> None:
        time.sleep(0.2)
        os._exit(0)

    threading.Thread(target=stop_server, daemon=True).start()
    return {"status": "ok", "message": "Browser daemon shutting down."}


def main() -> None:
    port = int(os.getenv("JARVIS_BROWSER_DAEMON_PORT", "8766"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
