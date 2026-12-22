"""Voice ID: Chomu answers only your voice when you say his name, and ignores the TV and other people.

You read three short sentences once ("Learn my voice" in Settings); Chomu keeps a voiceprint of you (256 numbers,
not a recording) in %LOCALAPPDATA%\\carrier-mailer\\voiceid\\. After that, each time his name is heard, the last few
seconds of sound are compared with it on this computer: nothing is uploaded and nothing costs money.

Adapted from OpenUltron's voice_id.py (https://github.com/codeWithNitish01/OpenUltron, Apache License 2.0).
Model: WeSpeaker ResNet34 trained on VoxCeleb (CC BY 4.0), 26.5 MB, downloaded once from Hugging Face when you first
learn your voice, checked against its pinned fingerprint, and run with onnxruntime (pip install onnxruntime).
Input: 80-band Kaldi-style log-mel filterbanks, computed here with numpy.

Safe by design: without the model, onnxruntime or a voiceprint, or if anything here fails, everyone is heard as
before (Chomu never goes deaf). Very short words ("yes", "pause") can't be judged and are let through; that is safe
because no email goes out without your click in a box on the screen.
"""

import base64
import hashlib
import json
import os
import threading
import time
import urllib.request
from functools import lru_cache
from pathlib import Path

DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer" / "voiceid"
MODEL = DIR / "voxceleb_resnet34_LM.onnx"
PRINT = DIR / "owner.npy"
SETTINGS = DIR / "settings.json"
URL = "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx"
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
MODEL_MB = 26.5
# OpenUltron: the owner scored 0.36-0.54 live, other voices about 0.1
THRESHOLD = 0.3
MIN_SECONDS = 0.8  # shorter speech can't be judged: let it through
SR = 16000
MAX_SECONDS = 12  # a clip longer than this is cut to its last 12 seconds
# Read once to learn your voice. Nothing in them is a command, and his name listening is paused while you read.
LINES = [
    "Chomu, good morning. I am teaching you what my voice sounds like.",
    "Chomu, the trucks from Houston and Savannah are running on time today.",
    "Chomu, this is my voice. Please answer only me, and not the TV.",
]
_lock = threading.Lock()
last = {}  # the latest check, for Settings: {"at", "score", "owner"}


class VoiceIdError(Exception):
    """Something the person can act on (shown as it is)."""


def libraries():
    """"" when numpy and onnxruntime are there, otherwise what to install."""
    missing = []
    for name in ("numpy", "onnxruntime"):
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    return " ".join(missing)


def _settings():
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_on(on):
    DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({**_settings(), "on": bool(on)}), encoding="utf-8")
    return status()


def status():
    learned = PRINT.exists()
    return {"learned": learned, "on": learned and _settings().get("on", True), "model": MODEL.exists(),
            "missing": libraries(), "model_mb": MODEL_MB, "lines": LINES, "last": dict(last)}


def active():
    s = status()
    return s["on"] and s["model"] and not s["missing"]


# ------------------------------------------------------------------ the model
def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ensure_model(opener=urllib.request.urlopen):
    """Download the voice model once and check its fingerprint. Raises VoiceIdError if that fails."""
    with _lock:
        if MODEL.exists():
            if _sha(MODEL) == SHA256:
                return
            MODEL.unlink()  # damaged: fetch it again
        DIR.mkdir(parents=True, exist_ok=True)
        part = MODEL.with_suffix(".part")
        try:
            with opener(URL, timeout=180) as r, open(part, "wb") as f:
                for block in iter(lambda: r.read(1 << 20), b""):
                    f.write(block)
        except OSError as e:
            part.unlink(missing_ok=True)
            raise VoiceIdError(f"Could not download the voice model ({e}). Check the internet and try again.") from None
        if _sha(part) != SHA256:
            part.unlink(missing_ok=True)
            raise VoiceIdError("The voice model that came down was not the right file, so it was not used. Try again later.")
        part.replace(MODEL)
        _session.cache_clear()


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2  # leave the computer free for everything else
    return ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _mel_bank():
    """Kaldi's 80 triangular mel filters over 256 FFT bins (20 Hz to 8 kHz)."""
    import numpy as np

    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    edges = np.linspace(mel(20.0), mel(SR / 2), 82)
    bins = mel(np.arange(256) * SR / 512)
    lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0.0, np.minimum((bins - lo) / (mid - lo), (hi - bins) / (hi - mid)))


