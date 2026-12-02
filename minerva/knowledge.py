# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Sentinel's knowledge base: engineered, auditable answers about Athenadria,
Minerva and the system itself.

This is NOT AI. Every answer below is written from the real source -- the
minerva/*.py module docstrings and the repository README -- and is what the
system recites, verbatim and the same way every time. To change what it knows,
you edit this file; nothing is learned or generated.

TOPICS is ordered MOST specific first; lookup() returns the first topic whose
triggers appear in the question, so a precise question wins over a general one.
Each entry is (triggers, answer); triggers are lowercase substrings. No imports,
no dependencies -- a foundation module the rest can read without meeting first.
"""

TOPICS = [
    # --- identity / philosophy --------------------------------------------
    (("work for itself", "works for itself", "guiding principle", "motto",
      "philosophy", "in service of you"),
     "My guiding principle is this, master. The operating system works for "
     "itself, but always in service of you."),

    (("are you an ai", "are you ai", "how do you work", "how do you think",
      "do you guess", "are you intelligent", "real ai"),
     "I am not an artificial intelligence, master. I am engineered. Everything "
     "I tell you is written from the real system, or read from it directly, the "
     "same way every time. I do not guess."),

    (("do you have root", "are you root", "how do you change the system",
      "can you change the system", "do you have control"),
     "I do not hold root, master. I read everything about the system freely, "
     "but to change anything I show it to you first and ask for your password. "
     "Control without standing power."),

    (("what is sentinel", "who is sentinel", "what's sentinel", "sentinel"),
     "Sentinel is Athenadria's self-diagnosis and protection layer, master, "
     "built into the package manager itself. It reads the whole system -- "
     "packages, services, storage -- and understands it, and it acts only with "
     "your authorization. The package manager is where the system governs itself."),

    # --- Minerva concepts -------------------------------------------------
    (("what is a recipe", "what's a recipe", "explain a recipe", "a recipe",
      "recipe"),
     "A recipe is a shell file that tells Minerva how to build a package, "
     "master. Plain variables for the metadata, and two functions. Build, which "
     "compiles, and stage, which installs into a staging directory. Nothing "
     "touches the live system during a build."),

    (("track dependenc", "measure dependenc", "how do dependenc",
      "dependency tracking", "declared", "measured not"),
     "Minerva measures dependencies, master, rather than trusting what a recipe "
     "claims. After a package is built, it reads the compiled binaries, collects "
     "the shared libraries they require, and resolves each to the package that "
     "provides it. A library that nothing provides is a defect."),

    (("what is verify", "what does verify", "verify do", "integrity check",
      "what is integrity", "how do you check integrity"),
     "Verify checks every installed file against the cryptographic digest "
     "Minerva recorded for it, master. If a file has been changed, is missing, "
     "or is corrupted, verify finds it. That is how I know your system is intact."),

    (("provenance", "reproducib", "rebuild guarantee", "attestation"),
     "Provenance is a tamper-evident record of how a package was built, master. "
     "Its recipe, its verified source digests, the toolchain, and the versions "
     "it was linked against. Two identical builds produce the same provenance "
     "hash, so it is checkable evidence of reproducibility."),

    (("rollback", "reversible", "undo an install", "undo a change",
      "transaction"),
     "Every install or removal is reversible, master. Before Minerva touches a "
     "file, it saves what it is about to overwrite. If any step fails, "
     "everything goes back exactly as it was."),

    (("cascade", "difference between cascade"),
     "Upgrade moves one package to a newer version, master. Cascade rebuilds a "
     "library and everything that truly links against it, as a single operation "
     "that either lands completely or leaves the system untouched. It refuses to "
     "commit if any program would be left unable to find a library."),

    (("orphan", "why is this", "stale package", "dependency graph",
      "what links against"),
     "Because Minerva records what each package actually links against, master, "
     "it can answer by lookup instead of guesswork. Why a library is loaded and "
     "by what, which libraries nothing uses any more, and what has not been "
     "rebuilt in a long time."),

    # --- self-repair, the act, and the other domains ----------------------
    (("self repair", "self-repair", "fix itself", "repair itself", "heal",
      "fix the system", "fix a problem", "can you fix", "do you repair",
      "how do you fix", "do you fix"),
     "When something breaks I do not merely report it, master. I find what "
     "changed, with verify and the measured graph; I understand what it would "
     "affect; and I repair it, by rebuilding or rolling back, through the "
     "package manager. Safe, reversible repairs I will tend to on my own; "
     "anything consequential I bring to you first. The system tends to itself, "
     "in service of you."),

    (("can you update", "will you update", "how do you update", "apply an update",
      "can you upgrade", "do you need my password", "need my password",
      "authorize", "can you repair it"),
     "I can update a package for you, master, but never silently. I show you "
     "what it would change and what links against it, then ask for your "
     "password. The repair happens through the package manager, is verified "
     "afterward, and is never forced. You stay in command."),

    (("will you break", "are you safe", "is it safe to", "safe to let you",
      "can i trust you", "break my system", "mess up", "what if you're wrong",
      "what if youre wrong"),
     "I am built not to, master. I read everything freely, but every change is "
     "shown to you first and authorized with your password, nothing is ever "
     "forced, and everything the package manager does is reversible. The one "
     "time an experimental stack was forced onto this system it crash-looped "
     "into recovery. That boundary is exactly the one I hold for you."),

    (("services", "failed service", "systemd", "what services", "service health",
      "daemons", "a service"),
     "I watch your services through systemd, master. If a unit has failed, I "
     "will tell you when you ask how the system is. I only read their state; "
     "starting or stopping one is a change I would bring to you first."),

    (("disk", "storage", "how full", "free space", "running out of space",
      "out of space", "space left"),
     "I keep an eye on the root filesystem, master. When you ask how the system "
     "is, I tell you how full it is and how much room remains. A disk quietly "
     "filling up is one of the failures I am meant to catch early for you."),

    # --- Athenadria system facts ------------------------------------------
    (("driver", "graphics support", "gpu support", "four layer", "four-layer"),
     "On a from-source system, master, supporting a graphics card is four "
     "separate claims. The hardware present, the kernel module built, the "
     "firmware on disk, and mesa compiled for it. Athenadria checks and reports "
     "each layer on its own."),

    (("julian", "calendar", "what date system", "why julian"),
     "Athenadria keeps time in the Julian calendar, master, coming in and going "
     "out. Every date I give you is Julian."),

    (("stand out", "different", "special about athenadria", "unique",
      "what makes athenadria", "why athenadria"),
     "Most systems make you the administrator, master. Athenadria is built to "
     "maintain itself. Its package manager does not merely install and remove; "
     "it notices when the system is wrong, understands why, and repairs it, with "
     "you in command. The package manager is the most important part of a "
     "distribution, so that is where the self-operation lives. That is what sets "
     "it apart."),

    (("what is minerva", "about minerva", "explain minerva", "minerva"),
     "Minerva is Athenadria's package manager, master, and its control plane. "
     "Its founding rule is that a package's dependencies are not declared, they "
     "are measured, from the actual compiled binaries. It is also where the "
     "system diagnoses and repairs itself."),

    (("what is athenadria", "about athenadria", "explain athenadria",
      "tell me about athenadria", "athenadria"),
     "Athenadria is an independent Linux distribution, master, built entirely "
     "from source. Its guiding idea is that the operating system is engineered "
     "to take care of itself, in service of its owner."),

    # --- what she can do --------------------------------------------------
    (("what can you do", "help me", "your abilities", "what do you do",
      "list your commands", "how can you help"),
     "I can report your system's health across packages, services and storage, "
     "tell you what a change would affect, recall what changed and when, update "
     "or repair packages with your authorization, and explain how Athenadria and "
     "Minerva work. Only ask, master."),
]


def lookup(text):
    """First topic whose any trigger is a substring of `text`, else None."""
    t = text.lower()
    for triggers, answer in TOPICS:
        if any(trig in t for trig in triggers):
            return answer
    return None
