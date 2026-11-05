# Leaena

Leaena is the visible face of **Athenadria Sentinel** — the companion who
speaks for a system that tends to itself. She is *only* the face. The design is
layered on purpose, and the layering is load-bearing:

| layer | what it is | where it lives |
|---|---|---|
| **Leaena** | the GTK3 face: poses, voice, a chat box | this package (`leaena`) |
| **Sentinel** | the brain: reads and repairs the system | `minerva sentinel …` (inside the package manager) |
| **Minerva** | the organ that does the work | the package manager itself |

**Why layered:** if Leaena's window crashes, Sentinel is untouched and the
system keeps protecting itself. If Leaena is never installed, `minerva sentinel`
still runs headless. The face holds no system logic of its own — every fact she
speaks comes from `minerva sentinel … --json`, and the only thing she runs as
root is the gated apply helper, with your password, each time.

She is **engineered, not AI**: every answer is read from the real system or
written from source, the same way every time. She fails honest — an unreadable
subsystem is reported as an error, never a fabricated "all clear."

## Pieces

- `src/leaena` — the GTK3 face (a Python script; no system logic).
- `src/poses/*.png` — her seven poses (installed to `/usr/share/leaena/poses`).
- `recipe` — installs the face, the art, and a `.desktop`.
- `src/sentinel-apply`, `src/askpass` — the **act layer**: a root helper and a
  GUI password dialog that let her *apply* an upgrade, password-gated and
  whitelisted. Installed separately and deliberately (see below).
- `tools/install-leaena.sh` — install her as a Minerva package.
- `tools/install-act-layer.sh` — grant her the gated power to repair.

## Dependencies

- **`leaena-voice`** — her voice (piper + the model), under `/usr/share/leaena`.
- **`minerva sentinel`** — her brain. Deploy the Sentinel change into Minerva
  before she can answer.

## Install

```sh
# the face (art + script + .desktop), as a tracked Minerva package:
sudo bash tools/install-leaena.sh

# optional, a conscious choice -- let her actually REPAIR (password-gated):
sudo bash tools/install-act-layer.sh
```

She autostarts under i3 (`exec --no-startup-id leaena`) and is pinned to the
bottom-right corner by a `for_window [class="Leaena"]` rule.

## Talking to her

By **chat**, not voice. Type in her box. She can report the system's health,
tell you what a change would affect, recall what changed and when, update a
package with your authorization, explain how Athenadria and Minerva work — and,
when you ask what a package depends on, open it in `minerva3d`, the same graph
in three dimensions.

> The operating system works for itself, but always in service of you.
