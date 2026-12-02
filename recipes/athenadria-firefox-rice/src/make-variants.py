#!/usr/bin/python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Emit the day and night Firefox stylesheets from one template each.

The rules live in the .in templates; only the nine colours differ between
the two modes, so they are the only thing substituted. One template means a
rule added for night cannot go missing at dawn - the drift that a pair of
hand-maintained files always ends in.

READ THE VALUES, NOT THE NAMES. In day mode --ath-gold holds LAPIS and
--ath-cream holds dark blue: the roles invert, the variable names do not.
That is the same convention the i3 and alacritty rices already use, and the
names are kept so the 200 lines of rules below stay identical in both modes.

The palettes are the same ones alacritty.toml.day / .night use, so Firefox
matches the terminal rather than being a near miss.
"""

import os
import sys

PALETTES = {
    "night": {          # navy-dominant, gold accent
        "BG_DARK":     "#081022",
        "BG":          "#0E1E3D",
        "BG_LIGHT":    "#1B3A6B",
        "GOLD":        "#D4AF37",
        "GOLD_BRIGHT": "#F2C744",
        "TURQUOISE":   "#2AACB8",
        "CREAM":       "#EDE0C8",
        "CREAM_DIM":   "#8FA0BC",
        "RED":         "#9C3B2E",
    },
    "day": {            # papyrus-dominant, lapis accent
        "BG_DARK":     "#F7E7C1",
        "BG":          "#F0D28C",
        "BG_LIGHT":    "#D9AF5C",
        "GOLD":        "#1B3A6B",
        "GOLD_BRIGHT": "#2E6FBF",
        "TURQUOISE":   "#1E8B94",
        "CREAM":       "#0E1E3D",
        "CREAM_DIM":   "#5C6E8A",
        "RED":         "#8B3226",
    },
}


def render(template_path, out_path, palette):
    with open(template_path, encoding="utf-8") as fh:
        text = fh.read()
    for key, value in palette.items():
        text = text.replace(f"@{key}@", value)
    # A token left behind would ship a stylesheet Firefox drops on the floor,
    # silently - exactly the failure mode the @namespace bug already caused
    # once. Refuse instead.
    if "@" in text:
        leftovers = sorted({w for w in text.split() if w.startswith("@")
                            and w.endswith("@")})
        if leftovers:
            raise SystemExit(f"{template_path}: unsubstituted {leftovers}")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: make-variants.py <src-dir> <out-dir>")
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    for stem in ("athenadria-rice.css", "athenadria-content.css"):
        for mode, palette in PALETTES.items():
            render(os.path.join(src, stem + ".in"),
                   os.path.join(out, f"{stem}.{mode}"), palette)
    # The unsuffixed names stay, as the night variant, so a hand-written
    # @import of the old path keeps working instead of breaking silently.
    for stem in ("athenadria-rice.css", "athenadria-content.css"):
        render(os.path.join(src, stem + ".in"),
               os.path.join(out, stem), PALETTES["night"])


if __name__ == "__main__":
    main()
