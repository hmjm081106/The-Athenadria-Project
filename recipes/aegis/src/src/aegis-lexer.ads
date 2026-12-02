-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  Turning program text into words and symbols (tokens).
with Ada.Containers.Vectors;
with Ada.Strings.Unbounded; use Ada.Strings.Unbounded;

package Aegis.Lexer is

   type Token_Kind is
     (T_EOF, T_Ident, T_Int, T_String, T_Char,
      --  reserved words, in alphabetical order
      K_Access, K_All, K_And, K_Array, K_Begin, K_Case, K_Constant, K_Else, K_Elsif, K_End,
      K_Exit, K_False, K_For, K_Function, K_If, K_In, K_Is, K_Loop, K_Mod,
      K_New, K_Not, K_Null, K_Of, K_Or, K_Others, K_Out, K_Package, K_Procedure,
      K_Range,
      K_Record, K_Subtype,
      K_Rem, K_Return, K_Reverse, K_Then, K_True, K_Type, K_When, K_While, K_With, K_Xor,
      --  symbols
      T_LParen, T_RParen, T_Comma, T_Semi, T_Colon, T_Assign, T_Eq, T_Neq,
      T_Lt, T_Le, T_Gt, T_Ge, T_Plus, T_Minus, T_Star, T_Slash, T_DotDot,
      T_Amp, T_Bar, T_Arrow, T_Dot, T_Box);

   subtype Keyword is Token_Kind range K_Access .. K_Xor;

   type Token is record
      Kind     : Token_Kind := T_EOF;
      Pos      : Positive := 1;
      Len      : Natural := 0;
      Value    : Long_Long_Integer := 0;  --  T_Int, T_Char (its code)
      Text     : Unbounded_String;        --  T_Ident (lower case), T_String
      Spelling : Unbounded_String;        --  exactly as written
   end record;

   package Token_Vectors is new Ada.Containers.Vectors (Positive, Token);

   function Scan return Token_Vectors.Vector;
   --  The tokens of Diag.Source, ending with T_EOF.

   function Describe (Kind : Token_Kind) return String;
   function Describe (T : Token) return String;
   --  For messages: "a ;", "the word then", "the name Total".

end Aegis.Lexer;
