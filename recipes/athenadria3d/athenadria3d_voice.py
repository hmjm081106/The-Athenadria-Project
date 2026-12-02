# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""athenadria3d_voice - Leaena's voice inside Athenadria3D.

The same voice as on the desktop: piper + en_GB-jenny_dioco, from the
leaena-voice package. say(text) stops whatever she was saying, speaks the new
words in the background and returns how many seconds they last (None when she
could not speak: no voice package, no sound - the words still show).
ATHENADRIA3D_MUTE=1 keeps her silent (test shots).
"""
import os, re, signal, subprocess, wave

PIPER = "/usr/share/leaena/piper/piper"
MODEL = "/usr/share/leaena/models/en_GB-jenny_dioco-medium.onnx"
EDATA = "/usr/share/leaena/piper/espeak-ng-data"
LENGTH = "1.3"
RUN = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
WAV = os.path.join(RUN, f"athenadria3d-voice-{os.getuid()}.wav")
PID = os.path.join(RUN, f"athenadria3d-voice-{os.getuid()}.pid")

# written -> spoken (her name is spoken "Leayna", the locked pronunciation)
SPOKEN = [("Leaena", "Leayna"), ("->", " to "), ("GiB", "gigabytes"),
          ("MiB", "megabytes"), ("%", " percent"), (" - ", ", ")]


def stop():
    try:
        pid = int(open(PID).read().strip())
        # only our own player: check it is aplay before killing
        if "aplay" in open(f"/proc/{pid}/comm").read():
            os.kill(pid, signal.SIGTERM)
    except Exception:
        pass
    try:
        os.remove(PID)
    except Exception:
        pass


def spoken(text):
    for a, b in SPOKEN:
        text = text.replace(a, b)
    text = re.sub(r"\s*\n\s*", " ", text)          # one flowing sentence run
    return re.sub(r"\s{2,}", " ", text).strip()


def say(text):
    stop()
    if os.environ.get("ATHENADRIA3D_MUTE") or not os.path.exists(PIPER):
        return None
    try:
        subprocess.run([PIPER, "--model", MODEL, "--espeak_data", EDATA,
                        "--length_scale", LENGTH, "--sentence_silence", "0.3",
                        "--output_file", WAV],
                       input=spoken(text).encode(), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=30)
        with wave.open(WAV) as w:
            seconds = w.getnframes() / float(w.getframerate())
        p = subprocess.Popen(["aplay", "-q", WAV], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        open(PID, "w").write(str(p.pid))
        return seconds
    except Exception:
        return None


def talk_line(seconds):
    """First output line the engine reads: how long her mouth moves."""
    return f"@talk {seconds:.2f}" if seconds else "@talk -"
