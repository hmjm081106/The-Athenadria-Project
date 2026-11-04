# Leaena — desktop assistant (spec)

A Bonzi-Buddy-style desktop companion: a cut-out character who sits in a corner,
talks (espeak-ng voice + speech bubble), and answers a fixed set of scripted
commands. Named Leaena, one of the three pillars (Athenadria / Minerva / Leaena).

**You write `leaena`; this file is the blueprint, the gotchas, and the contract.**
Her personality — the actual words she says — is yours to author; this spec only
fixes the structure around them.

Hard rules:
- **Julian dates only, in and out.** Any date/time she speaks or shows comes from
  the Julian layer (jlib / athenadria-julian). No Gregorian, ever.
- Deterministic/scripted brain. No LLM.

---

## 1. Poses → states

Seven PNGs, 1024×1536, transparent cut-outs, in `~/Downloads/Pictures` (for dev;
packaged to `/usr/share/leaena/poses/`). Keep an explicit map — the filenames are
mixed-case:

| state     | file          | when shown |
|-----------|---------------|------------|
| `idle`    | `idle.png`    | resting default (90% of the time) |
| `talking` | `Talking.png` | while she is speaking |
| `greet`   | `Greet.png`   | launch, and "hello" |
| `idea`    | `Idea.png`    | a command succeeded / a tip |
| `thinking`| `Thinking.png`| while a command is being processed |
| `alert`   | `alert.png`   | an error / something's wrong |
| `stop`    | `Stop.png`    | refusal / "I can't do that" |

**Talking animation** (no mouth frames exist): while speech is playing, alternate
`talking` ↔ `idle` every ~350 ms so she looks like she's gesturing as she talks.
On speech end, settle on `idle`. A transient state (greet/idea/alert/stop) holds
~1.5 s then falls back to `idle`.

---

## 2. The window (GTK3, X11, picom is running)

One **character window**, app-painted, per-pixel alpha. The single most important
details, in order of how much time they'll cost you if wrong:

```python
win = Gtk.Window()
win.set_decorated(False)
win.set_app_paintable(True)                 # we paint; GTK draws nothing
screen = win.get_screen()
visual = screen.get_rgba_visual()           # REQUIRED for transparency
if visual: win.set_visual(visual)           # (picom composites it)
win.set_skip_taskbar_hint(True)
win.set_skip_pager_hint(True)
win.set_keep_above(True)
win.set_wmclass("Leaena", "Leaena")         # deprecated but still sets WM_CLASS
                                            # on X11 — i3 + picom rules match it
```

Draw handler clears to transparent first, then paints the current frame:

```python
cr.set_operator(cairo.OPERATOR_SOURCE)
cr.set_source_rgba(0, 0, 0, 0); cr.paint()  # wipe to fully transparent
cr.set_operator(cairo.OPERATOR_OVER)
# paint the scaled current-pose surface (see §3), then the bubble (see §5)
```

- **Size**: scale the 1024×1536 pose to a target **height of 360 px** (keeps
  aspect → ~240 px wide). Make this a config value; allow resize.
- **Dragging**: on button-1 press call `win.begin_move_drag(...)`; persist the
  new position (§7).
- **Click-through on empty pixels** (optional, v2): build a `cairo.Region` from
  the pose's alpha and `win.input_shape_combine_region(region)` so clicks on the
  transparent margin fall through to the desktop. Ship v1 without it (whole
  rectangle clickable); add later. Rebuild the region whenever the pose changes.

### picom exclusions (REQUIRED or she gets a grey box / shadow)

picom will otherwise draw a shadow, fade, and rounded-corner clip around her
transparent window. Add to `~/.config/picom/picom.conf` (it's package-config, so
do it via a small drop-in or document it — see §8):

```
shadow-exclude = [ "class_g = 'Leaena'" ];
fade-exclude   = [ "class_g = 'Leaena'" ];
# only if you have these enabled globally:
rounded-corners-exclude = [ "class_g = 'Leaena'" ];
```

### i3 rules

She must float free, not tile, and follow you across workspaces:

```
for_window [class="Leaena"] floating enable, border none, sticky enable
# optional summon/hide keybind -> see §6
```

---

## 3. Rendering the poses

