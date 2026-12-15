"""Quick Chromium on Streamlit.

Two modes, chosen automatically:

* FULL_DESKTOP=1 (the Docker image): embeds the real noVNC desktop
  (Xvfb + Openbox + Chromium) served by nginx on the same public port.
  Login is handled by nginx.
* Otherwise ("lite"): runs headless Chromium through Playwright and shows
  live screenshots you can click on and type into. Needs only the single
  port Streamlit already exposes, so it works on Streamlit Community Cloud.
  Login is handled here (DESKTOP_PASSWORD env var or st.secrets).
"""
import hmac
import io
import os
import queue
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote_plus

import streamlit as st
import streamlit.components.v1 as components

FULL = os.environ.get("FULL_DESKTOP") == "1"
BASE = Path("/home/desk") if FULL else Path(tempfile.gettempdir()) / "quick-chromium"
UPLOADS, DOWNLOADS = BASE / "Uploads", BASE / "Downloads"
for _d in (UPLOADS, DOWNLOADS):
    _d.mkdir(parents=True, exist_ok=True)

VIEW_W, VIEW_H = 1280, 720
START_URL = "https://duckduckgo.com/"

st.set_page_config(page_title="Quick Chromium", page_icon="🖥️", layout="wide")


# --------------------------------------------------------------------------
# Login (lite mode only; in full mode nginx already asks for a password)
# --------------------------------------------------------------------------
@st.cache_resource
def _password() -> str:
    pw = os.environ.get("DESKTOP_PASSWORD")
    if not pw:
        try:
            pw = st.secrets.get("DESKTOP_PASSWORD")
        except Exception:
            pw = None
    if not pw:
        pw = secrets.token_urlsafe(12)
        print(f"[quick-chromium] DESKTOP_PASSWORD not set - generated: {pw}", flush=True)
    return pw


def gate() -> None:
    if FULL or st.session_state.get("authed"):
        return
    st.title("🖥️ Quick Chromium")
    with st.form("login"):
        entered = st.text_input("Password", type="password")
        ok = st.form_submit_button("Log in")
    if ok:
        if hmac.compare_digest(entered.encode(), _password().encode()):
            st.session_state["authed"] = True
            st.rerun()
        time.sleep(1)
        st.error("Wrong password")
    st.stop()


# --------------------------------------------------------------------------
# Lite mode: headless Chromium owned by one worker thread
# --------------------------------------------------------------------------
def _find_chromium():
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        path = shutil.which(name)
        if path:
            return path
    return None  # fall back to Playwright's bundled browser


class LiteBrowser:
    """Playwright's sync API is thread-bound, so all calls go through one thread."""

    def __init__(self):
        self._q = queue.Queue()
        self._ready = threading.Event()
        self._error = None
        self.page = None
        threading.Thread(target=self._loop, daemon=True).start()
        if not self._ready.wait(90) or self._error:
            raise RuntimeError(f"Could not start Chromium: {self._error or 'timeout'}")

    def _loop(self):
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                kwargs = dict(
                    headless=True,
                    args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
                )
                exe = _find_chromium()
                if exe:
                    kwargs["executable_path"] = exe
                browser = p.chromium.launch(**kwargs)
                ctx = browser.new_context(
                    viewport={"width": VIEW_W, "height": VIEW_H}, accept_downloads=True
                )

                def on_page(pg):
                    self.page = pg  # follow popups / new tabs
                    pg.on("download", lambda d: self._save_download(d))

                ctx.on("page", on_page)
                on_page(ctx.new_page())
                try:
                    self.page.goto(START_URL, timeout=20000)
                except Exception:
                    pass
                self._ready.set()

                while True:
                    item = self._q.get()
                    if item is None:
                        break
                    fn, args, box = item
                    try:
                        if self.page.is_closed():
                            pages = [x for x in ctx.pages if not x.is_closed()]
                            self.page = pages[-1] if pages else ctx.new_page()
                        box["result"] = fn(self.page, *args)
                    except Exception as e:  # noqa: BLE001
                        box["error"] = e
                    finally:
                        box["done"].set()
                browser.close()
        except Exception as e:  # noqa: BLE001
            self._error = e
            self._ready.set()

    @staticmethod
    def _save_download(download):
        try:
            download.save_as(DOWNLOADS / Path(download.suggested_filename).name)
        except Exception:
            pass

    def call(self, fn, *args, timeout=30):
        box = {"done": threading.Event()}
        self._q.put((fn, args, box))
        if not box["done"].wait(timeout):
            raise TimeoutError("Browser did not respond in time")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def close(self):
        self._q.put(None)


@st.cache_resource(show_spinner="Starting Chromium…")
def get_browser() -> LiteBrowser:
    return LiteBrowser()


# actions that run on the browser thread -----------------------------------
def _snapshot(page):
    return page.screenshot(type="jpeg", quality=70), page.url, page.title()


def _click(page, x, y):
    page.mouse.click(x, y)
    page.wait_for_timeout(400)


def _goto(page, url):
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
    except Exception:
        pass


def _type(page, text, enter):
    page.keyboard.type(text, delay=10)
    if enter:
        page.keyboard.press("Enter")
    page.wait_for_timeout(300)


