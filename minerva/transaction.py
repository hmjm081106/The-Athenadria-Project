# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Installing and removing packages, reversibly.

Every transaction saves the exact files it is about to overwrite or delete into
a rollback set before touching anything. If any step fails, the saved files go
back and the database is left as it was.

This is file-level rather than filesystem-level on purpose. A btrfs snapshot is
a good safety net for a whole upgrade session, but it is the wrong granularity
for a single package: rolling one back should not also undo unrelated work done
in the same hour.
"""

import os
import shutil
import stat
import time

from . import db, deps, index, pkg

ROLLBACK_ROOT = "/var/lib/minerva/rollback"


class TransactionError(Exception):
    """Raised when an install or removal must not proceed, or could not."""
    pass


class Transaction:
    """One install or removal, undoable until it is committed.

    Every file this replaces or deletes is copied into a backup directory
    first, and the package's database record is snapshotted, so rollback()
    can put the system back exactly as it was. commit() throws the backups
    away; anything else - an exception, a guard refusing - rolls back.

    `retain` keeps the backups after a successful commit, for looking at
    what a transaction actually touched.
    """

    def __init__(self, root="/", verbose=True, retain=False):
        # retain: keep the rollback set after a successful install so a caller
        # running several installs as one operation can still unwind this one
        # when a later package fails. See cascade.py.
        self.retain = retain
        # package database directory saved aside, so rollback can restore
        # the record as well as the files: (name, saved_path_or_None)
        self.db_saved = None
        self.root = root.rstrip("/") or "/"
        self.database = db.Database(self.root)
        self.verbose = verbose
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.saved = []        # (live_path, backup_path or None)
        self.created = []      # paths this transaction created

    # -- helpers ------------------------------------------------------------

    def _abs(self, p):
        """`p` resolved against this transaction's root."""
        return p if self.root == "/" else os.path.join(self.root, p.lstrip("/"))

    def _say(self, msg):
        """Print `msg` unless this transaction was asked to be quiet."""
        if self.verbose:
            print(msg)

    @property
    def _backup_dir(self):
        """Where this transaction keeps what it has replaced."""
        return self._abs(os.path.join(ROLLBACK_ROOT, self.id))

    def _backup_for(self, path):
        """Where this path's backup lives inside the rollback tree.

        Resolved through the live filesystem's symlinks. /usr/lib64 is a
        symlink to /usr/lib here, so a package can carry both spellings of one
        file; taking the path literally recreated /usr/lib64 as a symlink in
        the backup tree and then failed to mkdir underneath it, killing the
        install with a traceback. Both spellings now map to one slot.
        """
        live = self._abs(path)
        parent = os.path.realpath(os.path.dirname(live))
        resolved = os.path.join(parent, os.path.basename(live))
        root_real = os.path.realpath(self._abs("/"))
        rel = os.path.relpath(resolved, root_real)
        if rel.startswith(".."):                 # outside the root; keep as-is
            rel = path.lstrip("/")
        return os.path.join(self._backup_dir, rel)

    def _save(self, path):
        """Preserve an existing path before it is overwritten or removed."""
        live = self._abs(path)
        if not os.path.lexists(live):
            self.saved.append((path, None))
            return
        backup = self._backup_for(path)
        parent = os.path.dirname(backup)
        if os.path.islink(parent) or (os.path.exists(parent) and not os.path.isdir(parent)):
            # Something that is not a directory is standing where one needs to
            # be. Never happens once paths are resolved, but if it does, say so
            # rather than raising FileExistsError from deep inside makedirs.
            raise TransactionError(
                f"cannot back up {path}: {parent} exists and is not a directory")
        os.makedirs(parent, exist_ok=True)
        if os.path.islink(live):
            target = os.readlink(live)
            if os.path.lexists(backup):
                os.unlink(backup)
            os.symlink(target, backup)
        elif os.path.isdir(live):
            self.saved.append((path, None))   # directories are not destroyed
            return
        else:
            shutil.copy2(live, backup)
        self.saved.append((path, backup))

    def _snapshot_db(self, name):
        """Copy this package's database directory aside before it is rewritten.

        Restoring files without restoring the record leaves `minerva info` and
        the linkage graph describing a version that is no longer on disk.
        """
        base = os.path.join(self.database.path, name)
        dest = os.path.join(self._backup_dir, "db-record", name)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(base):
            shutil.copytree(base, dest, symlinks=True, dirs_exist_ok=True)
            self.db_saved = (name, dest)
        else:
            # not installed before: rolling back means forgetting it entirely
            self.db_saved = (name, None)

    def rollback(self):
        """Undo everything this transaction did."""
        for path in reversed(self.created):
            live = self._abs(path)
            try:
                if os.path.islink(live) or os.path.isfile(live):
                    os.unlink(live)
            except OSError:
                pass
        for path, backup in reversed(self.saved):
            if backup is None:
                continue
            live = self._abs(path)
            try:
                os.makedirs(os.path.dirname(live), exist_ok=True)
                if os.path.islink(backup):
                    if os.path.lexists(live):
                        os.unlink(live)
                    os.symlink(os.readlink(backup), live)
                else:
                    # Same rename-into-place as extraction: copying over a
                    # running program's file fails with "Text file busy".
                    tmp = os.path.join(os.path.dirname(live),
                                       f".minerva-restore.{os.getpid()}.{os.path.basename(live)}")
                    shutil.copy2(backup, tmp)
                    os.replace(tmp, live)
            except OSError:
                pass

        # The files are back; put the database record back too. Without this
        # the record keeps naming the version that was just undone, so
        # `minerva info` and `minerva deps` describe something that is no
        # longer on disk.
        if self.db_saved:
            name, saved = self.db_saved
            base = os.path.join(self.database.path, name)
            try:
                if os.path.isdir(base):
                    shutil.rmtree(base, ignore_errors=True)
                if saved is not None:
                    shutil.copytree(saved, base, symlinks=True)
                    self._say(f"  restored database record for {name}")
                else:
                    self._say(f"  removed database record for {name}")
            except OSError as exc:
                self._say(f"  WARNING: database record for {name} not restored: {exc}")

    def commit(self):
        """Drop a retained rollback set: the operation as a whole succeeded."""
        self.retain = False
        self._discard_rollback()

    def _discard_rollback(self):
        """Throw the backups away, making the transaction permanent."""
        if self.retain:
            return
        shutil.rmtree(self._backup_dir, ignore_errors=True)

    # -- pre-flight guards --------------------------------------------------
    #
    # Both run before anything is written, so refusing costs nothing and
    # leaves no partial state. Separate functions because each is a complete
    # question with its own answer, and because the body of install() should
    # read as the sequence of things it does rather than the things it first
    # checks.

    def _refuse_on_conflicts(self, archive, name, force):
        """Refuse if another package already owns a file this one ships.

        Two packages owning one path means whichever is removed last deletes
        a file the other still needs. `force` takes the files over instead.
        """
        paths = [p for k, _, p in archive.records if k != pkg.KIND_DIR]
        clashes = self.database.conflicts(paths, ignoring=name)
        if clashes and not force:
            listing = "\n".join(f"    {p}  (owned by {o})"
                                for p, o in sorted(clashes.items())[:10])
            raise TransactionError(
                f"{name}: {len(clashes)} file(s) already owned by another package:\n{listing}")

    def _refuse_on_lost_setuid(self, archive, name, force):
        """Refuse if a program that is setuid now would stop being setuid.

        A sudo that cannot become root, or an Xorg that cannot start, is a
        lockout rather than an upgrade - and the cause is invisible, because
        the install succeeded. `force` downgrades it to a warning.
        """
        special = stat.S_ISUID | stat.S_ISGID
        lost = []
        for path, mode in archive.modes().items():
            try:
                live = os.lstat(self._abs(path))
            except OSError:
                continue
            if stat.S_ISREG(live.st_mode) and live.st_mode & special and not mode & special:
                lost.append(f"{path} ({stat.filemode(live.st_mode)} -> {stat.filemode(stat.S_IFREG | mode)})")
        if not lost:
            return
        listing = "\n".join(f"    {l}" for l in lost)
        msg = (f"{name}: would remove setuid/setgid from:\n{listing}\n"
               f"  add a chmod to the recipe's stage(), or use --force")
        if not force:
            raise TransactionError(msg)
        self._say(f"  warning: {msg}")

    # -- simulation (dry-run) ----------------------------------------------

    def plan_install(self, archive_path):
        """What install() would do, computed WITHOUT writing anything: the same
        conflict and setuid checks, the file changes, and the packages that link
        this one (what an soname change would need rebuilt). The soname-drop
        guard itself runs only at real install time, which refuses before it
        writes, so the preview need not extract to measure."""
        archive = pkg.Archive(archive_path)
        name = archive.name
        existing = self.database.get(name)
        paths = [p for k, _, p in archive.records if k != pkg.KIND_DIR]
        special = stat.S_ISUID | stat.S_ISGID
        setuid_lost = []
        for path, mode in archive.modes().items():
            try:
                live = os.lstat(self._abs(path))
            except OSError:
                continue
            if stat.S_ISREG(live.st_mode) and live.st_mode & special and not mode & special:
                setuid_lost.append(path)
        new_paths = set(archive.paths())
        old_paths = set(existing.paths()) if existing else set()
        return {
            "name": name,
            "action": "upgrade" if existing else "install",
            "version": archive.fullversion,
            "from_version": existing.fullversion if existing else None,
            "conflicts": self.database.conflicts(paths, ignoring=name),
            "setuid_lost": setuid_lost,
            "added": len(new_paths - old_paths),
            "replaced": len(new_paths & old_paths),
            "removed": len(old_paths - new_paths),
            "dependents": self.database.dependents(name) if existing else {},
        }

    def plan_remove(self, name, keep_config=True):
        """What remove() would do, without writing anything: the packages that
        would break (the same guard remove enforces) and the file counts, using
        the identical kept-config and foreign-content rules."""
        entry = self.database.get(name)
        if entry is None:
            raise TransactionError(f"{name} is not installed")
        gone = kept = foreign = 0
        for digest, path in entry.files():
            live = self._abs(path)
            if keep_config and path.startswith("/etc/") and os.path.isfile(live) \
                    and pkg.hash_file(live) != digest:
                kept += 1
            elif digest and os.path.isfile(live) and pkg.hash_file(live) != digest:
                foreign += 1
            else:
                gone += 1
        return {"name": name, "version": entry.fullversion,
                "users": self.database.dependents(name),
                "remove": gone, "kept": kept, "foreign": foreign}

    # -- install ------------------------------------------------------------

    def install(self, archive_path, force=False):
        """Install one archive, rolling back entirely on any failure.

        Two guards refuse before anything is written: a file another package
        already owns, and a program that would lose setuid or setgid. The
        second exists because a sudo that cannot become root, or an Xorg that
        cannot start, is a lockout rather than an upgrade. `force` downgrades
        both to warnings.
        """
        archive = pkg.Archive(archive_path)
        name = archive.name
        existing = self.database.get(name)

        self._refuse_on_conflicts(archive, name, force)
        self._refuse_on_lost_setuid(archive, name, force)

        # before anything is written, so a failure can put the record back
        self._snapshot_db(name)

        verb = "upgrading" if existing else "installing"
        self._say(f"  {verb} {name} {archive.fullversion}")

        try:
            for _, _, path in archive.records:
                self._save(path)
            written = archive.extract(self.root)
            self.created = [p for p in written if p not in
                            {s for s, b in self.saved if b is not None}]

            # An upgrade leaves behind files the new version no longer ships.
            if existing:
                stale = set(existing.paths()) - set(archive.paths())
                for path in sorted(stale, reverse=True):
                    self._save(path)      # so a later failure can restore it
                    self._remove_path(path)

            measured = self._measure(name, archive, existing, force)

            meta = dict(archive.meta)
            self.database.record(name, meta, archive.records, archive.recipe,
                                 provenance=archive.provenance)
            self.database.record_deps(name, measured)
            self._refresh_waiting(name, measured)
        except Exception as exc:
            self._say(f"  failed: {exc}")
            self._say("  rolling back")
            self.rollback()
            raise
        self._discard_rollback()
        return archive

    # -- dependencies -------------------------------------------------------

    def _measure(self, name, archive, existing, force):
        """Measure the just-extracted files and check an upgrade has not
        dropped a soname that other packages still load.

        That is the classic way a from-source system breaks: libfoo.so.2
        becomes libfoo.so.3, the upgrade succeeds, and every program linked
        against .so.2 fails the next time it starts.
        """
        self.system = index.System(self.root)
        self.broken = []
        files = [p for k, _, p in archive.records if k != pkg.KIND_DIR]
        m = deps.measure_files(self.system, files)
        m.depends.discard(name)

        if existing:
            lost = self.database.deps(name).provides - m.provided
            broken = {}
            for other, sonames in self.database.dependents(name).items():
                hit = sorted(set(sonames) & lost)
                if hit:
                    broken[other] = hit
            if broken:
                listing = "\n".join(f"    {o} needs {', '.join(h)}"
                                    for o, h in sorted(broken.items())[:10])
                more = f"\n    … and {len(broken) - 10} more" if len(broken) > 10 else ""
                msg = (f"{name} {archive.fullversion} no longer provides "
                       f"{', '.join(sorted(lost))}, which {len(broken)} "
                       f"package(s) still load:\n{listing}{more}\n"
                       f"  rebuild them against the new version, or use --force")
                if not force:
                    raise TransactionError(msg)
                self._say(f"  warning: {msg}")
                self.broken = sorted(broken)

        if m.unresolved:
            self._say(f"  warning: nothing provides {', '.join(sorted(m.unresolved))}")
        if m.unowned:
            self._say(f"  note: loads {len(m.unowned)} librar"
                      f"{'y' if len(m.unowned) == 1 else 'ies'} no package owns: "
                      f"{', '.join(sorted(m.unowned))}")
        return m

    def _refresh_waiting(self, name, measured):
        """Re-measure packages whose records this install made wrong: ones
        waiting on something this package now provides (a soname that was
        missing, or a file that had no owner until this package claimed it),
        and ones a forced upgrade just broke."""
        stale = list(self.broken)
        for other in self.database.names():
            if other == name:
                continue
            d = self.database.deps(other)
            if other in stale:
                continue
            if any(d.needs.get(s) in (db.UNOWNED, db.MISSING) for s in measured.provided):
                stale.append(other)
        if not stale:
            return
        self.system = index.System(self.root)       # ownership just changed
        for other in stale:
            m = deps.measure_package(self.system, other)
            self.database.record_deps(other, m)
        self._say(f"  updated dependencies of {len(stale)} package(s): "
                  f"{' '.join(stale[:8])}{' …' if len(stale) > 8 else ''}")

    # -- remove -------------------------------------------------------------

    def _remove_path(self, path):
        """Delete one path, tolerating what is already gone.

        A directory is removed only when empty, so a directory two packages
        share survives the first of them being removed.
        """
        live = self._abs(path)
        try:
            if os.path.islink(live) or os.path.isfile(live):
                os.unlink(live)
                return True
        except OSError:
            pass
        return False

    def remove(self, name, keep_config=True, force=False, removing=()):
        """Remove `name`. `removing` names the other packages going in the
        same command, so removing a library together with everything that
        uses it is not refused."""
        entry = self.database.get(name)
        if entry is None:
            raise TransactionError(f"{name} is not installed")

        users = {o: s for o, s in self.database.dependents(name).items()
                 if o not in removing}
        if users:
            listing = "\n".join(f"    {o}  ({', '.join(s[:3])}{', …' if len(s) > 3 else ''})"
                                for o, s in sorted(users.items())[:15])
            more = f"\n    … and {len(users) - 15} more" if len(users) > 15 else ""
            msg = (f"{name} is needed by {len(users)} installed package(s):\n"
                   f"{listing}{more}")
            if not force:
                raise TransactionError(msg + "\n  remove them too, or use --force")
            self._say(f"  warning: {msg}")

        self._say(f"  removing {name} {entry.fullversion}")
        kept = 0
        foreign = 0
        try:
            # Symlinks first, so removing the file they point at cannot leave
            # a dangling link behind.
            for _, path in entry.links():
                self._save(path)
                self._remove_path(path)

            for digest, path in entry.files():
                live = self._abs(path)
                # Leave modified configuration behind rather than destroying
                # edits the user made by hand.
                if keep_config and path.startswith("/etc/") and os.path.isfile(live):
                    if pkg.hash_file(live) != digest:
                        kept += 1
                        continue
                # A package only removes files whose content it still owns. If
                # the digest no longer matches, something else overwrote this
                # path and deleting it would destroy the other package's file.
                # Real case: at-spi2-core 2.52 overwrote atk 2.38's headers,
                # while the database still credits atk - removing atk would
                # have taken at-spi2-core's content with it.
                if digest and os.path.isfile(live) and pkg.hash_file(live) != digest:
                    foreign += 1
                    continue
                self._save(path)
                self._remove_path(path)

            for path in sorted(entry.directories(), reverse=True):
                live = self._abs(path)
                try:
                    if os.path.isdir(live) and not os.listdir(live):
                        os.rmdir(live)
                except OSError:
                    pass

            self.database.forget(name)
        except Exception as exc:
            self._say(f"  failed: {exc}")
            self._say("  rolling back")
            self.rollback()
            raise
        self._discard_rollback()
        if kept:
            self._say(f"  kept {kept} modified file(s) under /etc")
        if foreign:
            self._say(f"  kept {foreign} file(s) whose content no longer matches "
                      f"what {name} installed - another package overwrote them")
        return entry


