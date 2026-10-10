# Athenadria source

Working copy of the code that lives in system paths on a running Athenadria
install, put under git so changes are reviewable and reversible. The system is
the deployment target, not the source of truth; edit here, then install.

| Tree here | Installed at |
|---|---|
| `minerva/` | `/usr/lib/minerva/` |
| `minerva-entrypoint.py` | `/usr/bin/minerva` |

Installing needs root, which the live USB session does not have, so changes go
out through a generated script run under `sudo`.

## Tests

    python3 minerva/test_minerva.py
