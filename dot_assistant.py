#!/usr/bin/env python3
"""Cursor dot assistant for Windows.

A small blue dot follows the mouse cursor.
Press F9 and speak. The speech goes to an AI that writes an answer.
Modes:
- GROQ_API_KEY set: free cloud (Groq). Speech-to-text and answers run online.
- OPENAI_API_KEY set: paid cloud (OpenAI).
The dot turns green when the answer is ready.
Press F7 to open a panel that shows the answer as plain text.
Press F5 to read the answer aloud. Press F5 again to stop the voice.
Press F4 for a small box where you can type a question.
The app remembers the last few questions, so follow-up questions work.
"""
from __future__ import annotations

import base64
import ctypes
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from array import array
from ctypes import wintypes
from pathlib import Path

def load_env(path: Path) -> None:
    """Read KEY=VALUE lines from a .env file. Real environment variables win."""
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


APP_DIR = Path(__file__).resolve().parent
load_env(APP_DIR / ".env")  # read the saved Groq key before we read settings

import tkinter as tk
import tkinter.font as tkfont

import numpy as np
import pystray
import sounddevice as sd
from PIL import Image, ImageDraw

LOG_FILE = APP_DIR / "dot_assistant.log"

# ---- Settings (override with environment variables) ------------------------
SAMPLE_RATE = 16000
BLOCK_SAMPLES = 800            # 50 ms of audio per block
SPEECH_RMS = float(os.environ.get("DOT_SPEECH_RMS", "300"))
MIN_SPEECH_SECONDS = 0.30
END_SILENCE_SECONDS = 1.6      # stop recording after this much quiet
MAX_RECORD_SECONDS = 90.0
NO_SPEECH_SECONDS = 15.0
CALIBRATE_SECONDS = 0.30       # first moment of a recording: learn the room noise
HISTORY_TURNS = 6              # how many earlier question/answer pairs to keep
HISTORY_CHARS = 6000           # max characters of earlier talk sent to the AI
MAX_ANSWER_TOKENS = 1200       # enough room for a complete, longer answer

GROQ_BASE_URL = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_STT_MODEL = os.environ.get("GROQ_STT_MODEL", "whisper-large-v3")
GROQ_AGENT_MODEL = os.environ.get("GROQ_AGENT_MODEL", "openai/gpt-oss-20b")

# ---- Look ------------------------------------------------------------------
DOT_SIZE = 14                  # dot bead size in pixels (12 to 18 is a good range)
PANEL_ALPHA = 0.88             # panel see-through: 0.70 = more glass, 1.0 = solid
SIDEBAR_WIDTH = 380            # width of the typing box (F4) in pixels
DOT_WINDOW = DOT_SIZE * 4 + 16

BLUE = "#2F80FF"
LIGHT_BLUE = "#8AC0FF"
AMBER = "#FFA726"
GREEN = "#22C55E"
RED = "#EF4444"
TRANSPARENT_KEY = "#010203"

PANEL_BG = "#10151C"
DIVIDER = "#232F3E"
TEXT_COLOR = "#E8EEF7"
MUTED = "#8A98AA"
QUESTION_COLOR = "#B9C7D8"
STATUS_COLOR = "#FFA726"
ERROR_COLOR = "#FF7A7A"
PANEL_FACTOR = 0.58            # 0.58 x 0.58 is about one third of the screen area
PANEL_RADIUS = 18              # round corner size of the panel in pixels
PANEL_FADE_MS = 130            # short fade in / fade out time

STATUS_TEXT = {
    "idle": "Ready. Press F9 and ask your question.",
    "listening": "Listening... speak now. Pause when you are done, or press F9 to stop.",
    "thinking": "Thinking... the AI is working on your answer.",
    "ready": "Answer ready. Press F7 to read it, or press F5 to hear it. Press F9 for a new question.",
    "error": "Something went wrong. Press F9 to try again.",
}

SYSTEM_PROMPT = (
    "You are a helpful voice assistant. The user asks a question by speaking, and "
    "sometimes asks follow-up questions about the earlier conversation. "
    "Use the earlier conversation when it helps. "
    "Answer directly in plain text. Do not use Markdown, bullet symbols, tables or code fences. "
    "Write short paragraphs that are easy to read on screen and easy to hear. "
    "Give a complete answer, and say clearly when you are not sure."
)