def fbank(audio):
    """(frames, 80) log-mel features, mean-normalized, like Kaldi/WeSpeaker."""
    import numpy as np
    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


def embed(audio):
    """Unit-length 256-number voiceprint of one clip (16 kHz float audio)."""
    import numpy as np
    out = _session().run(None, {"feats": fbank(audio)[None]})[0][0]
    return out / np.linalg.norm(out)


# ------------------------------------------------------------------ sound
def decode(b64):
    """The page sends 16 kHz mono 16-bit sound as base64: float audio, at most the last 12 seconds."""
    import numpy as np
    try:
        raw = base64.b64decode(b64 or "", validate=True)
    except ValueError:
        raise VoiceIdError("The sound did not arrive in one piece. Try again.") from None
    audio = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    return audio[-SR * MAX_SECONDS:]


def _voiced(audio):
    """Only the parts with someone talking (20 ms pieces louder than 15% of the loudest, with 60 ms around each), put
    together, and how many seconds of voice that is. Pauses and silence sound the same for everyone, so leaving them
    in makes every voice look more alike (a stranger scored 0.4 instead of 0.2 against the learned voice)."""
    import numpy as np
    frames = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(frames):
        return audio, 0.0
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    if rms.max() <= 1e-4:
        return audio, 0.0
    loud = rms > 0.15 * rms.max()
    keep = np.convolve(loud.astype(int), np.ones(7, dtype=int), mode="same") > 0  # 3 pieces (60 ms) either side
    return frames[keep].reshape(-1), float(loud.sum() * 0.02)


# ------------------------------------------------------------------ learning and checking
def enroll(clips_b64):
    """Learn the owner's voice from a few clips of them reading. Downloads the model the first time."""
    import numpy as np
    if libraries():
        raise VoiceIdError(f"Voice ID needs {libraries()} on this computer: run  pip install {libraries()}  and restart.")
    clips = [decode(c) for c in clips_b64 or []]
    good = []
    for c in clips:
        part, secs = _voiced(c)
        if secs >= 1.0:
            good.append(part)
    if len(good) < 2:
        raise VoiceIdError("I couldn't hear you well enough. Read each sentence out loud, close to the microphone.")
    ensure_model()
    prints = [embed(c) for c in good]
    mean = np.mean(prints, axis=0)
    mean /= np.linalg.norm(mean)
    DIR.mkdir(parents=True, exist_ok=True)
    np.save(PRINT, mean)
    _owner.cache_clear()
    set_on(True)
    agree = min(float(p @ mean) for p in prints)  # how alike the readings were: low means a noisy room
    return {**status(), "agree": round(agree, 2)}


def forget():
    """Delete the voiceprint: everyone is heard again."""
    PRINT.unlink(missing_ok=True)
    _owner.cache_clear()
    last.clear()
    return status()


@lru_cache(maxsize=1)
def _owner():
    import numpy as np
    return np.load(PRINT) if PRINT.exists() else None


def score(audio):
    """Similarity to the owner (about -1..1), or None when it can't be judged."""
    if not active() or _owner() is None:
        return None
    part, secs = _voiced(audio)
    if secs < MIN_SECONDS:
        return None
    return float(embed(part) @ _owner())


def check(clip_b64):
    """{"owner": bool, "score": float|None}: owner is False only when Voice ID is on and this clearly isn't you."""
    try:
        s = score(decode(clip_b64))
    except Exception:  # a broken model must never make Chomu deaf
        s = None
    owner = s is None or s >= THRESHOLD
    last.clear()
    last.update({"at": time.strftime("%H:%M:%S"), "score": None if s is None else round(s, 2), "owner": owner})
    return {"owner": owner, "score": last["score"]}
