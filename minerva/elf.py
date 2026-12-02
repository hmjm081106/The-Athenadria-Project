# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Minimal ELF reader for Minerva.

Reads only what dependency measurement needs: the sonames a binary requires
(DT_NEEDED), the soname it provides (DT_SONAME), and its library search path
(DT_RPATH / DT_RUNPATH).

Deliberately has no third-party dependencies. Minerva has to be able to
describe the toolchain that built Minerva, so its foundation cannot rely on
packages that Minerva itself would need to install.
"""

import mmap
import struct

# Dynamic section tags we care about.
DT_NULL, DT_NEEDED, DT_STRTAB, DT_STRSZ = 0, 1, 5, 10
DT_SONAME, DT_RPATH, DT_RUNPATH = 14, 15, 29

PT_LOAD, PT_DYNAMIC = 1, 2

ET_EXEC, ET_DYN = 2, 3


class NotELF(Exception):
    """The file is not an ELF object (a script, data, or truncated)."""


class ELF:
    """A parsed ELF object.

    Attributes:
        needed:  list of sonames this object requires
        soname:  the soname this object provides, or None
        runpath: list of search-path entries from DT_RUNPATH/DT_RPATH
        is_lib:  True for shared objects (ET_DYN)
        bits:    32 or 64
        machine: e_machine (62 is x86-64, 3 is i386)
    """

    def __init__(self, path):
        self.path = path
        self.needed = []
        self.soname = None
        self.runpath = []
        self.bits = None
        self.e_type = None
        self.machine = None
        self._parse()

    @property
    def abi(self):
        """What the loader matches on: an object can only use libraries of
        the same word size and architecture."""
        return (self.bits, self.machine)

    @property
    def is_lib(self):
        """True for a shared object (ET_DYN).

        NOT the same as "is a library": every position-independent
        executable is ET_DYN too, so /usr/bin/git reads True here with no
        soname at all. Callers that mean "a library whose soname should be
        indexed" check the soname as well - see deps.measure_files.
        """
        return self.e_type == ET_DYN

    def _parse(self):
        """Read enough of the ELF header to know how to read the rest."""
        # Mapped rather than read: a system scan touches libLLVM, libxul and
        # the like, and only the headers and dynamic section are ever used.
        with open(self.path, "rb") as f:
            try:
                data = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            except ValueError:
                raise NotELF(self.path)       # empty file
        try:
            self._parse_data(data)
        finally:
            data.close()

    def _parse_data(self, data):
        """Pull soname, DT_NEEDED and RUNPATH out of the dynamic section.

        Parsed by hand rather than shelling out to readelf, because this is
        the foundation every dependency answer rests on: Minerva's most
        important measurement should not depend on another tool's output
        format staying the same.

        Two passes. The first collects the dynamic entries and finds the
        string table; the second resolves offsets into it, because a
        DT_NEEDED entry is an index that means nothing until the string
        table's address is known, and the entries can come in either order.
        """
        if len(data) < 64 or data[:4] != b"\x7fELF":
            raise NotELF(self.path)

        ei_class, ei_data = data[4], data[5]
        if ei_class not in (1, 2):
            raise NotELF(self.path)
        self.bits = 32 if ei_class == 1 else 64
        end = "<" if ei_data == 1 else ">"

        # Program header table location differs between ELF32 and ELF64.
        self.machine = struct.unpack_from(end + "H", data, 18)[0]
        if self.bits == 64:
            self.e_type = struct.unpack_from(end + "H", data, 16)[0]
            phoff = struct.unpack_from(end + "Q", data, 32)[0]
            phentsize, phnum = struct.unpack_from(end + "HH", data, 54)
        else:
            self.e_type = struct.unpack_from(end + "H", data, 16)[0]
            phoff = struct.unpack_from(end + "I", data, 28)[0]
            phentsize, phnum = struct.unpack_from(end + "HH", data, 42)

        if phoff == 0 or phnum == 0:
            return  # statically linked with no program headers

        loads, dyn = [], None
        for i in range(phnum):
            off = phoff + i * phentsize
            if off + phentsize > len(data):
                break
            if self.bits == 64:
                p_type = struct.unpack_from(end + "I", data, off)[0]
                p_offset, p_vaddr = struct.unpack_from(end + "QQ", data, off + 8)
                p_filesz = struct.unpack_from(end + "Q", data, off + 32)[0]
            else:
                p_type = struct.unpack_from(end + "I", data, off)[0]
                p_offset, p_vaddr = struct.unpack_from(end + "II", data, off + 4)
                p_filesz = struct.unpack_from(end + "I", data, off + 16)[0]
            if p_type == PT_LOAD:
                loads.append((p_vaddr, p_offset, p_filesz))
            elif p_type == PT_DYNAMIC:
                dyn = (p_offset, p_filesz)

        if dyn is None:
            return  # static binary: no dependencies to report

        def vaddr_to_off(addr):
            """Dynamic entries reference virtual addresses; map back to file."""
            for vaddr, offset, filesz in loads:
                if vaddr <= addr < vaddr + filesz:
                    return offset + (addr - vaddr)
            return None

        # First pass: locate the string table, collect tag values.
        entsize = 16 if self.bits == 64 else 8
        fmt = end + ("qQ" if self.bits == 64 else "iI")
        dyn_off, dyn_size = dyn
        strtab_addr = strtab_size = None
        entries = []
        for off in range(dyn_off, min(dyn_off + dyn_size, len(data)), entsize):
            if off + entsize > len(data):
                break
            tag, val = struct.unpack_from(fmt, data, off)
            if tag == DT_NULL:
                break
            entries.append((tag, val))
            if tag == DT_STRTAB:
                strtab_addr = val
            elif tag == DT_STRSZ:
                strtab_size = val

        if strtab_addr is None:
            return
        strtab_off = vaddr_to_off(strtab_addr)
        if strtab_off is None:
            return
        limit = len(data) if strtab_size is None else min(strtab_off + strtab_size, len(data))

        def s(index):
            """The NUL-terminated string at `index` in the string table.

            Returns None rather than raising for an offset past the end or
            bytes that are not UTF-8: a truncated or hostile object should
            measure as "cannot tell", not crash the walk over 299 packages.
            """
            start = strtab_off + index
            if start >= limit:
                return None
            nul = data.find(b"\x00", start, limit)
            if nul < 0:
                return None
            try:
                return data[start:nul].decode("utf-8")
            except UnicodeDecodeError:
                return None

        # Second pass: resolve the string-table offsets into names.
        for tag, val in entries:
            if tag == DT_NEEDED:
                name = s(val)
                if name:
                    self.needed.append(name)
            elif tag == DT_SONAME:
                self.soname = s(val)
            elif tag in (DT_RPATH, DT_RUNPATH):
                raw = s(val)
                if raw:
                    self.runpath.extend(p for p in raw.split(":") if p)


def read(path):
    """Parse `path`, or return None if it is not an ELF object."""
    try:
        return ELF(path)
    except (NotELF, OSError, struct.error):
        return None


def is_elf(path):
    """Cheap check: does this file start with the ELF magic?"""
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False
