-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  The program text, and how problems in it are explained to the user.
package Aegis.Diag is

   Compile_Error : exception;
   --  Raised after a problem has been explained.

   Brief : Boolean := False;
   --  For editors (aegis check --brief): a problem is one line on standard
   --  output, its parts separated by tabs:
   --    problem  FILE  LINE  COLUMN  LENGTH  MESSAGE  EXPLANATION  HINT
   --  (tabs and line ends inside the parts become spaces).

   procedure Load_Text (Path : String; Prelude : String; Contents : String);
   --  As Load, but the main file's text is Contents (what an editor has,
   --  perhaps not saved yet); its  with  files are still found next to Path.

   procedure Load (Path : String; Prelude : String);
   --  Read a source file (Ada.IO_Exceptions.Name_Error if it is missing).
   --  The program text is Prelude (Aegis's own runtime, written in Aegis),
   --  then every file named by a  with Name;  at the top of a file (each
   --  once, the files it needs before it), then the file itself.
   --  Positions and line numbers in messages are counted within whichever
   --  file they fall in.

   function Was_Loaded (Unit : String) return Boolean;
   --  Whether  with Unit;  brought in a file (Unit in lower case).

   function Source return String;
   function File_Name return String;
   function In_Prelude (Pos : Positive) return Boolean;
   function Place_Name (Pos : Positive) return String;
   --  The file name, or "the Aegis runtime" for a position in the prelude.
   function User_Start return Positive;
   --  Where the user's own file begins.
   function Slice (Pos : Positive; Len : Natural) return String;
   --  The source text at Pos, Len characters long.
   function Line_Of (Pos : Positive) return Positive;

   procedure Error
     (Pos     : Positive;
      Len     : Natural;
      Message : String;
      Explain : String := "";
      Hint    : String := "")
   with No_Return;
   --  Show the problem: the message, the line it is on with the spot
   --  underlined, then the explanation and the hint. Raises Compile_Error.

   function Article (Name : String) return String;
   --  "an Integer", "a U8".

   function Image (V : Long_Long_Integer) return String;
   --  A number with no leading space.

end Aegis.Diag;
