#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SE Gap Finder 1.4
=================
Copyright (c) 2026 Fabrice B. MOUVEAU. Released under the MIT License (see LICENSE.txt).

Finds speech in the audio that is NOT covered by any subtitle cue (WebVTT or SRT),
so cue timings can be fixed in Subtitle Edit.

For every subtitle it produces:
  <name>.vtt.SE.bookmarks  Subtitle Edit bookmarks on every cue to fix (gold icon next to the
                           cue number + a note). The subtitle file itself is NOT modified.
  <name>.gaps.html         visual report (waveform snippet for every problem)
  <name>.gaps.csv          same list for Excel

Usage
  python se_gap_finder.py video.mp4 subtitles.vtt
  python se_gap_finder.py "C:\\folder\\with\\videos_and_vtts"        (batch)
  python se_gap_finder.py --clear subtitles.vtt                      (remove the gap bookmarks)

Requires: Python 3.8+, numpy (pip install numpy), ffmpeg (in PATH, or the copy that
Subtitle Edit downloads; or give --ffmpeg "C:\\path\\ffmpeg.exe").
"""

VERSION = "1.4.0"
AUTHOR = "Fabrice B. MOUVEAU"
COPYRIGHT = f"\u00a9 2026 {AUTHOR}"

import argparse
import bisect
import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import webbrowser

try:
    import numpy as np
except ImportError:          # reported properly in main() / plugin mode
    np = None

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

SR = 16000                 # analysis sample rate
HOP = 160                  # 10 ms hop
WIN = 400                  # 25 ms window
NFFT = 512
FPS = SR / HOP             # 100 frames per second
OFF = (WIN - HOP) / 2 / SR  # frame -> time offset
CENTER = WIN / 2 / SR
BAND = (150.0, 4000.0)     # speech band, ignores rumble/hum and hiss
MARK = "⚠ GAP"
SUB_EXT = (".vtt", ".srt")
MEDIA_EXT = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".mpg", ".mpeg",
             ".ts", ".mts", ".m2ts", ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg",
             ".opus", ".wma")
GENERATED = ".gaps-marked"

# type: (label in the report, colour, text colour on it). Red is reserved for missing lines.
TYPE_STYLE = {
    "MISSING": ("Missing lines", "#ff2d2d", "#fff"),
    "AFTER": ("End too early", "#ff9f1a", "#111"),
    "BEFORE": ("Start too late", "#ffd21a", "#111"),
    "BETWEEN": ("In between", "#4aa3ff", "#111"),
    "ORPHAN": ("No cue nearby", "#a07cff", "#111"),
    "SILENT": ("Cue over silence", "#2ec4b6", "#111"),
    "BREATH": ("Probably a breath", "#8a8a8a", "#111"),
}

TYPE_INFO = {
    "BETWEEN": ("Speech fills the gap between two cues",
                "#{p} probably ends too early and/or #{n} starts too late."),
    "AFTER": ("Speech continues after the cue ends",
              "#{p} ends too early: extend its end to ≈ {end}."),
    "BEFORE": ("Speech starts before the cue",
               "#{n} starts too late: move its start to ≈ {start}."),
    "ORPHAN": ("Speech/sound with no cue next to it",
               "Missing subtitle, a neighbouring cue shifted, or just music/noise."),
    "MISSING": ("A long stretch of speech has no subtitle",
                "Probably a missing line between #{p} and #{n} (or one of them is far off its audio)."),
    "BREATH": ("No voiced sound in it",
               "Probably a breath or a sigh: usually nothing to fix."),
}


# ----------------------------------------------------------------------------- time
TIME_RE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def parse_time(s):
    m = TIME_RE.search(s)
    if not m:
        raise ValueError(s)
    h, mi, se, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")) / 1000.0


def fmt_time(t, sep="."):
    ms = int(round(max(t, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def fmt_short(t):
    m, s = divmod(max(t, 0), 60)
    return f"{int(m):02d}:{s:04.1f}"


# ------------------------------------------------------------------------ subtitles
# Code pages used for subtitles in the supported languages, most common first (ties go to the first).
LEGACY_ENCODINGS = ["cp1252", "cp1250", "cp1254", "cp1251", "cp1253", "cp1255", "cp932", "cp949", "gb18030",
                    "big5", "koi8_r"]
_LETTERS = set(
    "àáâãäåæçèéêëìíîïñòóôõöøùúûüÿœßÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÛÜŸŒ"     # es fr de it pt nl no sv da
    "ğıışşĞİŞąćęłńśźżĄĆĘŁŃŚŹŻ"                                            # tr pl
    "αβγδεζηθικλμνξοπρσςτυφχψωάέήίόύώϊϋΐΰΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩΆΈΉΊΌΎΏΪΫ"  # el
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"    # ru
    "אבגדהוזחטיכךלמםנןסעפףצץקרשת"                                         # he
    "«»„“”‘’‚–—…¿¡·°€")
_GREEK_TONOS = set("άέήίόύώΐΰΆΈΉΊΌΎΏ")


def _plausibility(text):
    """How much a decoded text looks like real subtitles in the supported languages."""
    score, prev = 0.0, " "
    for ch in text:
        o = ord(ch)
        if o < 128:
            prev = ch
            continue
        if ch in _LETTERS:
            score += 1
            if prev.isalpha() and prev.islower() and ch.isupper():
                score -= 2                    # cAPITALS inside a word = wrong Cyrillic/Greek code page
        elif 0x3040 <= o <= 0x30FF:          # kana: Japanese
            score += 2
        elif 0xAC00 <= o <= 0xD7A3:          # Hangul: only the common syllables count
            try:
                ch.encode("euc_kr")
                score += 1
            except UnicodeEncodeError:
                score -= 3
        elif 0x4E00 <= o <= 0x9FFF:          # Chinese characters: common ones count
            try:
                ch.encode("gb2312")
                score += 1
            except UnicodeEncodeError:
                try:
                    ch.encode("big5")
                    score += 1
                except UnicodeEncodeError:
                    score -= 1
            if prev.isascii() and prev.isalpha():
                score -= 2                    # Latin letter glued to a CJK character
        elif 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
            score += 1                        # CJK punctuation, full-width forms
        else:
            score -= 3                        # symbols, rare letters, control characters
        prev = ch
    cyr = re.findall(r"[а-яё]{3,}", text)
    if len(cyr) >= 3 and not re.search(r"[А-ЯЁ]", text):
        score -= 2 * len(cyr)                 # Russian always has capitals; Hebrew read as Cyrillic has none
    greek = re.findall(r"[α-ωά-ώΐΰϊϋ]{4,}", text)
    if greek:                                 # real Greek: most long words carry an accent
        bare = sum(1 for w in greek if not (set(w) & _GREEK_TONOS))
        score -= 2 * max(0, bare - len(greek) // 3)
    return score


def decode_subtitle(raw):
    """UTF-8 / UTF-16, else the legacy code page the file was saved in (Cyrillic, Greek, Hebrew,
    Turkish, Polish, Western European, Japanese, Chinese, Korean). Returns (text, encoding)."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"
    try:
        return raw.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        pass
    best = None
    for enc in LEGACY_ENCODINGS:
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        sc = _plausibility(text)
        if best is None or sc > best[0]:
            best = (sc, text, enc)
    if best:
        return best[1], best[2]
    return raw.decode("cp1252", errors="replace"), "cp1252"