def verify(root, name):
    """Check an installed package against its recorded digests.

    Returns (missing, changed, unverifiable, unreadable, volatile).

    Not everything can be checked, and not every difference is a problem.

    `unverifiable` is "we cannot tell": a package adopted from a source that
    kept no digests has none to compare against, and a record may name a
    device node or fifo rather than a regular file.

    `volatile` is the opposite - we can tell it differs, and the difference
    means nothing. db.VOLATILE lists caches generated from other packages'
    files, so the digest recorded when the owning package was installed is
    wrong the moment anything else is installed. These were reported as
    modified until the exporter, which has to leave them out of every
    archive, made it obvious that verify was describing normal operation as
    damage. athenadria-base - the package every install depends on - was
    permanently "2 modified".

    Reporting any of these as "modified" would be false in a particular way:
    it says a file changed when all we know is that we cannot tell, or that
    it changed exactly as intended. A verifier that cries wolf is one people
    stop reading.
    """
    database = db.Database(root)
    entry = database.get(name)
    if entry is None:
        raise TransactionError(f"{name} is not installed")
    base = (lambda p: p) if root == "/" else (lambda p: os.path.join(root, p.lstrip("/")))
    missing, changed, unverifiable, unreadable, volatile = [], [], [], [], []
    for digest, path in entry.files():
        live = base(path)
        try:
            os.lstat(live)
        except FileNotFoundError:
            missing.append(path)
            continue
        except OSError:
            # A folder on the way is closed to us (/etc/sudoers.d is 0750 on
            # a new install): it may well be there. os.path.lexists said
            # "missing" here, and Leaena reported vesta's sudo rule gone on
            # every new install when she checked as the user.
            unreadable.append(path)
            continue
        if not digest:
            unverifiable.append(path)          # nothing was ever recorded
        elif not os.path.isfile(live) or os.path.islink(live):
            unverifiable.append(path)          # device node, fifo, socket
        else:
            try:
                live_digest = pkg.hash_file(live)
            except OSError:
                # Cannot read it, so cannot tell. Calling this "modified"
                # would cry wolf; skipping it silently would hide the hole.
                unreadable.append(path)
                continue
            if live_digest == digest:
                continue
            # It differs. Whether that matters depends on the path: a
            # generated cache differing is the system working.
            if path in db.VOLATILE:
                volatile.append(path)
            else:
                changed.append(path)
    return missing, changed, unverifiable, unreadable, volatile
