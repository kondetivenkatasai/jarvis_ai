# Phase 2 — Browser Agent Documentation

Jarvis Phase 2 introduces safe, structured web browser control using Playwright.

## Installation & Setup

1. Install Python package dependencies:

   ```powershell
   pip install -e ".[dev]"
   # or explicitly:
   pip install playwright>=1.40
   ```

2. Install the Chromium browser runtime:

   ```powershell
   python -m playwright install chromium
   ```

## Configuration

Browser settings can be configured via environment variables in `.env`:

```dotenv
# Browser Automation Settings
JARVIS_BROWSER_HEADLESS=false
JARVIS_BROWSER_PERSISTENT=true
JARVIS_BROWSER_TIMEOUT=15000
JARVIS_BROWSER_MAX_TEXT=12000
JARVIS_BROWSER_SEARCH_PROVIDER=duckduckgo
JARVIS_BROWSER_PROFILE=./data/browser_profile
JARVIS_BROWSER_SCREENSHOTS_DIR=data/screenshots
JARVIS_BROWSER_DAEMON_PORT=8766
```

| Setting | Default | Description |
|---|---|---|
| `JARVIS_BROWSER_HEADLESS` | `false` | Run Chromium in visible browser mode (set `true` for headless) |
| `JARVIS_BROWSER_PERSISTENT` | `true` | Keep visible desktop browser open across separate CLI commands via background daemon |
| `JARVIS_BROWSER_TIMEOUT` | `15000` | Default browser action timeout in milliseconds |
| `JARVIS_BROWSER_MAX_TEXT` | `12000` | Maximum visible page text characters returned by `read_page` |
| `JARVIS_BROWSER_SEARCH_PROVIDER` | `duckduckgo` | Primary search engine (`duckduckgo`, `bing`, `google`, `api`) |
| `JARVIS_BROWSER_PROFILE` | `None` | Optional path to persistent browser user data directory |
| `JARVIS_BROWSER_SCREENSHOTS_DIR` | `data/screenshots` | Output directory for saved page screenshots |
| `JARVIS_BROWSER_DAEMON_PORT` | `8766` | Local HTTP daemon port for persistent visible browser session |

## Available Browser Tools

Jarvis exposes 20 structured browser tools implementing the core `Tool` interface:

| Tool Name | Permission Level | Description |
|---|---|---|
| `open_browser` | `SAFE` | Launch or attach Playwright browser session |
| `close_browser` | `SAFE` | Close current browser session and context |
| `open_url` | `SAFE` | Navigate page to URL and verify page completion |
| `get_current_url` | `READ_ONLY` | Read active tab URL |
| `get_page_title` | `READ_ONLY` | Read active tab title |
| `read_page` | `READ_ONLY` | Extract visible text, headings, and interactive element counts |
| `find_element` | `READ_ONLY` | Locate DOM elements via role, text, label, placeholder, or CSS |
| `click_element` | `SAFE` / `CONFIRM` | Click an element (form submit / payments prompt for confirmation) |
| `type_text` | `SAFE` / `CONFIRM` | Type text into input field or text area |
| `press_key` | `SAFE` | Send keyboard key press (e.g. Enter, Tab, Escape) |
| `go_back` | `SAFE` | Navigate back in browser history |
| `go_forward` | `SAFE` | Navigate forward in browser history |
| `refresh_page` | `SAFE` | Reload active page |
| `scroll_page` | `SAFE` | Scroll page up or down |
| `take_page_screenshot` | `SAFE` | Save screenshot PNG to `data/screenshots/` |
| `extract_links` | `READ_ONLY` | Extract structured hyperlinked URLs and link titles |
| `list_tabs` | `READ_ONLY` | List all open tabs and active tab index |
| `switch_tab` | `SAFE` | Switch focus to specified tab index |
| `open_new_tab` | `SAFE` | Open a new browser tab |
| `close_tab` | `SAFE` | Close specified tab |

## Security & Permission Policy

Browser operations strictly adhere to Jarvis's permission manager model:

- **`READ_ONLY`**: Non-mutating read actions (`read_page`, `extract_links`, `get_current_url`, `get_page_title`, `find_element`, `list_tabs`).
- **`SAFE`**: Standard navigation, page scroll, screenshot capture, and basic interaction.
- **`CONFIRMATION_REQUIRED` / `HIGH_RISK`**: Actions involving sensitive forms, payments, order confirmation, account deletion, or credentials automatically trigger consent confirmation or high-risk warnings.

### Authentication & Credential Policy
- Jarvis **never** extracts, logs, or automatically stores user passwords.
- If a site requires login, Jarvis prompts: *"Authentication is required. Please complete the login."* and waits for user completion.

## Examples

### Command Line Usage

```powershell
# Open browser session
jarvis 'Open the browser.'

# Navigate to a URL
jarvis 'Open https://www.google.com.'

# Search Google
jarvis 'Search Google for React tutorials.'

# Read page content
jarvis 'Read page.'

# Take a screenshot
jarvis 'Take page screenshot.'
```

## Troubleshooting

- **Browser failed to launch**: Ensure `python -m playwright install chromium` was run.
- **Element not found**: Use `read_page` or `find_element` to inspect page structure.
- **Timeouts**: Increase `JARVIS_BROWSER_TIMEOUT` in `.env` for slow sites.