# ------------------------------------------------------------ multilingual display
_SCRIPTS = (("ja", re.compile(r"[\u3040-\u30ff]")), ("ko", re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")),
            ("zh", re.compile(r"[\u4e00-\u9fff]")), ("he", re.compile(r"[\u0590-\u05ff]")),
            ("el", re.compile(r"[\u0370-\u03ff]")), ("ru", re.compile(r"[\u0400-\u04ff]")))


def script_lang(texts):
    """Language tag guessed from the writing system, so the browser picks the right glyphs
    (Japanese vs Chinese forms of the same characters). '' for Latin-script languages."""
    sample = " ".join(texts[:400])
    for tag, rx in _SCRIPTS:                 # kana first: Japanese also uses Chinese characters
        if len(rx.findall(sample)) >= 5:
            return tag
    return ""


def text_width(s):
    """Width in 'Latin character' units: Chinese/Japanese/Korean characters are about twice as wide."""
    return sum(1.8 if unicodedata.east_asian_width(ch) in "WF" else 1.0 for ch in s)


def fit_text(s, units):
    if text_width(s) <= units:
        return s
    out, w = "", 0.0
    for ch in s:
        cw = 1.8 if unicodedata.east_asian_width(ch) in "WF" else 1.0
        if w + cw > units - 1:
            break
        out, w = out + ch, w + cw
    return out + "…"


def subtext(t, lang, block=False):
    """Subtitle text in the report: direction from its own first letters (Hebrew = right to left)."""
    tag = "div" if block else "bdi"
    la = f" lang='{lang}'" if lang else ""
    return f"<{tag} class='st' dir='auto'{la}>{html.escape(t)}</{tag}>"


class Cue:
    __slots__ = ("idx", "start", "end", "text", "block", "marker")

    def __init__(self, idx, start, end, text, block):
        self.idx, self.start, self.end, self.text, self.block = idx, start, end, text, block
        self.marker = text.strip().startswith(MARK)

    @property
    def plain(self):
        t = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", self.text)
        return " ".join(t.split())


class SubDoc:
    """Block-preserving WebVTT / SRT reader-writer (header, styles, notes are kept)."""

    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        self.bom = raw.startswith(b"\xef\xbb\xbf")
        text, self.enc = decode_subtitle(raw)
        self.nl = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.kind = "srt" if path.lower().endswith(".srt") else "vtt"
        self.trail = max(1, len(text) - len(text.rstrip("\n")))
        self.blocks = re.split(r"\n(?:[ \t]*\n)+", text.strip("\n"))
        self.all_cues = []
        for bi, b in enumerate(self.blocks):
            lines = b.split("\n")
            for li, line in enumerate(lines[:3]):
                if "-->" in line:
                    a, z = line.split("-->", 1)
                    try:
                        st, en = parse_time(a), parse_time(z)
                    except ValueError:
                        break
                    self.all_cues.append(Cue(0, st, en, "\n".join(lines[li + 1:]), bi))
                    break
        # numbering like Subtitle Edit, ignoring old markers
        for i, c in enumerate(self.all_cues, 1):
            c.idx = i              # same number as Subtitle Edit's "#" column
        self.cues = [c for c in self.all_cues if not c.marker]
        self.marker_count = len(self.all_cues) - len(self.cues)

    def _block(self, start, end, text):
        if self.kind == "srt":
            return f"0\n{fmt_time(start, ',')} --> {fmt_time(end, ',')}\n{text}"
        return f"{fmt_time(start)} --> {fmt_time(end)}\n{text}"

    def write(self, path, inserts=()):
        """Write the subtitle without old markers, plus new marker cues (start, end, text)."""
        ins = sorted(inserts)
        k = 0
        by_block = {c.block: c for c in self.all_cues}
        out = []
        for bi, b in enumerate(self.blocks):
            c = by_block.get(bi)
            if c is not None:
                if c.marker:
                    continue
                while k < len(ins) and ins[k][0] < c.start:
                    out.append(self._block(*ins[k]))
                    k += 1
            out.append(b)
        out.extend(self._block(*x) for x in ins[k:])
        if self.kind == "srt":
            n = 0
            for i, b in enumerate(out):
                lines = b.split("\n")
                if len(lines) > 1 and "-->" in lines[1] and lines[0].strip().isdigit():
                    n += 1
                    lines[0] = str(n)
                    out[i] = "\n".join(lines)
        data = ("\n\n".join(out) + "\n" * self.trail).replace("\n", self.nl)
        with open(path, "wb") as f:
            if self.bom:
                f.write(b"\xef\xbb\xbf")
            f.write(data.encode(self.enc, errors="replace"))


# ---------------------------------------------------------------------------- audio
def find_ffmpeg(explicit=None):
    if explicit:
        return explicit
    p = shutil.which("ffmpeg")
    if p:
        return p
    cands = []
    for var in ("APPDATA", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(var)
        if base:
            cands += [os.path.join(base, "Subtitle Edit", "ffmpeg", "ffmpeg.exe"),
                      os.path.join(base, "Subtitle Edit", "ffmpeg.exe"),
                      os.path.join(base, "Subtitle Edit", "ffmpeg", "bin", "ffmpeg.exe")]
    home = os.path.expanduser("~")
    cands += [os.path.join(home, ".config", "Subtitle Edit", "ffmpeg", "ffmpeg"),       # Subtitle Edit on Mac/Linux
              "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/opt/local/bin/ffmpeg", "/usr/bin/ffmpeg"]
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(here, "ffmpeg.exe"), os.path.join(here, "ffmpeg")]
    for c in cands:
        if os.path.isfile(c):
            return c
    raise RuntimeError("ffmpeg was not found. Put ffmpeg.exe next to this script, add it to PATH,\n"
                       "or run with --ffmpeg \"C:\\path\\to\\ffmpeg.exe\"")


def load_audio(path, ffmpeg):
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1",
           "-ar", str(SR), "-f", "s16le", "-"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("ffmpeg could not read the audio:\n" + r.stderr.decode(errors="replace"))
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def band_energy_db(x):
    if len(x) < WIN:
        x = np.pad(x, (0, WIN - len(x)))
    view = np.lib.stride_tricks.sliding_window_view(x, WIN)[::HOP]
    n = view.shape[0]
    win = np.hanning(WIN).astype(np.float32)
    freqs = np.fft.rfftfreq(NFFT, 1.0 / SR)
    band = (freqs >= BAND[0]) & (freqs <= BAND[1])
    out = np.empty(n, dtype=np.float64)
    step = 8192
    for i in range(0, n, step):
        sp = np.abs(np.fft.rfft(view[i:i + step] * win, NFFT, axis=1)) ** 2
        out[i:i + step] = 10.0 * np.log10(sp[:, band].sum(axis=1) + 1e-12)
    return np.convolve(out, np.ones(3) / 3.0, mode="same")


VAD_MODEL = "silero_vad.onnx"


def find_silero_model():
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.path.join(here, VAD_MODEL)]
    try:
        import importlib.util
        spec = importlib.util.find_spec("silero_vad")
        for loc in (spec.submodule_search_locations or []) if spec else []:
            cands.append(os.path.join(loc, "data", VAD_MODEL))
    except Exception:
        pass
    return next((c for c in cands if os.path.isfile(c)), None)