# ---- Windows constants -----------------------------------------------------
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
VK_F4 = 0x73
VK_F5 = 0x74
VK_F7 = 0x76
VK_F9 = 0x78
HK_LISTEN = 1
HK_ANSWER = 2
HK_NARRATE = 3
HK_TYPE = 4
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
GA_ROOT = 2
SWP_FLAGS = 0x0002 | 0x0001 | 0x0004 | 0x0020 | 0x0010
CREATE_NO_WINDOW = 0x08000000


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


def log(message: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + message
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_INSTANCE_HANDLE = None


def acquire_single_instance() -> bool:
    """Return True only for the first copy of the app in this Windows session."""
    global _INSTANCE_HANDLE
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, "Local\\DotAssistant_SingleInstance_v1")
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return False
        _INSTANCE_HANDLE = handle
        return True
    except Exception:
        return True


def get_cursor_pos() -> tuple[int, int]:
    point = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def make_click_through(window: tk.Misc) -> None:
    user32 = ctypes.windll.user32
    hwnd = user32.GetAncestor(window.winfo_id(), GA_ROOT)
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
    user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)


def round_window_corners(window: tk.Misc, radius: int) -> None:
    """Cut soft, round corners into a borderless window (Windows only)."""
    try:
        window.update_idletasks()
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hwnd = user32.GetAncestor(window.winfo_id(), GA_ROOT)
        width, height = window.winfo_width(), window.winfo_height()
        if not hwnd or width < 2 or height < 2:
            return
        gdi32.CreateRoundRectRgn.restype = wintypes.HANDLE
        gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
        gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
        user32.SetWindowRgn.restype = ctypes.c_int
        user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
        region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius, radius)
        if region and not user32.SetWindowRgn(hwnd, region, True):
            gdi32.DeleteObject(region)
    except Exception:
        pass


# ---- Speech to text and answers -------------------------------------------

def pcm_to_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    import io

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return buffer.getvalue()


def clean_speech(pcm: bytes) -> bytes:
    """Clean the recorded audio before speech-to-text.

    Step 1: lower steady background noise (fan, hum, hiss).
    Step 2: cut the quiet parts before and after the spoken words.
    Step 3: raise the volume to a clear, steady level.
    If anything fails, the original audio is used.
    """
    try:
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        if samples.size < SAMPLE_RATE // 4:
            return pcm
        frames = samples[: samples.size - samples.size % 400].reshape(-1, 400)
        frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-9)
        noise = float(np.percentile(frame_rms, 10))
        # Soft noise gate: pull quiet parts down to zero noise.
        voice = np.clip((frame_rms - noise * 1.15) / (noise * 0.6 + 60.0), 0.0, 1.0)
        gain = np.repeat(voice, 400)
        if gain.size < samples.size:
            gain = np.concatenate([gain, np.zeros(samples.size - gain.size, dtype=np.float32)])
        cleaned = samples * gain
        # Trim quiet parts at the start and end.
        loud = np.where(np.abs(cleaned) > max(noise * 1.3, 80.0))[0]
        if loud.size > SAMPLE_RATE // 5:
            start = max(0, int(loud[0]) - SAMPLE_RATE // 10)
            end = min(cleaned.size, int(loud[-1]) + SAMPLE_RATE // 5)
            cleaned = cleaned[start:end]
        # Normalise to a steady, clear level.
        peak = float(np.max(np.abs(cleaned))) or 1.0
        cleaned = cleaned * (0.9 * 32767.0 / max(peak, 2000.0))
        return np.clip(cleaned, -32768, 32767).astype(np.int16).tobytes()
    except Exception:
        return pcm


def record_question(stop_event: threading.Event, on_level=None) -> bytes:
    """Record from the microphone until the user pauses or presses F9 again."""
    blocks: list[bytes] = []
    recorded = 0.0
    started_at = time.time()
    speech_started = False
    speech_seconds = 0.0
    silence_seconds = 0.0
    noise_floor = 0.0
    calibrating = True
    block_seconds = BLOCK_SAMPLES / SAMPLE_RATE
    stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=BLOCK_SAMPLES)
    with stream:
        while not stop_event.is_set():
            data, _overflow = stream.read(BLOCK_SAMPLES)
            pcm = data.tobytes()
            blocks.append(pcm)
            recorded += block_seconds
            samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(samples * samples) + 1e-9))
            if on_level is not None:
                on_level(rms)
            if calibrating:
                noise_floor = max(noise_floor, rms) if recorded < block_seconds * 1.5 else noise_floor
                if recorded >= CALIBRATE_SECONDS:
                    calibrating = False
                continue
            threshold = max(SPEECH_RMS, noise_floor * 1.6 + 120.0)
            if rms > threshold:
                speech_started = True
                speech_seconds += block_seconds
                silence_seconds = 0.0
            else:
                if speech_started:
                    silence_seconds += block_seconds
            if speech_started and silence_seconds >= END_SILENCE_SECONDS and speech_seconds >= MIN_SPEECH_SECONDS:
                break
            if recorded >= MAX_RECORD_SECONDS:
                break
            if not speech_started and (time.time() - started_at) >= NO_SPEECH_SECONDS:
                raise RuntimeError("No speech heard. Press F9 and speak.")
    if not speech_started or speech_seconds < MIN_SPEECH_SECONDS:
        raise RuntimeError("No speech heard. Press F9 and speak.")
    return b"".join(blocks)


