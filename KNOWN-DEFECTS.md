# Known defects

What is known to be wrong, as of 2026-12-02. An entry leaves this file only
when the fix is built, installed and verified.

Status: **OPEN** / **DECIDE** (needs a human choice) / **UNVERIFIED** (carried
forward from the older register, not re-checked since).

The older, longer register (2026-10-10 to 2026-11-11, with every fixed entry
and the story behind it) is kept in git history:

    git show 7c0f3ad~1:KNOWN-DEFECTS.md

---

## Checked on 2026-12-02 (kernel 7.2.8-pm7)

Health checks all pass: `test_minerva.py` 65/65, `athenadria-appcheck` 53 apps
0 problems, `tests/test_boot.py` 78/78, and the installer renders every screen
for Intel, AMD and NVIDIA hardware. `athenadria-installer` 1.0-10 and
`athenadria3d` 0.9-4 verify clean.

### Open

- **OPEN** The kernel's compiled default governor is still
  `CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y`. At runtime the box does run
  `schedutil`, so nothing is wrong today, but a kernel without the runtime
  fix would idle at full clock. Fix: `CONFIG_CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y`
  the next time a kernel is built.
- **OPEN** Recipes in the repo and in Minerva's store (`/var/lib/minerva/
  recipes`) differ in 221 places. 166 differ only in content at the same
  version - mostly sha256 pins that exist in the repo and not in the store,
  plus the 17 licence lines changed on 2026-12-02. 55 differ in version, and
  the direction is not known per recipe (example: `fmt` is installed at
  12.2.0, its repo recipe says 11.2.0). Reconcile each, then commit.
  **Do NOT run `tools/sync-recipe-store.sh`**: it copies repo to store and
  would revert real bumps.
- **OPEN** `builder` (uid 1000, in `wheel`, no home, no processes, owns no
  files, referenced nowhere) is a leftover build account; the project decided
  2026-12-02 to remove it: `sudo userdel builder`.
- **OPEN** `minerva verify`: `lvm2` reports `/etc/lvm/lvmlocal.conf` modified
  (probably a deliberate local edit - confirm); 313 packages have no
  provenance because they were built before provenance existed; 7 packages
  cannot be fully checked without root.
- **OPEN, before the repository is ever made public:** `medieval_library_kit.glb`
  (Sketchfab Standard, "not redistributed on its own") and `venus.glb` (Scan the
  World, licence not recorded) are committed so the private repo can rebuild
  Athenadria3D. Confirm their licences or replace them with redistributable
  models first. The project chose on 2026-12-02 to commit them anyway.

### Closed since the older register

- SSH accepted passwords through keyboard-interactive although
  `PasswordAuthentication` was off. Fixed 2026-12-02 (`KbdInteractiveAuthentication
  no`, the stale drop-in disabled, config reloaded); verified from another
  machine: only `publickey` is offered, key logins still work.
- `athenadria-orrery` stays owned (closed), decided 2026-12-02.

- pacman debris in `athenadria-base`: gone (no `pacman-db-upgrade`, no
  `makepkg-template`, no `pacman.mo` catalogues).
- The boot tests that failed on the AMD desktop (missing `System.map`,
  NVIDIA-only assumption) now pass.
- The ash/readline licence conflict, fixed 2026-11-11 (ash has its own line
  editor), and the licence itself: the project is now open under GPL-3.0 with
  attribution, see `LICENSE`.

---

## Carried forward, not re-checked

These come from the older register and may be fixed, or may no longer apply
after the move to Victoria and Vesta. Read the entry in git history before
acting on any of them:

- Minerva: a failed cascade leaves its build artifact in
  `/var/cache/minerva/packages`, and the cascade path does not restore the
  recipe.
- Upgrades build the same package up to three times.
- Leaked RUNPATHs in three packages.
- Packages loading libraries nothing provides.
- Many recipes did not verify what they download (this was 185 on
  2026-11-01; the sha256 pinning work since has reduced it).
- `athenadria-base` ships codec libraries with no headers or `.pc` files.
- The app menu and its icons.
- `visual-studio-code` (a `latest` redirect, bump by hand) and `ollama`
  (15 sources, `_llamacpp` must match by hand).
- `athenadria-profile-cpu` was a no-op on the AMD desktop.