def silero_probs(x, model_path):
    """Voice probability for every 32 ms chunk (Silero VAD, MIT licence, via onnxruntime)."""
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = 1
    sess = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
    n, ctx = 512, 64
    xx = np.concatenate([x, np.zeros((-len(x)) % n, np.float32)]).astype(np.float32)
    state = np.zeros((2, 1, 128), np.float32)
    context = np.zeros((1, ctx), np.float32)
    sr = np.array(SR, dtype=np.int64)
    probs = np.empty(len(xx) // n, np.float32)
    for i in range(len(probs)):
        inp = np.concatenate([context, xx[i * n:(i + 1) * n][None, :]], axis=1)
        out, state = sess.run(None, {"input": inp, "state": state, "sr": sr})
        probs[i] = float(np.ravel(out)[0])
        context = inp[:, -ctx:]
    return probs


def voicing(x, win=640, lag_min=32, lag_max=228):
    """Periodicity per 10 ms frame, 0 (noise) to 1 (perfectly periodic): the normalised
    autocorrelation peak at pitch lags of 70-500 Hz. Vowels and voiced consonants score high;
    breaths, sighs and other air noise score low."""
    xx = np.concatenate([np.zeros(120, np.float32), x, np.zeros(win, np.float32)])
    n = 1 + max(0, (len(x) - WIN)) // HOP
    view = np.lib.stride_tricks.sliding_window_view(xx, win)[::HOP][:n]
    w = np.hanning(win).astype(np.float32)
    wac = np.fft.irfft(np.abs(np.fft.rfft(w, 1024)) ** 2)[:lag_max + 1]
    norm = wac[lag_min:] / wac[0]
    out = np.zeros(n, np.float32)
    for i in range(0, n, 4096):
        f = view[i:i + 4096] * w
        r = np.fft.irfft(np.abs(np.fft.rfft(f, 1024, axis=1)) ** 2, axis=1)[:, :lag_max + 1]
        rn = (r[:, lag_min:] / (r[:, :1] + 1e-12)) / norm
        out[i:i + len(f)] = np.clip(rn.max(axis=1), 0, 1)
    return out


def runs(mask):
    m = np.concatenate(([0], mask.astype(np.int8), [0]))
    d = np.diff(m)
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


class Analysis:
    def __init__(self, x, threshold=0.30, min_pause=0.15, min_speech=0.06, vad=None, vad_threshold=0.5):
        self.db = db = band_energy_db(x)
        self.n = len(db)
        self.duration = len(x) / SR
        active = db[db > -100]          # ignore digital silence
        if active.size == 0:
            active = np.array([-100.0, -99.0])
        self.floor = float(np.percentile(active, 10))
        self.peak = float(np.percentile(active, 99))
        dyn = max(self.peak - self.floor, 1.0)
        self.hi = self.floor + max(6.0, threshold * dyn)
        self.lo = self.floor + max(4.0, 0.65 * (self.hi - self.floor))
        above_hi = db >= self.hi
        segs = [(s, e) for s, e in runs(db >= self.lo) if above_hi[s:e].any()]
        merged = []
        for s, e in segs:
            if merged and s - merged[-1][1] < min_pause * FPS:
                merged[-1] = (merged[-1][0], e)
            else:
                merged.append((s, e))
        self.centers = np.arange(self.n) / FPS + CENTER
        v = voicing(x)
        self.periodicity = np.zeros(self.n, np.float32)
        self.periodicity[:min(len(v), self.n)] = v[:self.n]
        speech = np.zeros(self.n, dtype=bool)
        for s, e in merged:
            speech[s:e] = True
        self.mode = "energy"
        if vad is not None:
            # Silero says WHERE there is a voice (ignores music/noise); energy gives the precise edges.
            idx = np.minimum((self.centers / 0.032).astype(int), len(vad) - 1)
            p = vad[idx]
            voice = np.zeros(self.n, dtype=bool)
            for s, e in runs(p >= vad_threshold - 0.15):
                if (p[s:e] >= vad_threshold).any():
                    voice[s:e] = True
            pad = int(0.06 * FPS)
            grown = voice.copy()
            for s, e in runs(voice):
                grown[max(0, s - pad):e + pad] = True
            speech &= grown
            self.mode = "silero+energy"
        self.speech = np.zeros(self.n, dtype=bool)
        for s, e in runs(speech):
            if e - s >= min_speech * FPS:
                self.speech[s:e] = True

    def frames(self, t0, t1):
        return (int(np.searchsorted(self.centers, t0)), int(np.searchsorted(self.centers, t1)))

    def voiced_ms(self, s, e):
        """Milliseconds of clearly voiced sound (vocal-cord vibration) in frames s..e."""
        return int(((self.periodicity[s:e] >= 0.5) & self.speech[s:e]).sum() * 1000 / FPS)

    def strength(self, s, e):
        below = self.peak - float(self.db[s:e].max())
        return ("strong" if below < 10 else "medium" if below < 20 else "weak"), below


# ------------------------------------------------------------------------- findings
BREATH_VOICED_MS = 60        # less voiced sound than this (and under 15 %) = probably a breath


def find_gaps(an, cues, min_gap=0.10, silent_ratio=0.10, missing_min=1.0, breath_check=True):
    """Returns (gaps, silent, breaths).
    gaps    = uncovered speech, one finding per timing problem; when one gap between two cues
              holds missing_min seconds or more of uncovered speech, it is ONE 'MISSING' finding;
    breaths = uncovered sound with (almost) no voiced sound: listed separately, never bookmarked."""
    covered = np.zeros(an.n, dtype=bool)
    for c in cues:
        s, e = an.frames(c.start, c.end)
        covered[s:e] = True
    srt = sorted(cues, key=lambda c: c.start)
    starts = [c.start for c in srt]
    by_end = sorted(cues, key=lambda c: c.end)
    ends = [c.end for c in by_end]
    eps = 0.03
    gaps = []
    for s, e in runs(an.speech & ~covered):
        if (e - s) / FPS < min_gap - 1e-9:
            continue
        t0, t1 = s / FPS + OFF, e / FPS + OFF
        i = bisect.bisect_right(ends, t0 + eps) - 1
        prev = by_end[i] if i >= 0 else None
        j = bisect.bisect_left(starts, t1 - eps)
        nxt = srt[j] if j < len(srt) else None
        tp = prev is not None and t0 - prev.end <= eps
        tn = nxt is not None and nxt.start - t1 <= eps
        if tp:
            t0 = prev.end        # snap to the cue edge (removes 10 ms frame rounding)
        if tn:
            t1 = nxt.start
        kind = "BETWEEN" if tp and tn else "AFTER" if tp else "BEFORE" if tn else "ORPHAN"
        st, below = an.strength(s, e)
        voiced = an.voiced_ms(s, e)
        breath = breath_check and voiced < BREATH_VOICED_MS and voiced < 0.15 * (e - s) * 1000 / FPS
        gaps.append(dict(start=t0, end=t1, dur=t1 - t0, kind=kind, prev=prev, next=nxt,
                         strength=st, below_peak=below, voiced_ms=voiced, breath=breath, side=kind))
    # one gap between two cues = one group; a lot of uncovered speech there = a missing line
    groups, order = {}, []
    for g in gaps:
        key = (id(g["prev"]), id(g["next"]))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(g)
    found, breaths = [], []
    for key in order:
        grp = groups[key]
        speech = [g for g in grp if not g["breath"]]
        total = sum(g["dur"] for g in speech)
        if speech and total >= missing_min - 1e-9 and (len(speech) > 1 or speech[0]["kind"] != "ORPHAN"
                                                       or speech[0]["dur"] >= missing_min):
            a, b = min(g["start"] for g in speech), max(g["end"] for g in speech)
            best = min(speech, key=lambda g: g["below_peak"])
            found.append(dict(start=a, end=b, dur=b - a, speech=total, kind="MISSING", prev=grp[0]["prev"],
                              next=grp[0]["next"], strength=best["strength"], below_peak=best["below_peak"],
                              voiced_ms=sum(g["voiced_ms"] for g in speech), breath=False, side="MISSING",
                              parts=len(speech)))
            breaths += [g for g in grp if g["breath"] and not (a <= g["start"] and g["end"] <= b)]
        else:
            found += speech
            breaths += [g for g in grp if g["breath"]]
    for g in breaths:
        g["kind"] = "BREATH"
    found.sort(key=lambda g: g["start"])
    breaths.sort(key=lambda g: g["start"])
    silent = []
    for c in cues:
        s, e = an.frames(c.start, c.end)
        if c.end - c.start >= 0.4 and e > s and an.speech[s:e].mean() < silent_ratio:
            silent.append(dict(cue=c, ratio=float(an.speech[s:e].mean())))
    return found, silent, breaths


BM_PREFIX = "[GAP]"


def se_time(t):
    return fmt_time(t, ",")     # as Subtitle Edit displays it


def cues_to_fix(g):
    """[(cue, bookmark note)] for one uncovered-speech finding."""
    p, n, d = g["prev"], g["next"], g["dur"]
    a, b = se_time(g["start"]), se_time(g["end"])
    k = g["kind"]
    if k == "BREATH":                       # never bookmarked: only used to label the report
        k = g.get("side", "ORPHAN")
        return [(c, "") for c in ((p,) if k == "AFTER" else (n,) if k == "BEFORE" else (p, n)) if c]
    if k == "MISSING":
        sp = g.get("speech", d)
        out = []
        if p:
            out.append((p, f"{BM_PREFIX} !! MISSING LINE !! {sp:.1f}s of speech with no subtitle after this cue ({a} - {b})"
                           + (f", before #{n.idx}." if n else ".")))
        if n:
            out.append((n, f"{BM_PREFIX} !! MISSING LINE !! {sp:.1f}s of speech with no subtitle before this cue ({a} - {b})"
                           + (f", after #{p.idx}." if p else ".")))
        return out
    if k == "AFTER":
        return [(p, f"{BM_PREFIX} END TOO EARLY: speech continues {d:.2f}s after this cue (until {b}). Extend the end.")]
    if k == "BEFORE":
        return [(n, f"{BM_PREFIX} START TOO LATE: speech starts {d:.2f}s before this cue (from {a}). Move the start earlier.")]
    if k == "BETWEEN":
        return [(p, f"{BM_PREFIX} IN BETWEEN: {d:.2f}s of speech between this cue and #{n.idx} ({a} - {b}). End too early?"),
                (n, f"{BM_PREFIX} IN BETWEEN: {d:.2f}s of speech between #{p.idx} and this cue ({a} - {b}). Start too late?")]
    out = []
    if p:
        out.append((p, f"{BM_PREFIX} NO CUE NEARBY: {d:.2f}s of speech with no cue after this one ({a} - {b}). Missing subtitle or shifted cue?"))
    if n:
        out.append((n, f"{BM_PREFIX} NO CUE NEARBY: {d:.2f}s of speech with no cue before this one ({a} - {b}). Missing subtitle or shifted cue?"))
    return out


def cue_label(cs):
    nums = sorted({c.idx for c, _ in cs})
    if not nums:
        return ""
    if len(nums) == 1:
        return f"Cue #{nums[0]}"
    return f"Cues #{nums[0]}–{nums[1]}" if nums[1] == nums[0] + 1 else "Cues " + " / ".join(f"#{x}" for x in nums)


def bookmarks_path(sub_path):
    return sub_path + ".SE.bookmarks"     # exactly what Subtitle Edit reads (BookmarkPersistence)


def read_bookmarks(path):
    """{0-based index: {"txt", "clr"}} plus the raw 'forced' list newer Subtitle Edit versions keep there."""
    import json
    if not os.path.isfile(path):
        return {}, []
    try:
        data = json.loads(open(path, encoding="utf-8-sig").read(), strict=False)
        marks = {int(b["idx"]): {"txt": str(b.get("txt", "")), "clr": int(b.get("clr", 0) or 0)}
                 for b in data.get("bookmarks", []) if "idx" in b}
        return marks, list(data.get("forced", []))
    except Exception:
        bak = path + ".bak"
        shutil.copy2(path, bak)
        print(f"! Could not read {os.path.basename(path)} (copied to {os.path.basename(bak)})")
        return {}, []


def write_bookmarks(sub_path, notes, starts=None):
    """notes: {0-based index: text}; starts: {index: start in ms}. Keeps your own bookmarks (and
    their colours) and the 'forced' marks, replaces old [GAP] notes. Readable by every SE 5 version."""
    import json
    path = bookmarks_path(sub_path)
    old, forced = read_bookmarks(path)
    starts = starts or {}
    marks = {}
    for i in sorted(set(old) | set(notes)):
        o = old.get(i)
        txt = merge_bookmark(o["txt"] if o else None, notes.get(i))
        if txt is None:
            continue
        clr = bookmark_color(notes[i]) if i in notes else (o["clr"] if o else 0)
        marks[i] = (txt, clr)
    if not marks and not forced:
        if os.path.isfile(path):
            os.remove(path)
        return path, 0

    def enc(t):   # same escaping as Subtitle Edit; avoid sequences its tiny parser trips on
        t = " ".join(t.split()).replace("\\", "/").replace('"', "'")
        return t.replace("{", "(").replace("}", ")")

    def entry(i, txt, clr):
        ms = f'"ms":{int(round(starts[i]))},' if i in starts else ""
        return '{%s"idx":%d,"txt":"%s"%s}' % (ms, i, enc(txt), f',"clr":{clr}' if clr else "")
    body = ",".join(entry(i, t, c) for i, (t, c) in sorted(marks.items()))
    out = '{"bookmarks":[\n' + body + ']'
    if forced:
        out += ',"forced":[\n' + ",".join(json.dumps(f, separators=(",", ":")) for f in forced) + ']'
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(out + '}\n')
    return path, len(notes)


def build_notes(gaps, silent):
    """{0-based line index: bookmark text} for all findings; a missing-line note always comes first."""
    parts = {}
    for g in gaps:
        for c, t in cues_to_fix(g):
            parts.setdefault(c.idx - 1, []).append((g["kind"] != "MISSING", t))
    for sl in silent:
        parts.setdefault(sl["cue"].idx - 1, []).append(
            (True, f"{BM_PREFIX} OVER SILENCE: only {sl['ratio'] * 100:.0f}% speech in this cue - probably shifted."))
    return {i: " | ".join(t for _, t in sorted(v, key=lambda x: x[0])) for i, v in parts.items()}


MISSING_MARK = "!! MISSING LINE !!"


def bookmark_color(text):
    """Subtitle Edit bookmark colour (0 = Bookmark color, 1 = color 2, 2 = color 3; newer SE versions):
    missing lines -> colour 3, other gap notes -> colour 2, your own bookmarks keep colour 1."""
    return 2 if MISSING_MARK in text else 1


def merge_bookmark(old, new):
    """Keep the user's own bookmark text, drop old [GAP] notes, add the new note. None = no bookmark."""
    parts = [x for x in (old or "").split(" | ") if x and not x.startswith(BM_PREFIX)]
    user_had = old is not None and (old == "" or bool(parts))
    text = " | ".join(parts + ([new] if new else []))
    if text:
        return text
    return "" if user_had else None


def advice(g):
    p = g["prev"].idx if g["prev"] else "?"
    n = g["next"].idx if g["next"] else "?"
    title, tip = TYPE_INFO[g["kind"]]
    if g["kind"] == "MISSING" and not (g["prev"] and g["next"]):
        tip = "Probably a missing line (or the neighbouring cue is far off its audio)."
    return title, tip.format(p=p, n=n, end=fmt_time(g["end"]), start=fmt_time(g["start"]))


# --------------------------------------------------------------------------- report
def svg_snippet(an, cues, t0, t1, hl=None, width=1000, height=150, lang=""):
    t0, t1 = max(0.0, t0), min(an.duration, t1)
    if t1 <= t0:
        t1 = t0 + 1
    X = lambda t: (t - t0) / (t1 - t0) * width
    top, bottom = 22, height - 20
    mid, half = (top + bottom) / 2, (bottom - top) / 2
    out = [f'<svg viewBox="0 0 {width} {height}" class="wf" preserveAspectRatio="none">',
           f'<rect width="{width}" height="{height}" fill="#0b0b0b"/>']
    for c in cues:
        if c.end < t0 or c.start > t1:
            continue
        x0, x1 = max(X(c.start), 0), min(X(c.end), width)
        out.append(f'<rect x="{x0:.1f}" y="0" width="{max(x1 - x0, 1):.1f}" height="{bottom}" fill="#3d6fd6" fill-opacity="0.13"/>')
        if c.start >= t0:
            out.append(f'<line x1="{x0:.1f}" x2="{x0:.1f}" y1="0" y2="{bottom}" stroke="#3ccf5a" stroke-width="1.5"/>')
        if c.end <= t1:
            out.append(f'<line x1="{x1:.1f}" x2="{x1:.1f}" y1="0" y2="{bottom}" stroke="#e0463c" stroke-width="1.5"/>')
        units = (x1 - x0 - 6) / 6.3
        if units >= 3:
            # the text in its own direction (Hebrew right to left), the cue number outside it
            label = f"#{c.idx} \u2068" + fit_text(c.plain, units - len(str(c.idx)) - 2) + "\u2069"
            la = f' lang="{lang}"' if lang else ""
            out.append(f'<text x="{x0 + 4:.1f}" y="14" class="cl"{la}>{html.escape(label)}</text>')
    if hl:
        hx0, hx1 = X(hl[0]), X(hl[1])
        out.append(f'<rect x="{hx0:.1f}" y="0" width="{max(hx1 - hx0, 2):.1f}" height="{bottom}" fill="#ff2a2a" fill-opacity="0.30" stroke="#ff4d4d" stroke-width="1.5"/>')
    f0, f1 = an.frames(t0, t1)
    if f1 > f0:
        amp = np.clip(10 ** ((an.db[f0:f1] - an.peak) / 20), 0, 1) ** 0.8   # linear, like SE
        xs = [X(t) for t in an.centers[f0:f1]]
        pts = [f"{x:.1f},{mid - a * half:.1f}" for x, a in zip(xs, amp)]
        pts += [f"{x:.1f},{mid + a * half:.1f}" for x, a in zip(reversed(xs), amp[::-1])]
        out.append(f'<polygon points="{" ".join(pts)}" fill="#cfcf1e"/>')
        thr = min(10 ** ((an.hi - an.peak) / 20), 1) ** 0.8 * half
        for s, e in runs(an.speech[f0:f1]):
            xa, xb = xs[s], xs[e - 1] + width * 0.01 / (t1 - t0)
            out.append(f'<rect x="{xa:.1f}" y="{bottom - 3}" width="{max(xb - xa, 1):.1f}" height="3" fill="#2ad4c8"/>')
        out.append(f'<line x1="0" x2="{width}" y1="{mid - thr:.1f}" y2="{mid - thr:.1f}" stroke="#888" stroke-dasharray="3 4" stroke-width="0.7"/>')
    step = 0.5 if t1 - t0 <= 12 else 1.0
    t = np.ceil(t0 / step) * step
    while t <= t1:
        x = X(t)
        major = abs(t - round(t)) < 1e-6
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{bottom}" y2="{bottom + (6 if major else 3)}" stroke="#777"/>')
        if major:
            out.append(f'<text x="{x:.1f}" y="{height - 3}" class="tk">{fmt_short(t)[:5]}</text>')
        t += step
    out.append("</svg>")
    return "".join(out)


def overview_svg(an, cues, gaps, silent, width=1000, height=34, breaths=()):
    D = max(an.duration, max((c.end for c in cues), default=1))
    X = lambda t: t / D * width
    o = [f'<svg viewBox="0 0 {width} {height}" class="ov" preserveAspectRatio="none">',
         f'<rect width="{width}" height="{height}" fill="#151515"/>']
    for c in cues:
        o.append(f'<rect x="{X(c.start):.2f}" y="10" width="{max(X(c.end) - X(c.start), 0.5):.2f}" height="14" fill="#3d6fd6" fill-opacity="0.55"/>')
    for k, s in enumerate(silent, 1):
        c = s["cue"]
        o.append(f'<a href="#silent-{k}" data-f="SILENT"><rect x="{X(c.start):.2f}" y="2" width="{max(X(c.end) - X(c.start), 2):.2f}" height="6" fill="{TYPE_STYLE["SILENT"][1]}"/></a>')
    for k, g in enumerate(breaths, 1):
        o.append(f'<a href="#breath-{k}" data-f="BREATH"><rect x="{X(g["start"]) - 1:.2f}" y="{height - 8}" width="{max(X(g["end"]) - X(g["start"]), 3):.2f}" height="8" fill="{TYPE_STYLE["BREATH"][1]}"><title>breath? {fmt_time(g["start"])}</title></rect></a>')
    for k, g in sorted(enumerate(gaps, 1), key=lambda kg: kg[1]["kind"] == "MISSING"):   # missing drawn on top
        o.append(f'<a href="#gap-{k}" data-f="{g["kind"]}"><rect x="{X(g["start"]) - 1:.2f}" y="0" width="{max(X(g["end"]) - X(g["start"]), 3):.2f}" height="{height}" fill="{TYPE_STYLE[g["kind"]][1]}"><title>{k}: {TYPE_STYLE[g["kind"]][0]} {fmt_time(g["start"])} {g["dur"]:.2f}s</title></rect></a>')
    o.append("</svg>")
    return "".join(o)


TYPE_CSS = "".join(
    f".tag.{k}{{background:{c};color:{t}}}.gl.{k}{{color:{c}}}.gc.{k} a{{color:{c};border-color:{c}55;background:{c}1a}}"
    f".gc.{k} a:hover{{background:{c};color:{t}}}" for k, (_, c, t) in TYPE_STYLE.items())
CSS = """
body{background:#121212;color:#ddd;font:14px/1.45 'Segoe UI','Noto Sans',Roboto,Arial,'Yu Gothic UI',Meiryo,'Microsoft YaHei UI','Microsoft JhengHei UI','Malgun Gothic','Noto Sans CJK JP','Noto Sans CJK SC','Noto Sans CJK KR','Noto Sans Hebrew',sans-serif;margin:24px auto;max-width:1060px;padding:0 16px}
.foot{margin:36px 0 8px;padding-top:10px;border-top:1px solid #2a2a2a;color:#777;font-size:12px;text-align:center}
h1{font-size:20px;margin:0 0 4px} h2{font-size:16px;margin:28px 0 8px;color:#fff}
.meta{color:#999;font-size:12.5px} .meta b{color:#ccc}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}
.stat{background:#1d1d1d;border:1px solid #2c2c2c;border-radius:8px;padding:8px 14px}
.stat b{display:block;font-size:20px;color:#fff}
.card{background:#1a1a1a;border:1px solid #2a2a2a;border-radius:10px;padding:12px 14px;margin:12px 0}
.card h3{font-size:14.5px;margin:0 0 4px;color:#fff;font-weight:600}
.cue{display:inline-block;background:#ffd700;color:#111;font-weight:800;padding:1px 9px;border-radius:6px;margin-right:8px;cursor:pointer;font-size:14px}
.cue:hover{background:#fff176}
.cue.near{background:#3a3a3a;color:#ddd;font-weight:600}.cue.near:hover{background:#555}
.tocheck{margin:12px 0 0;font-size:13px;color:#bbb;line-height:1.9}.tocheck a{display:inline-block;background:#2a2610;color:#ffd700;text-decoration:none;border:1px solid #5c4f10;border-radius:5px;padding:0 6px;margin:0 2px;font-weight:600}
.tocheck a:hover{background:#ffd700;color:#111}
.tag{display:inline-block;font-size:11px;font-weight:700;padding:1px 7px;border-radius:9px;margin-right:6px;vertical-align:1px}
.stat.miss{border-color:#ff2d2d;background:#3a1010}.stat.miss b{color:#ff6b6b}
.card.MISSING{border:2px solid #ff2d2d;background:#241414}
.fs{cursor:pointer;user-select:none}.stat.fs:hover{border-color:#666}.stat.on{outline:2px solid #fff}
.dim{opacity:.35}.gl.on{text-decoration:underline;text-underline-offset:3px}
#fbar{display:none;margin:8px 0 4px;padding:6px 10px;background:#1d1d1d;border:1px solid #333;border-radius:8px;font-size:13px}
#fbar a{color:#8ab4ff}
.groups{margin:14px 0 0;display:grid;grid-template-columns:150px 1fr;gap:6px 12px;align-items:start;font-size:13px}
.groups .gl{font-weight:700;padding-top:2px;white-space:nowrap}.groups .gl small{font-weight:400;color:#999}
.groups .gc a{display:inline-block;text-decoration:none;border-radius:5px;padding:0 6px;margin:1px 2px;font-weight:600;border:1px solid}
.groups .row-MISSING{background:#3a1010;border:1px solid #ff2d2d;border-radius:8px;padding:4px 8px}
""" + TYPE_CSS + """
.strong{color:#ff6b6b}.medium{color:#ffb35c}.weak{color:#999}
.tip{color:#bbb;margin:2px 0 8px}.note{color:#999;font-size:13px;font-weight:400} .tc{font-family:Consolas,monospace;color:#9fd2ff}
.wf{width:100%;height:150px;display:block;border-radius:6px}
.ov{width:100%;height:34px;display:block;border-radius:6px}
.cl{fill:#e8e8e8;font:11px 'Segoe UI','Noto Sans',Roboto,Arial,'Yu Gothic UI',Meiryo,'Microsoft YaHei UI','Microsoft JhengHei UI','Malgun Gothic','Noto Sans CJK JP','Noto Sans CJK SC','Noto Sans CJK KR','Noto Sans Hebrew',sans-serif}.tk{fill:#999;font:10px Consolas,monospace;text-anchor:middle}
.ctx{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:8px;font-size:12.5px;color:#aaa}
.ctx>div{background:#141414;border-radius:6px;padding:6px 8px}
.st{color:#ccc}.ctx .st{margin-top:2px;unicode-bidi:plaintext}
.legend{font-size:12px;color:#999;margin-top:6px}.legend i{display:inline-block;width:10px;height:10px;margin:0 4px 0 12px;vertical-align:-1px}
"""


def write_html(path, sub_path, media_path, an, cues, gaps, silent, args, breaths=()):
    lang = script_lang([c.plain for c in cues])
    h = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",
         f"<title>Gaps – {html.escape(os.path.basename(sub_path))}</title><style>{CSS}</style></head><body>",
         f"<h1>Uncovered speech – {html.escape(os.path.basename(sub_path))}</h1>",
         f"<div class='meta'>Media: <b>{html.escape(os.path.basename(media_path))}</b> · "
         f"duration {fmt_time(an.duration)} · {len(cues)} cues · settings: min gap {args.min_gap:.2f}s, "
         f"threshold {args.threshold:.2f}, detector <b>{an.mode}</b>, noise floor {an.floor:.1f} dB, speech threshold {an.hi:.1f} dB</div>"]
    total = sum(g["dur"] for g in gaps)
    counts = {k: sum(1 for g in gaps if g["kind"] == k) for k in TYPE_INFO}
    h.append("<div class='stats'>")
    h.append(f"<div class='stat fs' data-fs='ALL' title='Show everything'><b>{len(gaps)}</b>uncovered speech</div>")
    h.append(f"<div class='stat fs' data-fs='ALL' title='Show everything'><b>{total:.2f}s</b>total uncovered</div>")
    for k, lab in (("MISSING", "missing lines?"), ("BETWEEN", "between cues"), ("AFTER", "end too early"),
                   ("BEFORE", "start too late"), ("ORPHAN", "no cue nearby")):
        h.append(f"<div class='stat fs{' miss' if k == 'MISSING' and counts[k] else ''}' data-fs='{k}' title='Show only this type'><b>{counts[k]}</b>{lab}</div>")
    h.append(f"<div class='stat fs' data-fs='SILENT' title='Show only this type'><b>{len(silent)}</b>cues over silence</div>")
    h.append(f"<div class='stat fs' data-fs='BREATH' title='Show only this type'><b>{len(breaths)}</b>probably breaths</div></div>")
    h.append("<div id='fbar'></div>")
    h.append(overview_svg(an, cues, gaps, silent, breaths=breaths))
    groups = {k: {} for k in ("MISSING", "AFTER", "BEFORE", "BETWEEN", "ORPHAN", "SILENT")}
    for k, g in enumerate(gaps, 1):
        for c, _ in cues_to_fix(g):
            groups[g["kind"]].setdefault(c.idx, f"gap-{k}")
    for k, sl in enumerate(silent, 1):
        groups["SILENT"].setdefault(sl["cue"].idx, f"silent-{k}")
    if any(groups.values()) or breaths:
        h.append("<h2>Cues to check <span class='note'>(bookmarked in Subtitle Edit · click a type to show only that type, "
                 "click it again to show all · click a number to jump)</span></h2><div class='groups'>")
        for kind, links in groups.items():
            if not links:
                continue
            label = TYPE_STYLE[kind][0]
            n_find = sum(1 for g in gaps if g["kind"] == kind) if kind != "SILENT" else len(silent)
            row = ' row-' + kind if kind == 'MISSING' else ''
            h.append(f"<div class='gl fs {kind}{row}' data-fs='{kind}' title='Show only this type'>{label} <small>({n_find})</small></div>"
                     f"<div class='gc {kind}{row}' data-g='{kind}'>"
                     + "".join(f"<a href='#{a}'>#{i}</a>" for i, a in sorted(links.items())) + "</div>")
        if breaths:
            chips = []
            for k, g in enumerate(breaths, 1):
                lab = cue_label(cues_to_fix(g)).replace("Cues ", "").replace("Cue ", "") or "?"
                chips.append(f"<a href='#breath-{k}' title='{fmt_time(g['start'])}'>near {lab}</a>")
            h.append(f"<div class='gl fs BREATH' data-fs='BREATH' title='Show only this type'>{TYPE_STYLE['BREATH'][0]} "
                     f"<small>({len(breaths)})</small><br><small>not bookmarked</small></div>"
                     f"<div class='gc BREATH' data-g='BREATH'>" + "".join(chips) + "</div>")
        h.append("</div>")
    h.append("<div class='legend'>Whole file:<i style='background:#3d6fd6'></i>cues"
             + "".join(f"<i style='background:{c}'></i>{lab.lower()}" for k, (lab, c, _) in TYPE_STYLE.items())
             + " (click a mark to jump) · Snippets: green line = cue start, red line = cue end, "
             "dashed line = speech threshold, cyan strip = detected speech</div>")
    def card(g, anchor, k):
        title, tip = advice(g)
        fix = cues_to_fix(g)
        lab = cue_label(fix)
        tag = "BREATH?" if g["kind"] == "BREATH" else g["kind"]
        extra = (f" · {g['speech']:.1f}s of speech in {g['parts']} part(s)" if g["kind"] == "MISSING" else "")
        near = g["kind"] == "BREATH"                     # not bookmarked: grey, "near #3-4"
        if near and lab:
            lab = "near " + lab.replace("Cues ", "").replace("Cue ", "")
        h.append(f"<div class='card{' MISSING' if g['kind'] == 'MISSING' else ''}' id='{anchor}-{k}' data-f='{g['kind']}'><h3><span class='tag {g['kind']}'>{tag}</span>"
                 f"<span class='cue{' near' if near else ''}' title='Click to copy the number (Ctrl+G in Subtitle Edit = go to line)' "
                 f"data-n='{min(c.idx for c, _ in fix) if fix else ''}'>{lab}</span>{k}. "
                 f"<span class='tc'>{fmt_time(g['start'])} → {fmt_time(g['end'])}</span> · {g['dur']:.2f}s{extra} · "
                 f"<span class='{g['strength']}'>{g['strength']}</span> ({max(g['below_peak'], 0):.0f} dB under loudest speech)</h3>"
                 f"<div class='tip'>{html.escape(title)}. {html.escape(tip)}</div>")
        pad = max(2.5, g["dur"] * 0.6)
        h.append(svg_snippet(an, cues, g["start"] - pad, g["end"] + pad, (g["start"], g["end"]), lang=lang))
        p, n = g["prev"], g["next"]
        h.append("<div class='ctx'>")
        h.append(f"<div>◀ #{p.idx} <span class='tc'>{fmt_time(p.start)} → {fmt_time(p.end)}</span>{subtext(p.plain, lang, True)}</div>" if p else "<div>◀ (start of file)</div>")
        h.append(f"<div>#{n.idx} <span class='tc'>{fmt_time(n.start)} → {fmt_time(n.end)}</span> ▶{subtext(n.plain, lang, True)}</div>" if n else "<div>(end of file) ▶</div>")
        h.append("</div></div>")

    if gaps:
        h.append("<div class='sec'><h2>Speech not covered by any cue</h2>")
    for k, g in enumerate(gaps, 1):
        card(g, "gap", k)
    if gaps:
        h.append("</div>")
    if silent:
        h.append("<div class='sec'><h2>Cues placed over (almost) silence</h2>")
    for k, s in enumerate(silent, 1):
        c = s["cue"]
        h.append(f"<div class='card' id='silent-{k}' data-f='SILENT'><h3><span class='tag SILENT'>SILENT</span>"
                 f"<span class='cue' title='Click to copy the number' data-n='{c.idx}'>Cue #{c.idx}</span>"
                 f"<span class='tc'>{fmt_time(c.start)} → {fmt_time(c.end)}</span> · only {s['ratio'] * 100:.0f}% speech</h3>"
                 f"<div class='tip'>{subtext(c.plain, lang)} — the cue is probably shifted away from its audio.</div>")
        h.append(svg_snippet(an, cues, c.start - 2.5, c.end + 2.5, None, lang=lang))
        h.append("</div>")
    if silent:
        h.append("</div>")
    if breaths:
        h.append("<div class='sec'><h2>Probably a breath <span class='note'>(no voiced sound: not bookmarked, usually nothing to fix)</span></h2>")
    for k, g in enumerate(breaths, 1):
        card(g, "breath", k)
    if breaths:
        h.append("</div>")
    if not gaps and not silent:
        h.append("<h2>✔ No problems found with these settings.</h2>")
    h.append(f"<div class='foot'>SE Gap Finder {VERSION} · {COPYRIGHT} · MIT License</div>")
    h.append("""<script>
document.querySelectorAll('.cue').forEach(function(el){el.addEventListener('click',function(){
 var n=el.getAttribute('data-n'); if(!n)return;
 var done=function(){var o=el.textContent;el.textContent='copied '+n+' ✓';setTimeout(function(){el.textContent=o},900)};
 if(navigator.clipboard){navigator.clipboard.writeText(n).then(done,function(){})}
 else{var t=document.createElement('textarea');t.value=n;document.body.appendChild(t);t.select();document.execCommand('copy');t.remove();done()}
})});
(function(){
 var NAMES=%s, cur=null, bar=document.getElementById('fbar');
 function apply(k){
  cur=(k&&k!=='ALL'&&k!==cur)?k:null;
  document.querySelectorAll('[data-f]').forEach(function(e){e.style.display=(!cur||e.getAttribute('data-f')===cur)?'':'none'});
  document.querySelectorAll('.sec').forEach(function(s){
   var any=false; s.querySelectorAll('.card').forEach(function(c){if(c.style.display!=='none')any=true});
   s.style.display=any?'':'none'});
  document.querySelectorAll('.fs').forEach(function(e){var f=e.getAttribute('data-fs');
   e.classList.toggle('on',!!cur&&f===cur); e.classList.toggle('dim',!!cur&&f!==cur&&f!=='ALL')});
  document.querySelectorAll('[data-g]').forEach(function(e){e.classList.toggle('dim',!!cur&&e.getAttribute('data-g')!==cur)});
  if(cur){var n=document.querySelectorAll('.card[data-f="'+cur+'"]').length;
   bar.innerHTML='Showing only <b class="gl '+cur+'">'+NAMES[cur]+'</b> ('+n+') · <a href="#" id="fall">show all</a>';
   bar.style.display='block'; document.getElementById('fall').onclick=function(ev){ev.preventDefault();apply(null)};}
  else{bar.style.display='none'}
 }
 document.querySelectorAll('.fs').forEach(function(e){e.addEventListener('click',function(){apply(e.getAttribute('data-fs'))})});
 document.querySelectorAll('[data-g] a').forEach(function(a){a.addEventListener('click',function(){
  var g=a.parentNode.getAttribute('data-g'); if(cur&&cur!==g)apply(null)})});
})();
</script></body></html>""" % json.dumps({k: v[0] for k, v in TYPE_STYLE.items()}))
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(h))


