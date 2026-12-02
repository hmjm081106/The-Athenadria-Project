-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  The aegis command:  aegis build FILE.aeg  /  aegis run FILE.aeg
--                      aegis build --uefi FILE.aeg  (makes FILE.efi)
--                      aegis build --library libNAME.so.1 FILE.aeg
--                      aegis check [--brief] [--stdin] FILE.aeg  (for editors)
with Ada.Command_Line;    use Ada.Command_Line;
with Ada.Text_IO;         use Ada.Text_IO;
with Ada.IO_Exceptions;
with Ada.Directories;
with GNAT.OS_Lib;
with Ada.Strings.Unbounded;
with Aegis.Diag;
with Aegis.Lexer;
with Aegis.Syntax;
with Aegis.Check;
with Aegis.Gen;
with Aegis.Prelude;

procedure Aegis_Driver is

   procedure Usage is
   begin
      Put_Line (Standard_Error,
                "Aegis 0.6 - the programming language of Athenadria");
      New_Line (Standard_Error);
      Put_Line (Standard_Error,
                "  aegis build FILE.aeg   turn FILE.aeg into a program "
                & "called FILE");
      Put_Line (Standard_Error,
                "  aegis run FILE.aeg     build it, then run it");
      Put_Line (Standard_Error,
                "  aegis build --uefi FILE.aeg   make a UEFI application, "
                & "FILE.efi");
      Put_Line (Standard_Error,
                "  aegis build --library libNAME.so.1 FILE.aeg   make a "
                & "shared library C programs can use");
      Put_Line (Standard_Error,
                "  aegis check FILE.aeg   look for problems, build nothing");
      Put_Line (Standard_Error,
                "     --brief   each problem as one tab-separated line "
                & "(for editors)");
      Put_Line (Standard_Error,
                "     --stdin   the program text comes on standard input "
                & "(FILE.aeg gives its name and folder)");
      Set_Exit_Status (2);
   end Usage;

   --  aegis check: load, parse and check; no code, no files written.
   procedure Check_Only is
      Brief, From_Stdin : Boolean := False;
      Src_At : Natural := 0;
   begin
      for I in 2 .. Argument_Count loop
         if Argument (I) = "--brief" then
            Brief := True;
         elsif Argument (I) = "--stdin" then
            From_Stdin := True;
         elsif Src_At = 0 then
            Src_At := I;
         else
            Usage;
            return;
         end if;
      end loop;
      if Src_At = 0 then
         Usage;
         return;
      end if;
      Aegis.Diag.Brief := Brief;
      declare
         Src  : constant String := Argument (Src_At);
         Prog : Aegis.Syntax.Program;
         Text : Ada.Strings.Unbounded.Unbounded_String;
      begin
         begin
            if From_Stdin then
               while not End_Of_File (Standard_Input) loop
                  Ada.Strings.Unbounded.Append (Text, Get_Line (Standard_Input));
                  Ada.Strings.Unbounded.Append (Text, ASCII.LF);
               end loop;
               Aegis.Diag.Load_Text (Src, Aegis.Prelude.Source,
                                     Ada.Strings.Unbounded.To_String (Text));
            else
               Aegis.Diag.Load (Src, Aegis.Prelude.Source);
            end if;
         exception
            when Ada.IO_Exceptions.Name_Error =>
               if Brief then
                  Put_Line ("problem" & ASCII.HT & Src & ASCII.HT & "0"
                            & ASCII.HT & "0" & ASCII.HT & "0" & ASCII.HT
                            & "I can't find a file called " & Src & "."
                            & ASCII.HT & ASCII.HT);
               else
                  Put_Line (Standard_Error,
                            "I can't find a file called " & Src & ".");
               end if;
               Set_Exit_Status (1);
               return;
         end;
         Prog := Aegis.Syntax.Parse (Aegis.Lexer.Scan);
         --  A file with exports is a library, checked as one.
         Aegis.Check.Library_Mode := not Prog.Exports.Is_Empty;
         Aegis.Check.Analyze (Prog);
         if not Brief then
            Put_Line (Src & ": no problems found.");
         end if;
      exception
         when Aegis.Diag.Compile_Error =>
            Set_Exit_Status (1);
      end;
   end Check_Only;

   Uefi : constant Boolean :=
     Argument_Count = 3 and then Argument (1) = "build"
     and then Argument (2) = "--uefi";
   --  aegis build --library libname.so.1 FILE.aeg
   Library : constant Boolean :=
     Argument_Count = 4 and then Argument (1) = "build"
     and then Argument (2) = "--library";
begin
   if Argument_Count >= 2 and then Argument (1) = "check" then
      Check_Only;
      return;
   end if;
   if not Uefi and then not Library and then
     (Argument_Count /= 2
      or else (Argument (1) /= "build" and then Argument (1) /= "run"))
   then
      Usage;
      return;
   end if;

   declare
      Src : constant String := Argument (Argument_Count);
   begin
      if Src'Length < 5 or else Src (Src'Last - 3 .. Src'Last) /= ".aeg" then
         Put_Line (Standard_Error, "Aegis programs are files ending in .aeg, "
                                   & "like hello.aeg.");
         Set_Exit_Status (2);
         return;
      end if;

      declare
         Out_Name : constant String :=
           (if Library then Argument (3)
            else Src (Src'First .. Src'Last - 4) & (if Uefi then ".efi" else ""));
         Prog     : Aegis.Syntax.Program;
      begin
         begin
            Aegis.Diag.Load (Src, Aegis.Prelude.Source);
         exception
            when Ada.IO_Exceptions.Name_Error =>
               Put_Line (Standard_Error,
                         "I can't find a file called " & Src & ".");
               Set_Exit_Status (2);
               return;
         end;

         Prog := Aegis.Syntax.Parse (Aegis.Lexer.Scan);
         Aegis.Check.Library_Mode := Library;
         Aegis.Check.Analyze (Prog);
         Aegis.Gen.Generate (Prog, Out_Name, Uefi,
                             (if Library then Ada.Directories.Simple_Name (Out_Name) else ""));

         if Argument (1) = "run" then
            declare
               Path : constant String :=
                 (if (for some C of Out_Name => C = '/') then Out_Name
                  else "./" & Out_Name);
               No_Args : GNAT.OS_Lib.Argument_List (1 .. 0);
            begin
               Set_Exit_Status
                 (Exit_Status (GNAT.OS_Lib.Spawn (Path, No_Args)));
            end;
         end if;
      exception
         when Aegis.Diag.Compile_Error =>
            Set_Exit_Status (1);
      end;
   end;
end Aegis_Driver;
