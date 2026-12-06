"""Lumicrea core: settings, link rules, download engine (yt-dlp) and converter (ffmpeg).

No window code lives here, so it can be tested on its own.
"""
import glob
import html as htmlmod
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from urllib.parse import parse_qs, urlparse

HOME = os.path.expanduser("~")
APP_DIR = os.path.join(HOME, "Library", "Application Support", "VideoDesk")
os.makedirs(APP_DIR, exist_ok=True)

# A packaged Mac app starts with a tiny PATH. Add the usual places for node and ffmpeg.
for _p in ("/opt/homebrew/bin", "/usr/local/bin"):
    if _p not in os.environ.get("PATH", ""):
        os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + _p

TERM = {"complete", "failed", "cancelled", "blocked", "partial"}
ACT = {"starting", "downloading", "processing"}

SUB_LANGS = {
    "English": "en", "Spanish": "es", "Russian": "ru", "Hindi": "hi", "French": "fr",
    "German": "de", "Portuguese": "pt", "Italian": "it", "Arabic": "ar", "Japanese": "ja",
    "Korean": "ko", "Chinese (Simplified)": "zh-Hans",
}
GIF_LEVELS = [
    (1, "Smallest", "Tiny files, rough colors", 240, 8, 32),
    (2, "Light", "Quick to share", 360, 10, 64),
    (3, "Balanced", "Good looks, reasonable size", 480, 12, 128),
    (4, "Sharp", "Crisp, bigger files", 640, 15, 256),
    (5, "Best", "Highest quality, largest files", 800, 20, 256),
]

DEFAULTS = {
    "mode": "video", "quality": "Best available", "audio_format": "MP3",
    "folder": os.path.join(HOME, "Movies", "Lumicrea"), "sub_on": False, "sub_lang": "en",
    "notify": True, "clipboard": True, "cookies": "", "page": "download", "gif_level": 3,
    "mp3_kbps": 192, "gif_start": 0, "gif_length": 5, "gif_speed": 1, "convert_kind": "mp3",
    "tr_lang": "en", "tr_ts": False,
}


# ------------------------------------------------------------------ settings
class Settings:
    def __init__(self):
        self.path = os.path.join(APP_DIR, "settings.json")
        self.d = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
            self.d.update({k: v for k, v in saved.items() if k in DEFAULTS})
        except Exception:
            pass

    def update(self, patch):
        for k, v in (patch or {}).items():
            if k in DEFAULTS:
                self.d[k] = v
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.d, f)
        except Exception:
            pass


# ------------------------------------------------------------------ link rules
def validate_url(url):
    msg = "Paste an HTTPS YouTube, Instagram or Pinterest video link."
    url = (url or "").strip()
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
        port = u.port
    except Exception:
        raise ValueError(msg)
    good = any(host == d or host.endswith("." + d) for d in ("youtube.com", "youtu.be", "instagram.com", "pin.it")) \
        or re.search(r"(^|\.)pinterest\.[a-z.]+$", host)
    if u.scheme != "https" or u.username or u.password or (port and port != 443) or not good:
        raise ValueError(msg)
    return url


def parse_items(text, maximum):
    out = set()
    bad = "Items must look like 1-20 or 1-10,15,20-30."
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(bad)
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a:
            raise ValueError(bad)
        out.update(range(a, min(b, maximum) + 1))
    if not out:
        raise ValueError("Those items are outside this playlist (it has %d videos)." % maximum)
    return sorted(out)


def clean_error(e):
    t = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).strip()
    t = re.sub(r"^ERROR:\s*", "", t)
    t = re.sub(r"^\[[^\]]+\]\s*[\w-]*:?\s*", "", t, count=1) if t.startswith("[") else t
    return (t.splitlines() or ["Unknown error"])[0][:200]


def looks_blocked(msg):
    return bool(re.search(r"sign in|log ?in|cookies|not a bot|429|too many requests|rate.?limit", msg, re.I))


# ------------------------------------------------------------------ tools
def ffmpeg_path():
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    return shutil.which("ffmpeg")


def ffmpeg_dir():
    """yt-dlp wants a folder that holds a file named ffmpeg."""
    exe = ffmpeg_path()
    if not exe:
        return None
    d = os.path.join(APP_DIR, "bin")
    os.makedirs(d, exist_ok=True)
    link = os.path.join(d, "ffmpeg")
    try:
        if os.path.islink(link) or os.path.exists(link):
            if os.path.realpath(link) != os.path.realpath(exe):
                os.remove(link)
        if not os.path.exists(link):
            os.symlink(exe, link)
    except Exception:
        return os.path.dirname(exe)
    return d