def write_csv(path, gaps, silent, breaths=()):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["n", "type", "cues_to_fix", "start", "end", "duration_s", "strength", "prev_cue", "prev_end",
                    "next_cue", "next_start", "advice", "prev_text", "next_text"])
        for k, g in enumerate(gaps, 1):
            p, n = g["prev"], g["next"]
            w.writerow([k, g["kind"], " ".join(f"#{c.idx}" for c, _ in cues_to_fix(g)), fmt_time(g["start"]), fmt_time(g["end"]), f"{g['dur']:.3f}",
                        g["strength"], p.idx if p else "", fmt_time(p.end) if p else "",
                        n.idx if n else "", fmt_time(n.start) if n else "", advice(g)[1],
                        p.plain if p else "", n.plain if n else ""])
        for g in breaths:
            p, n = g["prev"], g["next"]
            w.writerow(["", "PROBABLY_BREATH", "", fmt_time(g["start"]), fmt_time(g["end"]), f"{g['dur']:.3f}",
                        g["strength"], p.idx if p else "", fmt_time(p.end) if p else "",
                        n.idx if n else "", fmt_time(n.start) if n else "", "No voiced sound: probably a breath (not bookmarked)",
                        p.plain if p else "", n.plain if n else ""])
        for s in silent:
            c = s["cue"]
            w.writerow(["", "SILENT_CUE", f"#{c.idx}", fmt_time(c.start), fmt_time(c.end), f"{c.end - c.start:.3f}",
                        f"{s['ratio'] * 100:.0f}% speech", c.idx, "", "", "", "Cue over silence – probably shifted", c.plain, ""])


