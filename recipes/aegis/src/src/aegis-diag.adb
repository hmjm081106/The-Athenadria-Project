-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
with Ada.Text_IO;             use Ada.Text_IO;
with Ada.Strings.Unbounded;   use Ada.Strings.Unbounded;
with Ada.Characters.Handling; use Ada.Characters.Handling;
with Ada.Containers.Vectors;
with Ada.Containers.Indefinite_Hashed_Sets;
with Ada.Directories;
with Ada.Environment_Variables;
with Ada.IO_Exceptions;
with Ada.Strings.Hash;

package body Aegis.Diag is

   Text : Unbounded_String;
   Name : Unbounded_String;  --  the main file

   Base : Natural := 0;  --  length of the prelude

   --  Where each file starts in Text, in order.
   type Region is record
      Start : Positive;
      Name  : Unbounded_String;
   end record;
   package Region_Vectors is new Ada.Containers.Vectors (Positive, Region);
   package Name_Sets is new Ada.Containers.Indefinite_Hashed_Sets
     (String, Ada.Strings.Hash, "=");
   Regions : Region_Vectors.Vector;
   Units   : Name_Sets.Set;   --  every unit loaded or being loaded
   Main_At : Positive := 1;
   Given_Text : Unbounded_String;     --  Load_Text: the main file's text
   Use_Given  : Boolean := False;

   --  Brief: one line, tab-separated, on standard output.
   function Flat (S : String) return String is
      R : String := S;
   begin
      for C of R loop
         if C in ASCII.HT | ASCII.LF | ASCII.CR then
            C := ' ';
         end if;
      end loop;
      return R;
   end Flat;

   procedure Put_Brief (File : String; Line, Col, Len : Natural;
                        Message, Explain, Hint : String) is
      function Img (N : Natural) return String is
         S : constant String := Natural'Image (N);
      begin
         return S (S'First + 1 .. S'Last);
      end Img;
   begin
      Put_Line ("problem" & ASCII.HT & Flat (File) & ASCII.HT & Img (Line)
                & ASCII.HT & Img (Col) & ASCII.HT & Img (Len) & ASCII.HT
                & Flat (Message) & ASCII.HT & Flat (Explain) & ASCII.HT
                & Flat (Hint));
   end Put_Brief;

   function Read_File (Path : String) return String is
      F : File_Type;
      R : Unbounded_String;
   begin
      Open (F, In_File, Path);
      while not End_Of_File (F) loop
         Append (R, Get_Line (F));
         Append (R, ASCII.LF);
      end loop;
      Close (F);
      return To_String (R);
   end Read_File;

   function Directory_Of (Path : String) return String is
   begin
      for I in reverse Path'Range loop
         if Path (I) = '/' then
            return Path (Path'First .. I);
         end if;
      end loop;
      return "";
   end Directory_Of;

   --  Where to find Unit's file: next to the file that needs it, then in
   --  each directory of AEGIS_PATH. "" if nowhere.
   function Find_Unit (Unit, Near : String) return String is
      File : constant String := Unit & ".aeg";
      Path : constant String :=
        (if Ada.Environment_Variables.Exists ("AEGIS_PATH")
         then Ada.Environment_Variables.Value ("AEGIS_PATH") else "");
      First : Positive := Path'First;
   begin
      if Ada.Directories.Exists (Directory_Of (Near) & File) then
         return Directory_Of (Near) & File;
      end if;
      for I in Path'First .. Path'Last + 1 loop
         if I > Path'Last or else Path (I) = ':' then
            if I > First then
               declare
                  Dir : constant String := Path (First .. I - 1);
               begin
                  if Ada.Directories.Exists (Dir & "/" & File) then
                     return Dir & "/" & File;
                  end if;
               end;
            end if;
            First := I + 1;
         end if;
      end loop;
      return "";
   end Find_Unit;

   procedure Add_File (Path : String) is
      S : constant String :=
        (if Use_Given and then Path = To_String (Name) then To_String (Given_Text)
         else Read_File (Path));
      I : Positive := S'First;

      procedure Skip_Space is
      begin
         loop
            while I <= S'Last and then S (I) in ' ' | ASCII.HT | ASCII.LF
                                               | ASCII.CR
            loop
               I := I + 1;
            end loop;
            exit when I + 1 > S'Last or else S (I .. I + 1) /= "--";
            while I <= S'Last and then S (I) /= ASCII.LF loop
               I := I + 1;
            end loop;
         end loop;
      end Skip_Space;

      function Is_Name_Char (C : Character) return Boolean is
        (Is_Alphanumeric (C) or else C = '_');
   begin
      --  The  with Name;  lines at the top: load those files first.
      loop
         Skip_Space;
         exit when I + 4 > S'Last
           or else To_Lower (S (I .. I + 3)) /= "with"
           or else Is_Name_Char (S (I + 4));
         I := I + 4;
         Skip_Space;
         declare
            First : constant Positive := I;
         begin
            while I <= S'Last and then Is_Name_Char (S (I)) loop
               I := I + 1;
            end loop;
            exit when I = First;
            declare
               Unit  : constant String := To_Lower (S (First .. I - 1));
               Found : constant String := Find_Unit (Unit, Path);
            begin
               if not Units.Contains (Unit) then
                  if Found = "" then
                     declare
                        Line : Positive := 1;
                     begin
                        for K in S'First .. First - 1 loop
                           if S (K) = ASCII.LF then
                              Line := Line + 1;
                           end if;
                        end loop;
                        if Brief then
                           Put_Brief (Path, Line, 1, 4 + 1 + Unit'Length,
                                      "I can't find " & Unit & ".aeg, which "
                                      & "this file needs.",
                                      "I looked next to this file.", "");
                           raise Compile_Error;
                        end if;
                        Put_Line (Standard_Error, Path & ":" & Image
                                  (Long_Long_Integer (Line)) & ": I can't "
                                  & "find " & Unit & ".aeg, which this file "
                                  & "needs.");
                        Put_Line (Standard_Error, "   I looked next to "
                                  & "this file"
                                  & (if Ada.Environment_Variables.Exists
                                          ("AEGIS_PATH")
                                     then " and in AEGIS_PATH" else "")
                                  & ".");
                        raise Compile_Error;
                     end;
                  end if;
                  Units.Include (Unit);
                  Add_File (Found);
               end if;
            end;
         end;
         Skip_Space;
         exit when I > S'Last or else S (I) /= ';';
         I := I + 1;
      end loop;
      Regions.Append (Region'(Length (Text) + 1, To_Unbounded_String (Path)));
      Append (Text, S);
   end Add_File;

   procedure Load (Path : String; Prelude : String) is
      First : Positive := Path'First;
   begin
      Name := To_Unbounded_String (Path);
      Text := To_Unbounded_String (Prelude);
      Base := Prelude'Length;
      Regions.Clear;
      Units.Clear;
      Regions.Append (Region'(1, To_Unbounded_String ("the Aegis runtime")));
      --  The main file's own name counts as loaded, so a file it uses
      --  can't bring it in again.
      for I in Path'Range loop
         if Path (I) = '/' then
            First := I + 1;
         end if;
      end loop;
      if Path'Last - 3 >= First then
         Units.Include (To_Lower (Path (First .. Path'Last - 4)));
      end if;
      if not Use_Given and then not Ada.Directories.Exists (Path) then
         raise Ada.IO_Exceptions.Name_Error;
      end if;
      Add_File (Path);
      Main_At := Regions.Last_Element.Start;
   end Load;

   procedure Load_Text (Path : String; Prelude : String; Contents : String) is
   begin
      Given_Text := To_Unbounded_String (Contents);
      Use_Given := True;
      Load (Path, Prelude);
   end Load_Text;

   function Was_Loaded (Unit : String) return Boolean is
     (Units.Contains (Unit));

   function Region_Of (Pos : Positive) return Region is
      R : Region := Regions.First_Element;
   begin
      for X of Regions loop
         exit when X.Start > Pos;
         R := X;
      end loop;
      return R;
   end Region_Of;

   function In_Prelude (Pos : Positive) return Boolean is (Pos <= Base);
   function User_Start return Positive is (Main_At);

   function Place_Name (Pos : Positive) return String is
     (To_String (Region_Of (Pos).Name));

   function Source return String is (To_String (Text));
   function File_Name return String is (To_String (Name));

   function Slice (Pos : Positive; Len : Natural) return String is
   begin
      if Pos > Length (Text) or else Len = 0 then
         return "";
      end if;
      return Ada.Strings.Unbounded.Slice
        (Text, Pos, Natural'Min (Pos + Len - 1, Length (Text)));
   end Slice;

   function Line_Of (Pos : Positive) return Positive is
      Line  : Positive := 1;
      First : constant Positive := Region_Of (Pos).Start;
   begin
      for I in First .. Natural'Min (Pos - 1, Length (Text)) loop
         if Element (Text, I) = ASCII.LF then
            Line := Line + 1;
         end if;
      end loop;
      return Line;
   end Line_Of;

   function Image (V : Long_Long_Integer) return String is
      S : constant String := Long_Long_Integer'Image (V);
   begin
      return (if S (S'First) = ' ' then S (S'First + 1 .. S'Last) else S);
   end Image;

   function Article (Name : String) return String is
   begin
      if Name'Length > 0
        and then To_Upper (Name (Name'First)) in 'A' | 'E' | 'I' | 'O'
      then
         return "an " & Name;
      end if;
      return "a " & Name;
   end Article;

   --  Each line of S, indented under the message.
   procedure Put_Indented (S : String) is
      First : Positive := S'First;
   begin
      if S'Length = 0 then
         return;
      end if;
      for I in S'Range loop
         if S (I) = ASCII.LF then
            Put_Line (Standard_Error, "   " & S (First .. I - 1));
            First := I + 1;
         end if;
      end loop;
      if First <= S'Last then
         Put_Line (Standard_Error, "   " & S (First .. S'Last));
      end if;
   end Put_Indented;

   procedure Error
     (Pos     : Positive;
      Len     : Natural;
      Message : String;
      Explain : String := "";
      Hint    : String := "")
   is
      S : constant String := To_String (Text);
      P : Positive := Pos;
      First, Last : Natural;
   begin
      if S'Length = 0 or else (Pos > S'Last and then S'Last <= Base) then
         if Brief then
            Put_Brief (File_Name, 0, 0, 0, Message, Explain, Hint);
            raise Compile_Error;
         end if;
         Put_Line (Standard_Error, File_Name & ": " & Message);
         Put_Indented (Explain);
         Put_Indented (Hint);
         raise Compile_Error;
      end if;

      if P > S'Last then
         P := S'Last;
      end if;
      First := P;
      while First > S'First and then S (First - 1) /= ASCII.LF loop
         First := First - 1;
      end loop;
      Last := P;
      while Last <= S'Last and then S (Last) /= ASCII.LF loop
         Last := Last + 1;
      end loop;
      Last := Last - 1;

      declare
         Line_No : constant String := Image (Long_Long_Integer (Line_Of (P)));
         Col     : constant String := Image (Long_Long_Integer (P - First + 1));
         Gutter  : constant String (1 .. Line_No'Length) := (others => ' ');
         Marks   : Unbounded_String;
         Width   : Natural := Natural'Max (Len, 1);
      begin
         if Brief then
            Put_Brief (Place_Name (P), Line_Of (P), P - First + 1,
                       Natural'Max (Len, 1), Message, Explain, Hint);
            raise Compile_Error;
         end if;
         Put_Line (Standard_Error,
                   Place_Name (P) & ":" & Line_No & ":" & Col & ": "
                   & Message);
         Put_Line (Standard_Error, " " & Line_No & " | " & S (First .. Last));
         for I in First .. P - 1 loop
            Append (Marks, (if S (I) = ASCII.HT then ASCII.HT else ' '));
         end loop;
         if P <= Last then
            Width := Natural'Min (Width, Last - P + 1);
         else
            Width := 1;
         end if;
         Append (Marks, Width * '^');
         Put_Line (Standard_Error, " " & Gutter & " | " & To_String (Marks));
      end;
      Put_Indented (Explain);
      Put_Indented (Hint);
      raise Compile_Error;
   end Error;

end Aegis.Diag;