def _multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----DotAssistant" + str(int(time.time() * 1000))
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    for name, (filename, data, ctype) in files.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _post(url: str, body: bytes, headers: dict[str, str], timeout: float, tries: int = 3) -> dict:
    last_error: Exception | None = None
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = error.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            last_error = RuntimeError(f"HTTP {error.code}: {detail}")
            if error.code in (400, 401, 403, 404):
                break
        except Exception as error:
            last_error = error
        time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"Cannot reach the AI service: {last_error}")


def transcribe(pcm: bytes, api_key: str) -> str:
    cleaned = clean_speech(pcm)
    wav = pcm_to_wav(cleaned)
    body, ctype = _multipart(
        {"model": GROQ_STT_MODEL, "temperature": "0", "response_format": "json"},
        {"file": ("speech.wav", wav, "audio/wav")},
    )
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": ctype}
    started = time.time()
    result = _post(GROQ_BASE_URL + "/audio/transcriptions", body, headers, timeout=40)
    text = (result.get("text") or "").strip()
    log(f"speech-to-text {time.time() - started:.1f}s: {text[:120]}")
    if not text:
        raise RuntimeError("I did not catch any words. Press F9 and try again.")
    return text


def ask_ai(question: str, history: list[tuple[str, str]], api_key: str) -> str:
    messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    budget = HISTORY_CHARS
    for old_q, old_a in reversed(history[-HISTORY_TURNS:]):
        pair = old_q + "\n" + old_a
        if len(pair) > budget:
            break
        budget -= len(pair)
        messages.append({"role": "user", "content": old_q})
        messages.append({"role": "assistant", "content": old_a})
    messages.append({"role": "user", "content": question})
    payload = {
        "model": GROQ_AGENT_MODEL,
        "messages": messages,
        "max_tokens": MAX_ANSWER_TOKENS,
        "temperature": 0.6,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    started = time.time()
    result = _post(GROQ_BASE_URL + "/chat/completions", json.dumps(payload).encode(), headers, timeout=45)
    answer = result["choices"][0]["message"]["content"].strip()
    log(f"answer {time.time() - started:.1f}s, {len(answer)} chars")
    if not answer:
        raise RuntimeError("The AI sent an empty answer. Press F9 to try again.")
    return answer


# ---- Read aloud (Windows voice) -------------------------------------------

class Narrator:
    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None

    def speaking(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        if self.process is not None:
            try:
                self.process.terminate()
            except Exception:
                pass
            self.process = None

    def speak(self, text: str) -> None:
        self.stop()
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 0; $s.Speak([Console]::In.ReadToEnd())"
        )
        self.process = subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-Command", script],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        data = text.encode("utf-8", "replace")
        threading.Thread(target=self._feed, args=(self.process, data), daemon=True).start()

    @staticmethod
    def _feed(process: subprocess.Popen, data: bytes) -> None:
        try:
            process.stdin.write(data)
            process.stdin.close()
        except Exception:
            pass


# ---- App -------------------------------------------------------------------

class DotAssistant:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.api_key = os.environ.get("GROQ_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        self.state = "idle"
        self.status_line = STATUS_TEXT["idle"]
        self.question = ""
        self.answer = ""
        self.history: list[tuple[str, str]] = []
        self.recording_stop: threading.Event | None = None
        self.phase = 0.0
        self.narrator = Narrator()
        self.panel: tk.Toplevel | None = None
        self.panel_alpha = 0.0
        self.sidebar: tk.Toplevel | None = None
        self.events: queue.Queue = queue.Queue()

        root.withdraw()
        self._build_dot()
        self._register_hotkeys()
        self._start_tray()
        root.after(50, self._animate)
        root.after(50, self._drain_events)

    # -- tray ---------------------------------------------------------------
    def _tray_image(self) -> Image.Image:
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((12, 12, 52, 52), fill=(47, 128, 255, 255))
        draw.ellipse((20, 18, 34, 32), fill=(140, 190, 255, 255))
        return image

    def _start_tray(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Listen (F9)", lambda: self.root.after(0, self.toggle_listen)),
            pystray.MenuItem("Show answer (F7)", lambda: self.root.after(0, self.toggle_panel)),
            pystray.MenuItem("Read answer aloud / stop (F5)", lambda: self.root.after(0, self.toggle_narrate)),
            pystray.MenuItem("Type a question (F4)", lambda: self.root.after(0, self.toggle_sidebar)),
            pystray.MenuItem("Start a new conversation", lambda: self.root.after(0, self.new_conversation)),
            pystray.MenuItem("Quit", lambda: self.root.after(0, self.quit)),
        )
        self.icon = pystray.Icon("DotAssistant", self._tray_image(), "Dot Assistant", menu)
        threading.Thread(target=self.icon.run, daemon=True).start()

    def quit(self) -> None:
        try:
            self.narrator.stop()
        except Exception:
            pass
        try:
            self.icon.stop()
        except Exception:
            pass
        self.root.destroy()

    # -- dot ----------------------------------------------------------------
    def _build_dot(self) -> None:
        self.dot = tk.Toplevel(self.root)
        self.dot.overrideredirect(True)
        self.dot.attributes("-topmost", True)
        self.dot.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.dot.configure(bg=TRANSPARENT_KEY)
        self.canvas = tk.Canvas(self.dot, width=DOT_WINDOW, height=DOT_WINDOW,
                                bg=TRANSPARENT_KEY, highlightthickness=0)
        self.canvas.pack()
        self.dot.update_idletasks()
        make_click_through(self.dot)

    def _draw_dot(self) -> None:
        color = {"idle": BLUE, "listening": BLUE, "thinking": AMBER, "ready": GREEN, "error": RED}[self.state]
        c = DOT_WINDOW / 2.0
        r = DOT_SIZE / 2.0
        self.canvas.delete("all")
        glow = {"listening": 6, "thinking": 6, "ready": 5}.get(self.state, 3)
        self.canvas.create_oval(c - r - glow, c - r - glow, c + r + glow, c + r + glow,
                                fill=color, outline=color, stipple="gray50")
        if self.state in ("listening", "thinking"):
            count = 2 if self.state == "listening" else 1
            reach = DOT_WINDOW / 2.0 - r - 3
            for index in range(count):
                p = (self.phase + index / count) % 1.0
                ring_r = r + 2 + reach * p
                self.canvas.create_oval(c - ring_r, c - ring_r, c + ring_r, c + ring_r,
                                        outline=color, width=1)
        self.canvas.create_oval(c - r, c - r, c + r, c + r, fill=color, outline=LIGHT_BLUE)
        shine = r * 0.35
        self.canvas.create_oval(c - r * 0.55, c - r * 0.65, c - r * 0.55 + shine, c - r * 0.65 + shine,
                                fill=LIGHT_BLUE, outline="")

    def _animate(self) -> None:
        try:
            if self.state in ("listening", "thinking"):
                self.phase = (self.phase + 0.05) % 1.0
            x, y = get_cursor_pos()
            self.dot.geometry(f"{DOT_WINDOW}x{DOT_WINDOW}+{x + 6}+{y + 6}")
            self._draw_dot()
        except Exception:
            pass
        self.root.after(50, self._animate)

    # -- hotkeys ------------------------------------------------------------
    def _register_hotkeys(self) -> None:
        user32 = ctypes.windll.user32
        for hotkey_id, vk in ((HK_LISTEN, VK_F9), (HK_ANSWER, VK_F7),
                              (HK_NARRATE, VK_F5), (HK_TYPE, VK_F4)):
            if not user32.RegisterHotKey(None, hotkey_id, MOD_NOREPEAT, vk):
                log(f"could not register hotkey id {hotkey_id}")
        self.root.after(30, self._poll_hotkeys)

    def _poll_hotkeys(self) -> None:
        try:
            user32 = ctypes.windll.user32
            msg = wintypes.MSG()
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HK_LISTEN:
                        self.toggle_listen()
                    elif msg.wParam == HK_ANSWER:
                        self.toggle_panel()
                    elif msg.wParam == HK_NARRATE:
                        self.toggle_narrate()
                    elif msg.wParam == HK_TYPE:
                        self.toggle_sidebar()
        except Exception:
            pass
        self.root.after(30, self._poll_hotkeys)

    # -- state --------------------------------------------------------------
    def set_state(self, state: str, message: str | None = None) -> None:
        self.state = state
        self.status_line = message or STATUS_TEXT[state]
        self._refresh_panel_text()

    def _refresh_panel_text(self) -> None:
        if self.panel is None or self.text is None:
            return
        try:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            if self.question:
                self.text.insert("end", "You: " + self.question + "\n\n", "question")
            if self.answer:
                self.text.insert("end", self.answer + "\n\n", "answer")
            self.text.insert("end", self.status_line, "status")
            self.text.configure(state="disabled")
        except Exception:
            pass

    # -- panel --------------------------------------------------------------
    def toggle_panel(self) -> None:
        if self.panel is not None:
            self._close_panel()
            return
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        width, height = int(screen_w * PANEL_FACTOR), int(screen_h * PANEL_FACTOR)
        x, y = (screen_w - width) // 2, (screen_h - height) // 2
        panel = tk.Toplevel(self.root)
        panel.overrideredirect(True)
        panel.attributes("-topmost", True)
        panel.attributes("-alpha", 0.02)
        panel.configure(bg=PANEL_BG)
        panel.geometry(f"{width}x{height}+{x}+{y}")
        header = tk.Label(panel, text="Dot Assistant", bg=PANEL_BG, fg=MUTED,
                          font=("Segoe UI", 10), anchor="w")
        header.pack(fill="x", padx=22, pady=(16, 6))
        tk.Frame(panel, bg=DIVIDER, height=1).pack(fill="x", padx=22)
        text = tk.Text(panel, bg=PANEL_BG, fg=TEXT_COLOR, bd=0, highlightthickness=0,
                       wrap="word", font=("Segoe UI", 14), padx=22, pady=16, cursor="arrow")
        text.tag_configure("question", foreground=QUESTION_COLOR, font=("Segoe UI", 12))
        text.tag_configure("status", foreground=STATUS_COLOR, font=("Segoe UI", 11))
        text.pack(fill="both", expand=True)
        text.configure(state="disabled")
        panel.bind("<Escape>", lambda _e: self._close_panel())
        self.panel = panel
        self.text = text
        self.panel_alpha = 0.02
        self._refresh_panel_text()
        panel.update_idletasks()
        round_window_corners(panel, PANEL_RADIUS)
        self._fade_panel(PANEL_ALPHA)

    def _fade_panel(self, target: float) -> None:
        if self.panel is None:
            return
        step = (PANEL_ALPHA * 40 / max(PANEL_FADE_MS, 1))
        if target > self.panel_alpha:
            self.panel_alpha = min(target, self.panel_alpha + step)
        else:
            self.panel_alpha = max(target, self.panel_alpha - step)
        try:
            self.panel.attributes("-alpha", self.panel_alpha)
        except Exception:
            return
        if abs(self.panel_alpha - target) > 0.001:
            self.root.after(40, lambda: self._fade_panel(target))
        elif target <= 0.02:
            self._close_panel()

    def _close_panel(self) -> None:
        if self.panel is not None and self.panel_alpha > 0.05:
            self._fade_panel(0.02)
            return
        if self.panel is not None:
            try:
                self.panel.destroy()
            except Exception:
                pass
            self.panel = None
            self.text = None

    # -- typing sidebar -----------------------------------------------------
    def toggle_sidebar(self) -> None:
        if self.sidebar is not None:
            self.sidebar.destroy()
            self.sidebar = None
            return
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        sidebar = tk.Toplevel(self.root)
        sidebar.overrideredirect(True)
        sidebar.attributes("-topmost", True)
        sidebar.configure(bg=PANEL_BG)
        sidebar.geometry(f"{SIDEBAR_WIDTH}x110+{screen_w - SIDEBAR_WIDTH - 24}+{screen_h - 170}")
        label = tk.Label(sidebar, text="Type a question and press Enter", bg=PANEL_BG, fg=MUTED,
                         font=("Segoe UI", 9), anchor="w")
        label.pack(fill="x", padx=14, pady=(10, 2))
        entry = tk.Entry(sidebar, bg="#1A2230", fg=TEXT_COLOR, insertbackground=TEXT_COLOR,
                         relief="flat", font=("Segoe UI", 12))
        entry.pack(fill="x", padx=14, pady=(2, 12), ipady=6)
        entry.focus_force()

        def submit(_event=None) -> None:
            question = entry.get().strip()
            if not question:
                return
            entry.delete(0, "end")
            self.start_question(text=question)

        entry.bind("<Return>", submit)
        sidebar.bind("<Escape>", lambda _e: self.toggle_sidebar())
        self.sidebar = sidebar

    # -- actions ------------------------------------------------------------
    def new_conversation(self) -> None:
        self.history.clear()
        self.question = ""
        self.answer = ""
        self.set_state("idle")

    def toggle_narrate(self) -> None:
        if self.narrator.speaking():
            self.narrator.stop()
            return
        if self.recording_stop is not None:
            self.recording_stop.set()
        if self.answer:
            self.narrator.speak(self.answer)
        else:
            self.set_state("error", "There is no answer to read aloud yet.")

    def toggle_listen(self) -> None:
        if self.recording_stop is not None:
            self.recording_stop.set()
            return
        if self.state == "thinking":
            return
        if not self.api_key:
            self.set_state("error", "No Groq key found. Run set_key.cmd to save your key.")
            return
        self.narrator.stop()
        self.start_question()

    def start_question(self, text: str | None = None) -> None:
        if self.recording_stop is not None or self.state == "thinking":
            return
        self.question = ""
        self.answer = ""
        self.set_state("listening" if text is None else "thinking")
        stop = threading.Event()
        self.recording_stop = stop
        threading.Thread(target=self._worker, args=(stop, text), daemon=True).start()

    def _worker(self, stop: threading.Event, text: str | None) -> None:
        try:
            if text is None:
                pcm = record_question(stop)
                if stop.is_set():
                    self.events.put(("idle", None))
                    return
                self.events.put(("thinking", None))
                question = transcribe(pcm, self.api_key)
            else:
                question = text
            self.events.put(("question", question))
            answer = ask_ai(question, self.history, self.api_key)
            self.events.put(("answer", (question, answer)))
        except Exception as error:
            self.events.put(("error", str(error)))
        finally:
            self.recording_stop = None

    def _drain_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "thinking":
                    self.set_state("thinking")
                elif kind == "question":
                    self.question = value
                    self._refresh_panel_text()
                elif kind == "answer":
                    question, answer = value
                    self.question = question
                    self.answer = answer
                    self.history.append((question, answer))
                    self.history = self.history[-HISTORY_TURNS:]
                    self.set_state("ready")
                elif kind == "error":
                    self.set_state("error", value)
                elif kind == "idle":
                    self.set_state("idle")
        except queue.Empty:
            pass
        self.root.after(50, self._drain_events)


def main() -> int:
    enable_dpi_awareness()
    if not acquire_single_instance():
        return 0
    log("app started")
    root = tk.Tk()
    DotAssistant(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