# ----------------------------------------------------------------------------- jobs
def base_of(sub_path):
    root, _ = os.path.splitext(sub_path)
    if root.lower().endswith(GENERATED):
        root = root[: -len(GENERATED)]
    return root


def collect_jobs(inputs):
    subs, media, explicit_media = [], [], False
    for p in inputs:
        if os.path.isdir(p):
            for f in sorted(os.listdir(p)):
                full = os.path.join(p, f)
                low = f.lower()
                if low.endswith(SUB_EXT) and GENERATED not in low:
                    subs.append(full)
                elif low.endswith(MEDIA_EXT):
                    media.append(full)
        elif os.path.isfile(p):
            low = p.lower()
            if low.endswith(SUB_EXT):
                subs.append(p)
            elif low.endswith(MEDIA_EXT):
                media.append(p)
                explicit_media = True
            else:
                print(f"! Ignored (unknown type): {p}")
        else:
            print(f"! Not found: {p}")
    jobs = []
    for s in subs:
        folder = os.path.dirname(os.path.abspath(s))
        cands = [m for m in media if os.path.dirname(os.path.abspath(m)) == folder] or media
        if not cands and not explicit_media:
            cands = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.lower().endswith(MEDIA_EXT)]
        if not cands:
            print(f"! No video/audio found for {os.path.basename(s)}")
            continue
        stem = os.path.basename(base_of(s)).lower()
        scored = sorted(((len(os.path.commonprefix([stem, os.path.splitext(os.path.basename(m))[0].lower()])), m)
                         for m in cands), reverse=True)
        if len(cands) == 1 or scored[0][0] >= 3 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            jobs.append((s, scored[0][1]))
        else:
            print(f"! Can't tell which video belongs to {os.path.basename(s)} – give both files explicitly.")
    return jobs


