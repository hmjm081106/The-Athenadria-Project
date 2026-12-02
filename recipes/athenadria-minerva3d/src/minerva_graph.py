#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Export Minerva's linkage graph as JSON.

Minerva records, per package, the sonames it PROVIDES and the sonames it
NEEDS together with which package provides each one. That is measured from
the ELF files themselves, not declared in a recipe - so this graph is what
the system actually links, not what someone wrote down.

    needs <soname> <package>     ->  an edge, this package -> that one
    provides <soname>            ->  what this package offers

Output: {"nodes": [...], "edges": [...]} on stdout.
"""
import json
import os
import sys

DB = "/var/lib/minerva/db"


def meta(pkg):
    out = {}
    try:
        for line in open(os.path.join(DB, pkg, "meta"), encoding="utf-8"):
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def main():
    pkgs = sorted(d for d in os.listdir(DB) if os.path.isdir(os.path.join(DB, d)))

    provides = {}
    needs = {}
    for p in pkgs:
        provides[p] = set()
        needs[p] = set()
        try:
            fh = open(os.path.join(DB, p, "deps"), encoding="utf-8")
        except OSError:
            continue
        with fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if parts[0] == "provides" and len(parts) >= 2:
                    provides[p].add(parts[1])
                elif parts[0] == "needs" and len(parts) >= 3 and parts[2]:
                    needs[p].add((parts[1], parts[2]))

    # collapse soname-level edges to package-level, keeping a count so a
    # package that links another through twelve libraries reads as a heavier
    # relationship than one linking through a single symbol
    edge_weight = {}
    for p in pkgs:
        for soname, target in needs[p]:
            if target == p or target not in provides:
                continue
            edge_weight[(p, target)] = edge_weight.get((p, target), 0) + 1

    indeg = {p: 0 for p in pkgs}
    outdeg = {p: 0 for p in pkgs}
    for (a, b) in edge_weight:
        outdeg[a] += 1
        indeg[b] += 1

    def nfiles(p):
        try:
            with open(os.path.join(DB, p, "files"), encoding="utf-8") as f:
                return sum(1 for _ in f)
        except OSError:
            return 0

    nodes = []
    for p in pkgs:
        m = meta(p)
        nodes.append({
            "name": p,
            "version": m.get("version", ""),
            "summary": m.get("summary", "").strip('"'),
            "provides": len(provides[p]),
            "files": nfiles(p),
            # in = how many packages link THIS one: the measure of how load
            # bearing it is. out = how many it reaches for itself.
            "in": indeg[p],
            "out": outdeg[p],
        })

    edges = [{"from": a, "to": b, "w": w} for (a, b), w in sorted(edge_weight.items())]
    json.dump({"nodes": nodes, "edges": edges}, sys.stdout)


main()