def have_node():
    return bool(shutil.which("node") or shutil.which("deno") or shutil.which("bun"))


def notify(title, text):
    try:
        esc = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
        subprocess.Popen(["osascript", "-e", 'display notification "%s" with title "%s"' % (esc(text), esc(title))])
    except Exception:
        pass


# ------------------------------------------------------------------ transcripts
def vtt_to_text(raw, stamps=False):
    raw = raw.replace("\r", "")
    lines_out = []  # (start_seconds, text)
    last = ""
    for block in re.split(r"\n\s*\n", raw):
        rows = block.strip().split("\n")
        for i, row in enumerate(rows):
            m = re.match(r"(?:(\d+):)?(\d+):(\d+)[.,](\d+)\s*-->", row.strip())
            if not m:
                continue
            start = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            for line in rows[i + 1:]:
                line = htmlmod.unescape(re.sub(r"<[^>]+>", "", line)).strip()
                if line and line != last:
                    lines_out.append((start, line))
                    last = line
            break
    paras, cur, cur_start, prev = [], [], 0, None
    for start, line in lines_out:
        size = sum(len(x) for x in cur)
        if cur and ((prev is not None and start - prev > 4) or size > 420 or (size > 260 and re.search(r"[.!?]$", cur[-1]))):
            paras.append((cur_start, " ".join(cur)))
            cur = []
        if not cur:
            cur_start = start
        cur.append(line)
        prev = start
    if cur:
        paras.append((cur_start, " ".join(cur)))
    out = []
    for start, text in paras:
        stamp = "[%02d:%02d] " % (start // 60, start % 60) if stamps else ""
        out.append(stamp + text)
    return "\n\n".join(out) + "\n"


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s or "").strip(" .")
    return (s or "video")[:150]


def unique_path(path):
    base, ext = os.path.splitext(path)
    p, k = path, 2
    while os.path.exists(p):
        p = "%s %d%s" % (base, k, ext)
        k += 1
    return p


# ------------------------------------------------------------------ download engine
class Cancelled(Exception):
    pass


class _Quiet:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