def process(sub_path, media_path, args, ffmpeg):
    print(f"\n=== {os.path.basename(sub_path)}  +  {os.path.basename(media_path)}")
    doc = SubDoc(sub_path)
    if not doc.cues:
        print("! No cues found.")
        return None
    x = load_audio(media_path, ffmpeg)
    vad = None
    if args.vad != "energy" and args.model:
        print("  detecting voice (Silero VAD)…")
        vad = silero_probs(x, args.model)
    an = Analysis(x, args.threshold, args.min_pause, args.min_speech, vad, args.vad_threshold)
    gaps, silent, breaths = find_gaps(an, doc.cues, args.min_gap, args.silent_ratio, args.missing_min,
                                      not args.no_breath_check)
    base = base_of(sub_path)
    if not args.no_bookmarks:
        bpath, nb = write_bookmarks(sub_path, build_notes(gaps, silent),
                                    {c.idx - 1: c.start * 1000 for c in doc.all_cues})
        print(f"  bookmarks       : {nb} cue(s) -> {bpath}")
    html_path = base + ".gaps.html"
    write_html(html_path, sub_path, media_path, an, doc.cues, gaps, silent, args, breaths)
    write_csv(base + ".gaps.csv", gaps, silent, breaths)
    print(f"  report          : {html_path}")
    print(f"  detector        : {an.mode}")
    print(f"  {len(gaps)} uncovered speech segment(s), {sum(g['dur'] for g in gaps):.2f}s in total; "
          f"{len(silent)} cue(s) over silence; {len(breaths)} probably breath(s), not bookmarked")
    for k, g in enumerate(gaps, 1):
        print(f"   {k:3d}. {cue_label(cues_to_fix(g)):<14} {fmt_time(g['start'])} -> {fmt_time(g['end'])}  "
              f"{g['dur']:5.2f}s  {g['kind']:<7} {g['strength']}")
    for s in silent:
        c = s["cue"]
        print(f"   silent cue #{c.idx} {fmt_time(c.start)} ({s['ratio'] * 100:.0f}% speech): {c.plain[:50]}")
    return html_path


