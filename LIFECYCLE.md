# Athenadria Release Lifecycle

> **2026-12-29: Athenadria 2.0 is the final version, and Athenadria is no
> longer in development.** No new baseline will be cut after it. What follows
> is the model 2.0 was built under, kept as a record.

Athenadria follows a **conservative, enterprise-style release model** — the same
discipline behind RHEL, Debian stable, and Ubuntu LTS. The system pins to
known-good versions and only moves when a new version has been **vetted and
blessed**, never merely because upstream shipped something.

The goal is plain: make Athenadria **virtually unbreakable**, so effort goes into
*writing new features* rather than *fixing broken updates*.

## Support window

**Each release is supported for up to 5 years.** During that window the pinned
baseline stays frozen except for blessed fixes. At the end of it, a new baseline
is cut — a deliberate, planned event, not a daily churn.

## What "blessed" means

A package's **committed recipe version-release is the vetted, known-good
version** — that is the release. Nothing auto-bumps. The recipe store *is* the
contract: what Minerva would build is what the maintainer has approved.

## How updating works

- **"Update the system" applies BLESSED updates only** — packages whose recipe
  version-release is newer than what is installed. These are versions the
  maintainer already vetted and committed, so they are safe by construction.
  This is built into Minerva, so it holds system-wide, not just in Leaena:

  | command | does |
  |---|---|
  | `minerva update` | apply every blessed update (`--list` to only show them) |
  | `minerva sentinel blessed` | the same list, for Leaena (`--json`) |
  | `minerva sentinel apply <pkg>` | one package to its blessed version |

  Each update is a `minerva cascade`: the package and everything that links it
  are rebuilt at the *recipe* version in one transaction, which rolls back
  whole if any binary is left unable to resolve.
- **Leaena applies blessed updates herself.** There is no update button: on
  her background checks she sees a blessed update, says so, applies it (no
  password -- the version was already vetted when its recipe was committed),
  and reports the result. One that fails is rolled back by the cascade,
  reported, and left for the owner; she does not retry it that day.
- **`minerva upgrade` is the maintainer's promotion tool**, not an update: it
  bumps a recipe to the newest upstream and builds it. Nothing on the system
  calls it on its own.
- Most of the time there are **zero** blessed updates — the system is already at
  its baseline, and "update" simply reports *"current and stable."* That is the
  intended, boring, unbreakable state.

## Upstream is informational only

`minerva check` polls upstreams to report what the wider world has released
(*"bluez 5.88 is out, when you're ready"*). **It never updates anything.** It is
a notice board, not a driver — and it stays disabled by default (it is a slow,
network-bound poll; see `relieve-minerva-check.sh`).

Promoting an upstream release into Athenadria is a deliberate maintainer act:

1. Bump the recipe to the new version.
2. Build and test it.
3. Commit it.

Only then is it a blessed update, eligible for "update the system."

## Why this model

A from-source distribution that chases every upstream release spends its life
fixing cascades (the icu/harfbuzz episode is the cautionary tale — see
`HISTORY.md`). Pinning to a vetted baseline for years at a time removes that
entire class of work. Stability is not the absence of features; it is what buys
the time to build them.

— Decided 2026-11-07.