class Engine:
    def __init__(self, settings):
        self.settings = settings
        self.jobs = []
        self.lock = threading.RLock()
        self.paused = False
        self.conc = 2
        self.gap = 5
        self.last_start = 0.0
        self.seq = 0
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- job helpers
    def _mk(self, **o):
        self.seq += 1
        j = dict(id=uuid.uuid4().hex, seq=self.seq, title="", url="", status="queued", progress=0, message="",
                 media_type="video", audio_format="MP3", quality="Best available", job_type="single",
                 folder=self.settings.d["folder"], created=time.time(), subtitles=False, sub_lang="en",
                 timestamps=False, items_done=0, items_total=0, items_failed=0, files=[], hidden=False,
                 batch_id=None, cancel=False)
        j.update(o)
        return j

    @staticmethod
    def _args(p):
        mode = p.get("mode") or "video"
        return dict(media_type=mode, quality=p.get("quality") or "Best available",
                    audio_format=p.get("audio_format") or "MP3", subtitles=bool(p.get("subtitles")),
                    sub_lang=p.get("sub_lang") or "en", timestamps=bool(p.get("timestamps")),
                    folder=p.get("folder") or DEFAULTS["folder"])

    def _child(self, j):
        return j["batch_id"] is not None

    # ---- public calls (used by the window)
    def add_single(self, p):
        url = validate_url(p.get("url"))
        with self.lock:
            self.jobs.append(self._mk(url=url, title=url, **self._args(p)))

    def add_many(self, p):
        a = self._args(p)
        self.conc = min(4, max(1, int(p.get("parallel") or 2)))
        self.gap = min(300, max(0, int(p.get("delay") or 0)))
        if p.get("kind") == "playlist":
            url = validate_url(p.get("url"))
            u = urlparse(url)
            if "youtu" not in (u.hostname or "") or not parse_qs(u.query).get("list"):
                raise ValueError("Paste a YouTube playlist link (it contains list=…).")
            with self.lock:
                par = self._mk(url=url, title="YouTube playlist", job_type="playlist", status="expanding",
                               message="Loading playlist…", **a)
                self.jobs.append(par)
            threading.Thread(target=self._expand, args=(par, (p.get("items") or "").strip()), daemon=True).start()
            return {"id": par["id"], "count": None}
        lines = [s.strip() for s in (p.get("text") or "").split("\n") if s.strip()]
        if not lines:
            raise ValueError("Paste at least one link.")
        urls = []
        for i, line in enumerate(lines):
            try:
                urls.append(validate_url(line))
            except ValueError:
                raise ValueError("Line %d is not a supported HTTPS YouTube, Instagram or Pinterest link." % (i + 1))
        uniq = list(dict.fromkeys(urls))
        with self.lock:
            par = self._mk(url=uniq[0], title="Batch of %d link%s" % (len(uniq), "" if len(uniq) == 1 else "s"),
                           job_type="batch", status="downloading", items_total=len(uniq), **a)
            self.jobs.append(par)
            for u in uniq:
                self.jobs.append(self._mk(url=u, title=u, batch_id=par["id"], **a))
        return {"id": par["id"], "count": len(uniq), "duplicates": len(urls) - len(uniq)}

    def get(self, id):
        with self.lock:
            return next((j for j in self.jobs if j["id"] == id), None)

    def cancel(self, id):
        with self.lock:
            j = self.get(id)
            if not j:
                raise ValueError("That download is no longer in the list.")
            group = [j] + ([c for c in self.jobs if c["batch_id"] == id] if j["job_type"] != "single" else [])
            for x in group:
                if x["status"] in TERM:
                    continue
                x["cancel"] = True
                if x["status"] in ("queued", "expanding") or x["job_type"] != "single":
                    x["status"], x["message"] = "cancelled", ""

    def retry(self, id):
        with self.lock:
            j = self.get(id)
            if not j:
                raise ValueError("That download is no longer in the list.")

            def reset(x):
                x.update(status="queued", progress=0, message="", cancel=False)

            if j["job_type"] != "single":
                for c in self.jobs:
                    if c["batch_id"] == id and c["status"] != "complete":
                        reset(c)
                j.update(status="downloading", message="", cancel=False)
            else:
                reset(j)

    def hide(self, id, hidden=True):
        j = self.get(id)
        if j:
            j["hidden"] = hidden

    def hide_finished(self):
        ids = []
        with self.lock:
            parents = {j["id"] for j in self.jobs if j["job_type"] != "single"}
            for j in self.jobs:
                if j["status"] in TERM and not j["hidden"] and j["batch_id"] not in parents:
                    j["hidden"] = True
                    ids.append(j["id"])
        return ids

    ROW = ["id", "title", "url", "status", "progress", "message", "media_type", "audio_format", "quality", "job_type",
           "folder", "created", "subtitles", "sub_lang", "items_done", "items_total", "items_failed"]

    def rows(self):
        with self.lock:
            parents = {j["id"] for j in self.jobs if j["job_type"] != "single"}
            out = []
            for j in reversed(self.jobs):
                if j["hidden"] or j["batch_id"] in parents:
                    continue
                r = {k: j[k] for k in self.ROW}
                r["file"] = j["files"][0] if j["files"] else None
                out.append(r)
            return out

    # ---- scheduler
    def _loop(self):
        while True:
            time.sleep(0.4)
            try:
                self._tick()
            except Exception:
                pass

    def _tick(self):
        now = time.time()
        with self.lock:
            for p in self.jobs:
                if p["job_type"] == "single" or p["status"] in TERM or p["status"] == "expanding":
                    continue
                ch = [c for c in self.jobs if c["batch_id"] == p["id"]]
                if not ch:
                    continue
                done = sum(c["status"] == "complete" for c in ch)
                bad = sum(c["status"] in ("failed", "blocked", "cancelled") for c in ch)
                p.update(items_total=len(ch), items_done=done, items_failed=bad,
                         progress=100.0 * (done + bad) / len(ch), message="%d of %d done" % (done, len(ch)) + (" · %d failed" % bad if bad else ""))
                if done + bad == len(ch):
                    p["status"] = "partial" if bad else "complete"
                    p["message"] = ("%d saved, %d failed" % (done, bad)) if bad else "%d saved" % done
                    if self.settings.d["notify"]:
                        notify("Lumicrea", p["message"])
            if self.paused:
                return
            running = sum(1 for j in self.jobs if j["job_type"] == "single" and j["status"] in ACT)
            for j in self.jobs:
                if running >= self.conc:
                    break
                if j["job_type"] != "single" or j["status"] != "queued":
                    continue
                if now - self.last_start < self.gap:
                    break
                j.update(status="starting", message="Starting", cancel=False)
                self.last_start = now
                running += 1
                threading.Thread(target=self._run, args=(j,), daemon=True).start()

    # ---- one job
    def _opts(self, j):
        o = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "retries": 5,
             "fragment_retries": 5, "socket_timeout": 30, "logger": _Quiet(), "overwrites": False}
        fd = ffmpeg_dir()
        if fd:
            o["ffmpeg_location"] = fd
        ck = self.settings.d.get("cookies")
        if ck and os.path.exists(ck):
            o["cookiefile"] = ck
        return o

    def _run(self, j):
        try:
            with self.lock:
                if j["cancel"]:
                    raise Cancelled()
                j["status"], j["message"] = "downloading", ""
            if j["media_type"] == "transcript":
                path = self._transcript(j)
            elif j["media_type"] == "subtitles":
                path = self._subtitles(j)
            else:
                path = self._media(j)
            if j["cancel"]:
                raise Cancelled()
            with self.lock:
                j["files"] = [path] if path else []
                j.update(status="complete", progress=100,
                         message="Saved with subtitles" if j["subtitles"] else "Saved")
            if self.settings.d["notify"] and not self._child(j):
                notify("Download finished", os.path.basename(path or j["title"]))
        except Cancelled:
            with self.lock:
                j.update(status="cancelled", message="")
        except Exception as e:  # noqa
            msg = clean_error(e)
            with self.lock:
                j["status"] = "blocked" if looks_blocked(msg) else "failed"
                j["message"] = msg

    def _hook(self, j):
        def hook(d):
            if j["cancel"]:
                raise Cancelled()
            info = d.get("info_dict") or {}
            if info.get("title") and j["title"] in ("", j["url"]):
                j["title"] = info["title"]
            if d.get("status") == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if tot:
                    j["progress"] = min(99.0, 100.0 * d.get("downloaded_bytes", 0) / tot)
                sp, eta = d.get("speed"), d.get("eta")
                bits = []
                if sp:
                    bits.append("%.1f MB/s" % (sp / 1048576))
                if eta is not None:
                    bits.append("ETA %d:%02d" % (eta // 60, eta % 60))
                j["message"] = " · ".join(bits)
            elif d.get("status") == "finished":
                j["message"] = ""

        def phook(d):
            if j["cancel"]:
                raise Cancelled()
            if d.get("status") == "started":
                j["status"] = "processing"
                j["message"] = {"video": "Merging to MP4", "audio": "Converting audio"}.get(j["media_type"], "Finishing")

        return hook, phook

    @staticmethod
    def _format(q):
        if q in ("", "Best available"):
            return "bv*[vcodec^=avc1]+ba[ext=m4a]/bv*+ba/b"
        h = int(re.sub(r"\D", "", q) or 1080)
        return ("bv*[height<=%d][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=%d]+ba/b[height<=%d]/b" % (h, h, h))

    def _media(self, j):
        import yt_dlp
        os.makedirs(j["folder"], exist_ok=True)
        o = self._opts(j)
        hook, phook = self._hook(j)
        o.update(outtmpl=os.path.join(j["folder"], "%(title).150B.%(ext)s"), progress_hooks=[hook], postprocessor_hooks=[phook])
        pps = []
        if j["media_type"] == "audio":
            o["format"] = "bestaudio/best"
            if j["audio_format"] in ("MP3", "M4A"):
                pps.append({"key": "FFmpegExtractAudio", "preferredcodec": j["audio_format"].lower(), "preferredquality": "192"})
        else:
            o["format"] = self._format(j["quality"])
            o["merge_output_format"] = "mp4"
        if j["subtitles"]:
            o.update(writesubtitles=True, writeautomaticsub=True, subtitleslangs=[j["sub_lang"]], subtitlesformat="srt/best")
            pps.append({"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"})
        if pps:
            o["postprocessors"] = pps
        start = time.time()
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(j["url"], download=True)
            path = None
            rd = (info or {}).get("requested_downloads") or []
            if rd and rd[0].get("filepath"):
                path = rd[0]["filepath"]
            if not path or not os.path.exists(path):
                path = max((p for p in glob.glob(os.path.join(j["folder"], "*")) if os.path.getmtime(p) >= start - 2
                            and not p.endswith((".srt", ".part", ".ytdl"))), key=os.path.getmtime, default=None)
            if info and info.get("title"):
                j["title"] = info["title"]
        return path

    def _subs_langs(self, info, want):
        manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
        if want != "orig":
            return [want]
        if manual:
            return [next(iter(manual))]
        orig = [k for k in auto if k.endswith("-orig")]
        if orig:
            return [orig[0]]
        if auto:
            return [next(iter(auto))]
        return []

    def _subtitles(self, j):
        import yt_dlp
        os.makedirs(j["folder"], exist_ok=True)
        o = self._opts(j)
        hook, _ = self._hook(j)
        o.update(skip_download=True, writesubtitles=True, writeautomaticsub=True, subtitleslangs=[j["sub_lang"]],
                 subtitlesformat="srt/best", outtmpl=os.path.join(j["folder"], "%(title).150B.%(ext)s"),
                 progress_hooks=[hook], postprocessors=[{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}])
        start = time.time()
        with yt_dlp.YoutubeDL(o) as y:
            info = y.extract_info(j["url"], download=True)
        j["title"] = (info or {}).get("title") or j["title"]
        subs = (info or {}).get("requested_subtitles") or {}
        for s in subs.values():
            if s.get("filepath") and os.path.exists(s["filepath"]):
                return s["filepath"]
        found = [p for p in glob.glob(os.path.join(j["folder"], "*.srt")) if os.path.getmtime(p) >= start - 2]
        if not found:
            raise ValueError("No subtitles found for this language.")
        return max(found, key=os.path.getmtime)

    def _transcript(self, j):
        import yt_dlp
        os.makedirs(j["folder"], exist_ok=True)
        base = self._opts(j)
        with yt_dlp.YoutubeDL(dict(base)) as y:
            info = y.extract_info(j["url"], download=False)
        j["title"] = info.get("title") or j["title"]
        langs = self._subs_langs(info, j["sub_lang"])
        if not langs:
            raise ValueError("This video has no captions.")
        tmp = tempfile.mkdtemp(prefix="lumicrea-")
        try:
            o = dict(base)
            o.update(skip_download=True, writesubtitles=True, writeautomaticsub=True, subtitleslangs=langs,
                     subtitlesformat="vtt", outtmpl=os.path.join(tmp, "t.%(ext)s"))
            with yt_dlp.YoutubeDL(o) as y:
                y.extract_info(j["url"], download=True)
            files = glob.glob(os.path.join(tmp, "*.vtt"))
            if not files:
                raise ValueError("This video has no captions.")
            with open(files[0], encoding="utf-8", errors="replace") as f:
                text = vtt_to_text(f.read(), j["timestamps"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not text.strip():
            raise ValueError("This video has no captions.")
        out = unique_path(os.path.join(j["folder"], safe_name(j["title"]) + ".txt"))
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        return out

    def _expand(self, par, items):
        try:
            import yt_dlp
            o = self._opts(par)
            o.update(extract_flat="in_playlist", noplaylist=False)
            with yt_dlp.YoutubeDL(o) as y:
                info = y.extract_info(par["url"], download=False)
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise ValueError("This playlist has no videos.")
            picks = parse_items(items, len(entries)) if items else list(range(1, len(entries) + 1))
            a = {k: par[k] for k in ("media_type", "quality", "audio_format", "subtitles", "sub_lang", "timestamps", "folder")}
            with self.lock:
                par["title"] = info.get("title") or par["title"]
                for n in picks:
                    e = entries[n - 1]
                    u = e.get("url") or ("https://www.youtube.com/watch?v=" + str(e.get("id")))
                    self.jobs.append(self._mk(url=u, title=e.get("title") or u, batch_id=par["id"], **a))
                par.update(status="downloading", items_total=len(picks), message="")
        except Exception as e:  # noqa
            with self.lock:
                par.update(status="failed", message=clean_error(e))

    def inspect(self, url):
        import yt_dlp
        url = validate_url(url)
        o = self._opts({})
        with yt_dlp.YoutubeDL(o) as y:
            i = y.extract_info(url, download=False)
        heights = sorted({f["height"] for f in (i.get("formats") or []) if f.get("height") and f.get("vcodec") != "none"})
        manual = [k for k in (i.get("subtitles") or {}) if k != "live_chat"]
        return {"title": i.get("title"), "uploader": i.get("uploader") or i.get("channel"),
                "duration": i.get("duration"), "thumbnail": i.get("thumbnail"), "resolutions": heights[-6:],
                "captions": {"manual": manual, "auto": bool(i.get("automatic_captions"))}}


# ------------------------------------------------------------------ converter (MP3 and GIF)
class Converter:
    def __init__(self, settings):
        self.settings = settings
        self.items = []
        self.lock = threading.RLock()
        self.running = False
        self.procs = {}

    def add(self, paths, kind, opts):
        n = 0
        with self.lock:
            for p in paths:
                if os.path.isfile(p):
                    self.items.append(dict(id=uuid.uuid4().hex, name=os.path.basename(p), src=p, kind=kind, opts=opts,
                                           status="queued", progress=0, size=0, message="", out=None, cancel=False))
                    n += 1
            if n and not self.running:
                self.running = True
                threading.Thread(target=self._worker, daemon=True).start()
        return n

    def rows(self):
        with self.lock:
            return [{k: i[k] for k in ("id", "name", "kind", "status", "progress", "size", "message")} for i in self.items]

    def cancel(self, id):
        with self.lock:
            for i in self.items:
                if i["id"] == id:
                    i["cancel"] = True
                    if i["status"] == "queued":
                        i["status"] = "cancelled"
                    p = self.procs.get(id)
                    if p:
                        p.terminate()

    def remove(self, id):
        with self.lock:
            self.items = [i for i in self.items if not (i["id"] == id and i["status"] != "running")]

    def clear(self):
        with self.lock:
            self.items = [i for i in self.items if i["status"] in ("running", "queued")]

    def get(self, id):
        with self.lock:
            return next((i for i in self.items if i["id"] == id), None)

    def _worker(self):
        while True:
            with self.lock:
                it = next((i for i in self.items if i["status"] == "queued"), None)
                if not it:
                    self.running = False
                    return
                it["status"] = "running"
            try:
                self._convert(it)
                it["status"], it["progress"] = "done", 100
            except Exception as e:  # noqa
                it["status"] = "cancelled" if it["cancel"] else "failed"
                it["message"] = str(e)[:160]

    @staticmethod
    def _duration(ff, src):
        r = subprocess.run([ff, "-i", src], capture_output=True, text=True)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0

    def _convert(self, it):
        ff = ffmpeg_path()
        if not ff:
            raise RuntimeError("FFmpeg was not found.")
        folder = self.settings.d["folder"]
        os.makedirs(folder, exist_ok=True)
        stem = os.path.splitext(it["name"])[0]
        o = it["opts"]
        total = self._duration(ff, it["src"])
        if it["kind"] == "gif":
            lv = next((l for l in GIF_LEVELS if l[0] == int(o.get("level", 3))), GIF_LEVELS[2])
            width, fps, colors = lv[3], lv[4], lv[5]
            spd = max(0.5, min(3.0, float(o.get("speed", 1))))
            start = max(0.0, float(o.get("start", 0)))
            length = max(0.5, float(o.get("length", 5)))
            if total:
                start = min(start, max(0.0, total - 0.5))
                length = min(length, total - start)
            dither = "sierra2_4a" if lv[0] >= 3 else "none"
            vf = ("setpts=PTS/%s,fps=%d,scale='min(%d,iw)':-1:flags=lanczos,split[a][b];"
                  "[a]palettegen=max_colors=%d[p];[b][p]paletteuse=dither=%s" % (spd, fps, width, colors, dither))
            out = unique_path(os.path.join(folder, stem + ".gif"))
            cmd = [ff, "-y", "-loglevel", "error", "-ss", str(start), "-t", str(length), "-i", it["src"], "-an", "-vf", vf,
                   "-loop", "0", "-progress", "pipe:1", "-nostats", out]
            total = length / spd
        else:
            out = unique_path(os.path.join(folder, stem + ".mp3"))
            cmd = [ff, "-y", "-loglevel", "error", "-i", it["src"], "-vn", "-map_metadata", "0", "-codec:a", "libmp3lame",
                   "-b:a", "%dk" % int(o.get("kbps", 192)), "-progress", "pipe:1", "-nostats", out]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with self.lock:
            self.procs[it["id"]] = p
        for line in p.stdout:
            m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
            if m and total:
                it["progress"] = min(99.0, int(m.group(1)) / 1e6 / total * 100)
        err = p.stderr.read()
        p.wait()
        with self.lock:
            self.procs.pop(it["id"], None)
        if it["cancel"]:
            if os.path.exists(out):
                os.remove(out)
            raise RuntimeError("cancelled")
        if p.returncode != 0 or not os.path.exists(out):
            tail = [l for l in err.strip().splitlines() if l.strip()]
            raise RuntimeError(tail[-1] if tail else "Could not convert this file.")
        it["out"], it["size"] = out, os.path.getsize(out)