def clear(paths):
    """Remove the [GAP] bookmarks (your own bookmarks are kept) and any old '⚠ GAP' marker cues."""
    for p in paths:
        if not p.lower().endswith(SUB_EXT) or not os.path.isfile(p):
            print(f"! Skipped: {p}")
            continue
        before = sum(t["txt"].count(BM_PREFIX) for t in read_bookmarks(bookmarks_path(p))[0].values())
        write_bookmarks(p, {})
        doc = SubDoc(p)
        if doc.marker_count:
            doc.write(p)
        print(f"{os.path.basename(p)}: removed {before} gap bookmark(s)"
              + (f" and {doc.marker_count} old marker cue(s)" if doc.marker_count else ""))


# ------------------------------------------------------------- Subtitle Edit 5 plugin
def with_progress(title, text, work):
    """Run work() in a thread while a small 'working...' window is shown (if tkinter is available)."""
    import threading
    result = {}

    def target():
        try:
            result["v"] = work()
        except BaseException as e:      # re-raised below
            result["e"] = e
    th = threading.Thread(target=target, daemon=True)
    th.start()
    try:
        import tkinter as tk
        from tkinter import ttk
        root = tk.Tk()
        root.title(title)
        root.resizable(False, False)
        root.attributes("-topmost", True)
        tk.Label(root, text=text, padx=20, pady=12).pack()
        bar = ttk.Progressbar(root, mode="indeterminate", length=340)
        bar.pack(padx=20, pady=(0, 16))
        bar.start(12)
        root.update_idletasks()
        root.geometry(f"+{(root.winfo_screenwidth() - root.winfo_width()) // 2}"
                      f"+{(root.winfo_screenheight() - root.winfo_height()) // 3}")
        root.protocol("WM_DELETE_WINDOW", lambda: None)
        root.lift()                              # Mac: a window from a helper process opens behind the app
        try:
            root.focus_force()
        except Exception:
            pass

        def poll():
            if th.is_alive():
                root.after(100, poll)
            else:
                root.destroy()
        poll()
        root.mainloop()
    except Exception as e:              # no display / no tkinter: just wait
        print("no progress window:", e)
    th.join()
    if "e" in result:
        raise result["e"]
    return result.get("v")


PLUGIN_DEFAULTS = {"min_gap": 0.10, "threshold": 0.30, "vad": "auto", "open_report": True, "write_csv": False,
                   "missing_min": 1.0, "breath_check": True}