- Load each PNG once into a `GdkPixbuf.Pixbuf`, scaled to target height
  (`Pixbuf.new_from_file_at_scale(path, -1, height, True)`), and keep a dict
  `self.frames[state] -> pixbuf`. Re-scale all on a resize.
- In the draw handler, `Gdk.cairo_set_source_pixbuf(cr, frames[cur], x, y)` then
  `cr.paint()`. Call `win.queue_draw()` whenever `cur` changes.
- A single `GLib.timeout_add(ms, tick)` drives both the talk-alternation and the
  transient-state timeout. Keep one timer; don't stack them.

---

## 4. Voice (piper → aplay)  — LOCKED

Neural TTS via **piper**, model **en_GB-jenny_dioco-medium** (British female).
espeak-ng was tried and rejected (robotic / "German"-sounding). Chosen by ear:
British female, slow deliberate pace, name said "lee-AY-nuh". Pipeline:

```python
PIPER  = "/usr/share/leaena/piper/piper"
MODEL  = "/usr/share/leaena/models/en_GB-jenny_dioco-medium.onnx"
EDATA  = "/usr/share/leaena/piper/espeak-ng-data"
LENGTH = "1.3"            # slower, deliberate pace (locked)

def speak(text):
    text = apply_pronunciation(text)             # §4a  (name etc.)
    wav = "/tmp/leaena-speech.wav"
    subprocess.run([PIPER, "--model", MODEL, "--espeak_data", EDATA,
                    "--length_scale", LENGTH, "--sentence_silence", "0.3",
                    "--output_file", wav], input=text.encode())
    p = subprocess.Popen(["aplay", "-q", wav])   # watch p: talking -> idle on exit
    return p
```

- piper reads text on **stdin**, writes a WAV; its RUNPATH is `$ORIGIN` so it
  finds its own libs (no LD_LIBRARY_PATH). Pass `--espeak_data`. No ffmpeg.
- Installed by the `leaena-voice` recipe to `/usr/share/leaena/` (§9).
- Enter `talking` when aplay starts; `GLib.child_watch_add` on aplay's pid →
  back to `idle` when it exits. Never block the GTK loop.
- One utterance at a time: kill the previous aplay before a new one.
- Synthesis is ~0.5 s/sentence. Cache WAVs of fixed lines if you want it snappier.

### 4a. Pronunciation map

piper phonemizes through espeak, which mispronounces some words. Apply a small
dict to the TTS text ONLY — the speech bubble always shows real spelling:

```python
PRONUNCIATION = {
    "Leaena": "Leayna",      # -> lee-AY-nuh  (locked by ear)
    # add any word the voice trips on:  {display_spelling: respelling}
}
def apply_pronunciation(text):
    import re
    for k, v in PRONUNCIATION.items():
        text = re.sub(rf"\b{re.escape(k)}\b", v, text)
    return text
```

---

## 5. Speech bubble

Draw it yourself on the same window surface, above her head, so there's no second
window to position:

- Reserve vertical space at the top of the window for the bubble (make the window
  taller than the pose; pose sits at the bottom).
- Rounded-rect + little tail, filled from the rice palette (lapis `#0E1E3D` on
  parchment, or gold on navy for night — read the *values*, don't hard-code a
  variable name).
- Text via Pango (`PangoCairo`), wrapped to the bubble width.
- Show the bubble while `talking` or for the transient reply window (~a few
  seconds), then clear.

---

## 6. Interaction model (Bonzi-style; change if you want)

- **Always on screen**, corner companion.
- **Left-click her** → a small borderless input window appears near her (a single
  `Gtk.Entry`); type a command, Enter dispatches, Esc/blur hides it.
- **Right-click her** → a tiny menu: *Hush* (stop talking), *Sleep* (hide),
  *Quit*.
- Optional i3 keybind to summon/focus the input, e.g.
  `bindsym $mod+l exec leaena --prompt` (sends a toggle via a socket/SIGUSR1 to
  the running instance, or launches it).
- **Proactive** (toggle in config, default on, gentle): greet once on launch
  ("greet" pose + a line), and at most one idle quip every ~20 min.

Keep the input a **separate** tiny window — mixing child widgets into an
app-paintable window is painful. The character window stays widget-free.

---

## 7. Command grammar (scripted, deterministic)

A dispatch table: each intent = (matcher, handler). Match on lowercased input with
simple keyword/`re` tests, first match wins, else the fallback. **You write the
spoken lines (her voice); this is the wiring and the required behaviours:**

