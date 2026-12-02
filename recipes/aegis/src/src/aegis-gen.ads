-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  Turning a checked program into an x86-64 machine-code program: a
--  static ELF executable that talks to the kernel directly, with no C
--  library, assembler or linker involved; or (Uefi) a PE32+ UEFI
--  application that talks only to the firmware; or (Library) a shared
--  library (ELF shared object) whose exported subprograms C programs call.
with Aegis.Syntax; use Aegis.Syntax;

package Aegis.Gen is

   procedure Generate (P : Program; Output : String; Uefi : Boolean := False;
                       Library : String := "");
   --  Library: the library's name (its soname, like "libudev.so.1"), or ""
   --  for a program.

end Aegis.Gen;