def plugin_main(req_path, clear_only=False):
    """Subtitle Edit 5.4+ plugin entry (see SE docs/plugin.md): read request.json, write response.json."""
    import json
    import traceback
    import types
    with open(req_path, encoding="utf-8-sig") as f:
        req = json.load(f)
    resp_path = req.get("responseFilePath") or os.path.join(os.path.dirname(req_path), "response.json")
    here = os.path.dirname(os.path.abspath(__file__))
    data_dir = req.get("pluginDataDirectory") or os.path.join(here, "data")
    os.makedirs(data_dir, exist_ok=True)
    log_path = os.path.join(data_dir, "last_run.log")
    sys.stdout = sys.stderr = open(log_path, "w", encoding="utf-8", errors="replace")

    def respond(status, message="", paragraphs=None):
        out = {"apiVersion": 1, "status": status, "message": message}
        if paragraphs is not None:
            out["subtitle"] = {"paragraphs": paragraphs}
            out["undoDescription"] = "SE Gap Finder"
        with open(resp_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        print("response:", status, message)

    try:
        if req.get("requestType", "run") != "run":
            return respond("cancelled")
        paragraphs = (req.get("subtitle") or {}).get("paragraphs") or []
        if not paragraphs:
            return respond("error", "SE Gap Finder: the subtitle has no lines.")

        if clear_only:
            n = 0
            for p in paragraphs:
                old = p.get("bookmark")
                new = merge_bookmark(old, None)
                if new != old:
                    n += 1
                    p.pop("bookmarkColor", None)
                    if new is None:
                        p.pop("bookmark", None)
                    else:
                        p["bookmark"] = new
            return respond("ok", f"SE Gap Finder: removed {n} gap bookmark(s).", paragraphs)

        if np is None:
            return respond("error", "SE Gap Finder needs the Python package 'numpy'. Run INSTALL.bat from the plugin folder.")
        opts = dict(PLUGIN_DEFAULTS)
        opt_file = os.path.join(data_dir, "options.json")
        try:
            with open(opt_file, encoding="utf-8-sig") as f:
                saved = json.load(f)
            opts.update(saved)
            if set(PLUGIN_DEFAULTS) - set(saved):         # settings added by a newer version: show them
                with open(opt_file, "w", encoding="utf-8") as f:
                    json.dump(dict(PLUGIN_DEFAULTS, **saved), f, indent=2)
        except FileNotFoundError:
            with open(opt_file, "w", encoding="utf-8") as f:
                json.dump(PLUGIN_DEFAULTS, f, indent=2)
        except Exception as e:
            print("options.json ignored:", e)

        video = req.get("videoFileName") or ""
        if not video or not os.path.isfile(video):
            return respond("error", "SE Gap Finder needs the video: open it first (Video › Open video file...), "
                                    "then run the plugin again.")

        # ffmpeg: Subtitle Edit's own copy (<data folder>/ffmpeg/ffmpeg.exe), then PATH etc.
        se_data = os.path.abspath(os.path.join(data_dir, os.pardir, os.pardir, os.pardir))
        ffmpeg = None
        for c in (os.path.join(se_data, "ffmpeg", "ffmpeg.exe"), os.path.join(se_data, "ffmpeg", "ffmpeg")):
            if os.path.isfile(c):
                ffmpeg = c
                break
        if ffmpeg is None:
            try:
                ffmpeg = find_ffmpeg()
            except RuntimeError:
                return respond("error", "SE Gap Finder could not find ffmpeg. In Subtitle Edit, open the video and "
                                        "let it download ffmpeg for the waveform, or put ffmpeg.exe in the plugin folder.")

        cues = []
        for i, p in enumerate(paragraphs):
            c = Cue(i + 1, float(p.get("startMs", 0)) / 1000.0, float(p.get("endMs", 0)) / 1000.0,
                    p.get("text") or "", i)
            if not p.get("isComment"):
                cues.append(c)

        model = None
        if opts.get("vad") != "energy":
            try:
                import onnxruntime  # noqa: F401
                model = find_silero_model()
            except ImportError:
                model = None
        print('ffmpeg:', ffmpeg, '| voice model:', model)
        def work():
            x = load_audio(video, ffmpeg)
            vad = silero_probs(x, model) if model else None
            a = Analysis(x, float(opts["threshold"]), 0.15, 0.06, vad, 0.5)
            return (a,) + find_gaps(a, cues, float(opts["min_gap"]), 0.10, float(opts["missing_min"]),
                                    bool(opts["breath_check"]))
        an, gaps, silent, breaths = with_progress("SE Gap Finder", f"Checking {os.path.basename(video)} for speech "
                                         "not covered by any cue…", work)

        sel = set(req.get("selectedIndices") or [])
        if len(sel) > 1:     # several lines selected -> only report problems touching them
            gaps = [g for g in gaps if any(c.idx - 1 in sel for c, _ in cues_to_fix(g))]
            silent = [s_ for s_ in silent if s_["cue"].idx - 1 in sel]
            breaths = [g for g in breaths if any(c.idx - 1 in sel for c, _ in cues_to_fix(g))]

        notes = build_notes(gaps, silent)
        for i, p in enumerate(paragraphs):
            new = merge_bookmark(p.get("bookmark"), notes.get(i))
            if new is None:
                p.pop("bookmark", None)
                p.pop("bookmarkColor", None)
            else:
                p["bookmark"] = new
                if i in notes:           # read by Subtitle Edit versions that support bookmark colours
                    p["bookmarkColor"] = bookmark_color(notes[i])

        sub_file = (req.get("subtitle") or {}).get("fileName") or ""
        if sub_file and os.path.isdir(os.path.dirname(sub_file)):
            base = base_of(sub_file)
        else:
            base = os.path.join(data_dir, "report")
            sub_file = base + ".srt"
        html_path = base + ".gaps.html"
        ns = types.SimpleNamespace(min_gap=float(opts["min_gap"]), threshold=float(opts["threshold"]))
        write_html(html_path, sub_file, video, an, cues, gaps, silent, ns, breaths)
        if opts.get("write_csv"):
            write_csv(base + ".gaps.csv", gaps, silent, breaths)
        if opts.get("open_report") and (gaps or silent or breaths):
            try:
                os.startfile(html_path)          # Windows
            except AttributeError:
                webbrowser.open("file://" + os.path.abspath(html_path))
            except Exception as e:
                print("could not open report:", e)

        total = sum(g["dur"] for g in gaps)
        n_missing = sum(1 for g in gaps if g["kind"] == "MISSING")
        br = f"; {len(breaths)} probable breath(s) listed in the report, not bookmarked" if breaths else ""
        if gaps or silent:
            msg = (f"SE Gap Finder: {len(gaps)} problem(s) with uncovered speech, {total:.1f}s"
                   + (f" ({n_missing} probably missing line(s))" if n_missing else "")
                   + f" - {len(notes)} cue(s) bookmarked{br}. Report: {html_path}")
        else:
            msg = "SE Gap Finder: no uncovered speech found" + (br.replace(";", ".", 1) if br else ".")
        return respond("ok", msg, paragraphs)
    except Exception as e:
        traceback.print_exc()
        respond("error", f"SE Gap Finder failed: {e}\nDetails: {log_path}")


def main():
    ap = argparse.ArgumentParser(description="Find speech not covered by subtitle cues (for Subtitle Edit).",
                                 epilog=f"SE Gap Finder {VERSION} - {COPYRIGHT} - MIT License")
    ap.add_argument("--version", action="version", version=f"SE Gap Finder {VERSION} - {COPYRIGHT} - MIT License")
    ap.add_argument("inputs", nargs="+", help="subtitle (.vtt/.srt) + video/audio files, or folders")
    ap.add_argument("--min-gap", type=float, default=0.10, help="smallest uncovered speech to report, s (default 0.10)")
    ap.add_argument("--threshold", type=float, default=0.30,
                    help="speech threshold as a fraction of the dynamic range; lower = more sensitive (default 0.30)")
    ap.add_argument("--min-pause", type=float, default=0.15, help="pauses shorter than this inside speech are bridged (s)")
    ap.add_argument("--min-speech", type=float, default=0.06, help="ignore sounds shorter than this, e.g. clicks (s)")
    ap.add_argument("--silent-ratio", type=float, default=0.10, help="flag cues with less speech than this fraction")
    ap.add_argument("--missing-min", type=float, default=1.0,
                    help="this much uncovered speech in one gap = one 'missing line' finding, s (default 1.0)")
    ap.add_argument("--no-breath-check", action="store_true",
                    help="report breaths and sighs as uncovered speech too")
    ap.add_argument("--no-bookmarks", action="store_true", help="don't write Subtitle Edit bookmarks")
    ap.add_argument("--clear", "--strip", dest="clear", action="store_true",
                    help="remove the gap bookmarks (and old '⚠ GAP' marker cues) from the given subtitles and exit")
    ap.add_argument("--open", action="store_true", help="open the HTML report(s) when done")
    ap.add_argument("--vad", choices=("auto", "silero", "energy"), default="auto",
                    help="auto (default): use the Silero voice detector if onnxruntime and silero_vad.onnx are "
                         "available, else loudness only. 'energy' = loudness only.")
    ap.add_argument("--vad-threshold", type=float, default=0.5, help="Silero voice probability threshold (default 0.5)")
    ap.add_argument("--ffmpeg", help="path to ffmpeg(.exe)")
    args = ap.parse_args()
    if args.clear:
        clear(args.inputs)
        return
    if np is None:
        sys.exit("This tool needs numpy. Install it with:\n    pip install numpy")
    try:
        ffmpeg = find_ffmpeg(args.ffmpeg)
    except RuntimeError as e:
        sys.exit(str(e))
    args.model = None
    if args.vad != "energy":
        try:
            import onnxruntime  # noqa: F401
            args.model = find_silero_model()
            why = "silero_vad.onnx not found next to the script"
        except ImportError:
            why = "onnxruntime is not installed (pip install onnxruntime)"
        if not args.model:
            if args.vad == "silero":
                sys.exit("Silero VAD unavailable: " + why)
            print(f"Note: {why} -> using loudness-only detection (fine for clean voice, "
                  f"but background music may be reported as speech).")
    jobs = collect_jobs(args.inputs)
    if not jobs:
        sys.exit("Nothing to do: give a subtitle file and its video/audio (or a folder).")
    reports = []
    for s, m in jobs:
        try:
            r = process(s, m, args, ffmpeg)
            if r:
                reports.append(r)
        except Exception as e:
            print(f"! Error on {os.path.basename(s)}: {e}")
    if args.open:
        for r in reports[:5]:
            webbrowser.open("file:///" + os.path.abspath(r).replace("\\", "/"))


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] in ("--se-plugin", "--se-plugin-clear"):
        plugin_main(sys.argv[2], clear_only=sys.argv[1] == "--se-plugin-clear")
        sys.exit(0)
    main()