| intent        | trigger examples            | behaviour |
|---------------|-----------------------------|-----------|
| date / time   | "date", "time", "what day"  | **Julian via jlib** — speak/show the Julian value, never Gregorian |
| health        | "status", "verify", "ok?"   | run `minerva verify`, parse the tail, report "N packages, M problems"; pose `idea` if clean else `alert` |
| launch app    | "open X", "launch X"        | map a known set (firefox, files/pcmanfm, images/nsxiv, terminal) → `subprocess.Popen`; unknown → `stop` pose + "I don't know that one" |
| joke          | "joke", "make me laugh"     | random from your list |
| who / help    | "who are you", "help"       | identity + the command list |
| hush          | "stop", "quiet"             | kill current speech, back to `idle` |
| sleep / quit  | "go away", "sleep", "quit"  | hide / exit |
| fallback      | (no match)                  | `thinking`→ a short "I didn't catch that" + optionally the help hint |

- **Julian is non-negotiable**: route every date/time answer through jlib. It
  lives at `/usr/local/lib/athenadria/jlib.py` (not on the default path). Exact
  call — keep it in one adapter so there's a single wiring point:

  ```python
  import sys; sys.path.insert(0, "/usr/local/lib/athenadria")
  from jlib import JDate

  def julian_now() -> str:
      # today() returns the JULIAN-calendar date; .format is a strftime subset
      return JDate.today().format("%A %d %B %Y")   # -> "Wednesday 22 October 2026"
  ```
  (Also available: `JDate.from_timestamp(ts)`, `.format("%Y-%m-%d")`, `%A %B %d`.)
- `minerva verify` can take a moment: run it in a thread / `Gio.Subprocess` async,
  hold `thinking` while it runs, report on completion. Don't freeze the UI.

---

## 8. Packaging (`leaena` recipe) + install

Proposed layout once the code exists:

```
recipes/leaena/
  recipe
  src/
    leaena            # the Python entry (chmod +x, #!/usr/bin/env python3)
    leaena.desktop    # so it appears in menus / autostart
    poses/*.png       # the 7 cut-outs
```

- recipe `stage()` installs: `src/leaena → /usr/bin/leaena`, poses →
  `/usr/share/leaena/poses/`, the .desktop → `/usr/share/applications/`.
- **picom + i3 config** are package-config (owned by other packages), so DON'T
  overwrite them from this recipe. Either ship a documented manual step, or add
  the lines to the rice generators (make them part of the i3/picom config the
  rice already owns). Simplest for now: a post-install note, like gvfs.
- Autostart: a `leaena.desktop` in `~/.config/autostart/` or an i3 `exec` line.

---

## 9. Build order

1. Package the voice (piper + jenny model). piper is **vendored as the prebuilt
   Linux binary** — building it from source means building onnxruntime, which is
   out of scope for this. The recipe fetches two sources, sha256-pinned:
   - piper bundle: `github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz`
     sha256 `a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992`
     → install binary + libs + `espeak-ng-data` to `/usr/share/leaena/piper/`.
   - jenny model: `huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/jenny_dioco/medium/en_GB-jenny_dioco-medium.onnx`
     sha256 `469c630d209e139dd392a66bf4abde4ab86390a0269c1e47b4e5d7ce81526b01`
     (+ `.onnx.json` sha256 `a9a7a93a317c9a3cb6563e37eb057df9ef09c06188a8a4341b0fcb58cba54dd4`)
     → `/usr/share/leaena/models/`.
   Test: `echo "I am Leayna." | /usr/share/leaena/piper/piper --model .../en_GB-jenny_dioco-medium.onnx --espeak_data .../espeak-ng-data --length_scale 1.3 --output_file /tmp/t.wav && aplay /tmp/t.wav`
2. Write `leaena` against this spec; run it from the repo for dev (poses from
   `~/Downloads/Pictures`, piper/model from `/usr/share/leaena/...`).
3. Package `leaena` itself (its Python + poses + .desktop) and wire picom/i3.

(The throwaway `espeak-ng` recipe from the first voice attempt was removed — the
piper bundle carries its own espeak-ng for phonemization.)

Open the door to v2 niceties only after v1 talks and answers: input-shape
click-through, richer idle behaviours, the socket-based summon.
