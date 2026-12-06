"""Lumicrea for Mac: opens web/index.html in a native window and answers its calls."""
import json
import os
import subprocess
import sys

import webview

import core

VERSION = "1.1.0"
MEDIA_EXT = (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus")
window = None


def resource(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def ok(**kw):
    return dict(ok=True, **kw)


def fail(msg):
    return dict(ok=False, error=str(msg))


def _dialog(kind, **kw):
    try:
        kind_const = getattr(webview.FileDialog, kind)
    except AttributeError:  # older pywebview
        kind_const = {"OPEN": webview.OPEN_DIALOG, "FOLDER": webview.FOLDER_DIALOG}[kind]
    r = window.create_file_dialog(kind_const, **kw)
    return list(r) if r else []


def _pb(args, data=None):
    try:
        r = subprocess.run(args, input=data, capture_output=True, text=True, timeout=5)
        return r.stdout
    except Exception:
        return ""


class Api:
    def __init__(self):
        self._settings = core.Settings()
        self._engine = core.Engine(self._settings)
        self._conv = core.Converter(self._settings)

    # ---- start-up and settings
    def boot(self):
        return {
            "name": "Lumicrea", "version": VERSION, "mac": True,
            "tools": {"ffmpeg": bool(core.ffmpeg_path()), "node": core.have_node()},
            "qualities": ["Best available", "2160p", "1080p", "720p", "480p", "360p"],
            "audio_formats": ["MP3", "M4A", "Original audio"],
            "sub_langs": core.SUB_LANGS,
            "gif_levels": [dict(level=l, name=n, desc=d, width=w, fps=f, colors=c) for l, n, d, w, f, c in core.GIF_LEVELS],
            "mp3_rates": [128, 160, 192, 320],
            "settings": dict(self._settings.d), "default_folder": core.DEFAULTS["folder"],
            "has_browser_tool": False, "home": core.HOME,
        }

    def save_settings(self, patch):
        self._settings.update(patch)
        return ok()

    def set_title(self, title):
        try:
            window.set_title(title)
        except Exception:
            pass
        return ok()

    # ---- downloads
    def poll(self):
        e = self._engine
        return {"jobs": e.rows(), "queue": {"paused": e.paused, "concurrency": e.conc, "gap_seconds": e.gap},
                "converts": self._conv.rows(), "bridge": dict(self._bridge())}

    def start_download(self, p):
        try:
            self._engine.add_single(p)
            return ok()
        except Exception as e:
            return fail(e)

    def start_many(self, p):
        try:
            return ok(**self._engine.add_many(p))
        except Exception as e:
            return fail(e)

    def inspect(self, url):
        try:
            return ok(info=self._engine.inspect(url))
        except Exception as e:
            return fail(core.clean_error(e))

    def cancel(self, id):
        try:
            self._engine.cancel(id)
            return ok(message="Download cancelled.")
        except Exception as e:
            return fail(e)

    def retry(self, id):
        try:
            self._engine.retry(id)
            return ok()
        except Exception as e:
            return fail(e)

    def hide(self, id, hidden=True):
        self._engine.hide(id, hidden)
        return ok()

    def hide_finished(self):
        return ok(ids=self._engine.hide_finished())

    def reveal(self, id):
        j = self._engine.get(id)
        f = j["files"][0] if j and j["files"] else None
        if not f or not os.path.exists(f):
            return fail("The file is no longer there.")
        subprocess.Popen(["open", "-R", f])
        return ok()

    def open_folder(self):
        d = self._settings.d["folder"]
        os.makedirs(d, exist_ok=True)
        subprocess.Popen(["open", d])
        return ok()

    def toggle_queue(self):
        e = self._engine
        e.paused = not e.paused
        return ok(queue={"paused": e.paused, "concurrency": e.conc, "gap_seconds": e.gap})

    def set_queue(self, c, d):
        self._engine.conc, self._engine.gap = int(c), int(d)
        return ok()

    # ---- file pickers and clipboard
    def choose_folder(self):
        r = _dialog("FOLDER", directory=self._settings.d["folder"] if os.path.isdir(self._settings.d["folder"]) else core.HOME)
        return r[0] if r else None

    def choose_cookies(self):
        r = _dialog("OPEN", file_types=("Cookies file (*.txt)",))
        return r[0] if r else None

    def choose_text_file(self):
        r = _dialog("OPEN", file_types=("Text files (*.txt;*.csv)",))
        if not r:
            return None
        try:
            with open(r[0], encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception as e:
            return {"error": str(e)}

    def choose_media(self):
        return _dialog("OPEN", allow_multiple=True,
                       file_types=("Video and audio (*.mp4;*.m4v;*.mov;*.mkv;*.webm;*.avi;*.m4a;*.mp3;*.wav;*.aac;*.flac;*.ogg;*.opus)",))

    def clipboard_text(self):
        return _pb(["pbpaste"]).strip()[:2000] or None

    def clipboard_link(self):
        t = _pb(["pbpaste"]).strip()
        try:
            return core.validate_url(t) if t and "\n" not in t else None
        except ValueError:
            return None

    def copy(self, text):
        _pb(["pbcopy"], str(text))
        return ok()

    def open_url(self, url):
        if str(url).startswith("https://"):
            subprocess.Popen(["open", str(url)])
        return ok()

    # ---- convert
    def convert_add(self, paths, kind, opts):
        n = self._conv.add(paths, kind, opts)
        return ok(count=n) if n else fail("Those files are no longer available. Add them again.")

    def convert_cancel(self, id):
        self._conv.cancel(id)
        return ok()

    def convert_remove(self, id):
        self._conv.remove(id)
        return ok()

    def convert_clear(self):
        self._conv.clear()
        return ok()

    def convert_reveal(self, id):
        i = self._conv.get(id)
        if not i or not i["out"] or not os.path.exists(i["out"]):
            return fail("Nothing to show yet.")
        subprocess.Popen(["open", "-R", i["out"]])
        return ok()

    def open_browser_tool(self):
        return fail("Not available in this version.")

    # ---- Connect AI (not part of this build)
    def _bridge(self):
        return {"state": "idle", "message": "Connect AI is not included in this build yet.", "url": ""}

    def bridge_start(self):
        return ok()

    def bridge_stop(self):
        return ok()


def on_drop(event):
    files = (event.get("dataTransfer") or {}).get("files") or []
    paths = [f.get("pywebviewFullPath") for f in files if (f.get("pywebviewFullPath") or "").lower().endswith(MEDIA_EXT)]
    if paths:
        window.evaluate_js("window.onDroppedFiles(%s)" % json.dumps(paths))


def on_loaded():
    try:
        from webview.dom import DOMEventHandler
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception:
        pass  # the Choose Files button still works


def main():
    global window
    api = Api()
    window = webview.create_window("Lumicrea", url=resource("web", "index.html"), js_api=api,
                                   width=1100, height=760, min_size=(820, 560))
    window.events.loaded += on_loaded
    webview.start()


if __name__ == "__main__":
    main()