def _key(page, key):
    page.keyboard.press(key)
    page.wait_for_timeout(300)


def _scroll(page, dy):
    page.mouse.wheel(0, dy)
    page.wait_for_timeout(200)


def _nav(page, what):
    try:
        {"back": page.go_back, "forward": page.go_forward, "reload": page.reload}[what]()
    except Exception:
        pass


def normalize(text: str) -> str:
    text = text.strip()
    if text.startswith(("http://", "https://")):
        return text
    if "." in text and " " not in text:
        return "https://" + text
    return "https://duckduckgo.com/?q=" + quote_plus(text)


def make_viewer(br: LiteBrowser, live: bool):
    @st.fragment(run_every=2 if live else None)
    def viewer():
        from PIL import Image
        from streamlit_image_coordinates import streamlit_image_coordinates

        try:
            png, url, title = br.call(_snapshot)
        except Exception as e:  # noqa: BLE001
            st.error(f"Browser error: {e}")
            return
        img = Image.open(io.BytesIO(png))
        click = streamlit_image_coordinates(img, key="screen")
        st.caption(f"{title}  —  {url}")
        if click and click.get("unix_time") != st.session_state.get("last_click"):
            st.session_state["last_click"] = click.get("unix_time")
            sx, sy = img.width / click["width"], img.height / click["height"]
            br.call(_click, click["x"] * sx, click["y"] * sy)
            st.rerun(scope="fragment")

    return viewer


def lite_ui():
    br = get_browser()
    with st.sidebar:
        live = st.toggle("Live refresh (2s)", value=True)
        if st.button("Restart browser"):
            br.close()
            st.cache_resource.clear()
            st.rerun()
        st.caption("Click on the screenshot to click in the page.")

    def safe(fn, *args):
        try:
            br.call(fn, *args)
        except Exception as e:  # noqa: BLE001
            st.error(f"Browser error: {e}")

    c = st.columns([1, 1, 1, 9])
    if c[0].button("◀", help="Back"):
        safe(_nav, "back")
    if c[1].button("▶", help="Forward"):
        safe(_nav, "forward")
    if c[2].button("⟳", help="Reload"):
        safe(_nav, "reload")
    with c[3].form("nav", clear_on_submit=True):
        text = st.text_input("URL or search", placeholder="Type a URL or a search…",
                             label_visibility="collapsed")
        if st.form_submit_button("Go") and text.strip():
            safe(_goto, normalize(text))

    make_viewer(br, live)()

    with st.form("typing", clear_on_submit=True):
        t1, t2 = st.columns([8, 2])
        txt = t1.text_input("Type into the focused field", label_visibility="collapsed",
                            placeholder="Click a field on the page, then type here…")
        enter = t2.checkbox("Press Enter", value=True)
        if st.form_submit_button("Send") and txt:
            safe(_type, txt, enter)

    keys = [("Enter", "Enter"), ("Tab", "Tab"), ("⌫", "Backspace"), ("Esc", "Escape"),
            ("←", "ArrowLeft"), ("↑", "ArrowUp"), ("↓", "ArrowDown"), ("→", "ArrowRight")]
    cols = st.columns(len(keys) + 2)
    for col, (label, key) in zip(cols, keys):
        if col.button(label, key=f"k-{key}"):
            safe(_key, key)
    if cols[-2].button("Scroll ↑"):
        safe(_scroll, -500)
    if cols[-1].button("Scroll ↓"):
        safe(_scroll, 500)


# --------------------------------------------------------------------------
# Full mode: embed noVNC served by nginx on the same origin
# --------------------------------------------------------------------------
def full_ui():
    src = "/novnc/vnc.html?autoconnect=true&resize=scale&path=websockify"
    components.html(
        "<style>html,body{margin:0;height:100%}</style>"
        f'<iframe src="{src}" style="width:100%;height:100%;border:0"></iframe>',
        height=800,
    )


# --------------------------------------------------------------------------
# Files (both modes)
# --------------------------------------------------------------------------
def files_ui():
    st.subheader("Upload")
    for f in st.file_uploader("Send files to the machine", accept_multiple_files=True) or []:
        (UPLOADS / Path(f.name).name).write_bytes(f.getbuffer())
    st.caption(f"Uploads are saved to {UPLOADS}")

    st.subheader("Download")
    files = sorted(p for p in DOWNLOADS.glob("*") if p.is_file())
    if not files:
        st.caption(f"Nothing in {DOWNLOADS} yet. Files the browser downloads appear here.")
    for p in files:
        size = p.stat().st_size
        label = f"{p.name} ({size / 1e6:.1f} MB)"
        if size > 200e6:
            st.write(f"{label} — too large for this page")
        else:
            st.download_button(f"⬇ {label}", p.read_bytes(), file_name=p.name, key=f"dl-{p.name}")
    if FULL:
        st.markdown("Full file manager: [open /files/](/files/)")


# --------------------------------------------------------------------------
gate()
tab_main, tab_files = st.tabs(["🖥️ Desktop" if FULL else "🌐 Browser", "📁 Files"])
with tab_main:
    full_ui() if FULL else lite_ui()
with tab_files:
    files_ui()
