-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
with Ada.Characters.Handling; use Ada.Characters.Handling;
with Aegis.Diag;

package body Aegis.Lexer is

   --  "K_WHILE" -> "while"
   function Word_Of (K : Token_Kind) return String is
      Img : constant String := To_Lower (Token_Kind'Image (K));
   begin
      return Img (Img'First + 2 .. Img'Last);
   end Word_Of;

   function Describe (Kind : Token_Kind) return String is
   begin
      case Kind is
         when T_EOF    => return "the end of the file";
         when T_Ident  => return "a name";
         when T_Int    => return "a number";
         when T_String => return "some text";
         when T_Char   => return "a character";
         when Keyword  => return "the word " & Word_Of (Kind);
         when T_LParen => return "a (";
         when T_RParen => return "a )";
         when T_Comma  => return "a ,";
         when T_Semi   => return "a ;";
         when T_Colon  => return "a :";
         when T_Assign => return ":=";
         when T_Eq     => return "=";
         when T_Neq    => return "/=";
         when T_Lt     => return "<";
         when T_Le     => return "<=";
         when T_Gt     => return ">";
         when T_Ge     => return ">=";
         when T_Plus   => return "+";
         when T_Minus  => return "-";
         when T_Star   => return "*";
         when T_Slash  => return "/";
         when T_DotDot => return "..";
         when T_Amp    => return "&";
         when T_Bar    => return "|";
         when T_Arrow  => return "=>";
         when T_Dot    => return "a .";
         when T_Box    => return "<>";
      end case;
   end Describe;

   function Describe (T : Token) return String is
   begin
      case T.Kind is
         when T_Ident => return "the name " & To_String (T.Spelling);
         when T_Int   => return "the number " & To_String (T.Spelling);
         when T_Char  => return "the character " & To_String (T.Spelling);
         when others  => return Describe (T.Kind);
      end case;
   end Describe;

   function Scan return Token_Vectors.Vector is
      S      : constant String := Diag.Source;
      I      : Positive := 1;
      Result : Token_Vectors.Vector;

      function Char_At (J : Positive) return Character is
        (if J <= S'Last then S (J) else ASCII.NUL);

      procedure Add (Kind : Token_Kind; Pos : Positive; Len : Natural) is
      begin
         Result.Append
           (Token'(Kind     => Kind,
             Pos      => Pos,
             Len      => Len,
             Value    => 0,
             Text     => Null_Unbounded_String,
             Spelling => To_Unbounded_String (S (Pos .. Pos + Len - 1))));
      end Add;

      procedure Scan_Number (Start : Positive) is
         V : Long_Long_Integer := 0;

         --  Digits of base B (underscores allowed between them).
         procedure Digits_Of (B : Long_Long_Integer) is
            D   : Long_Long_Integer;
            Any : Boolean := False;
         begin
            loop
               declare
                  Ch : constant Character := To_Upper (Char_At (I));
               begin
                  if Ch = '_' and then Any then
                     I := I + 1;
                  else
                     if Ch in '0' .. '9' then
                        D := Character'Pos (Ch) - Character'Pos ('0');
                     elsif Ch in 'A' .. 'F' then
                        D := Character'Pos (Ch) - Character'Pos ('A') + 10;
                     else
                        exit;
                     end if;
                     exit when D >= B;
                     if V > (Long_Long_Integer'Last - D) / B then
                        Diag.Error
                          (Start, I - Start + 1, "This number is too big.",
                           Hint => "The biggest whole number Aegis can hold is "
                                   & "9_223_372_036_854_775_807.");
                     end if;
                     V := V * B + D;
                     Any := True;
                     I := I + 1;
                  end if;
               end;
            end loop;
            if not Any then
               Diag.Error (Start, I - Start + 1,
                           "This number has no digits after its base.",
                           Hint => "For example: 16#FF# or 2#1010#");
            end if;
         end Digits_Of;

      begin
         Digits_Of (10);
         if Char_At (I) = '#' then
            if V not in 2 .. 16 then
               Diag.Error (Start, I - Start,
                           "A number base must be from 2 to 16.",
                           Hint => "For example: 16#FF# or 2#1010#");
            end if;
            declare
               Base : constant Long_Long_Integer := V;
            begin
               I := I + 1;
               V := 0;
               Digits_Of (Base);
            end;
            if Char_At (I) /= '#' then
               Diag.Error (Start, I - Start,
                           "A number with a base ends with #, like 16#FF#.");
            end if;
            I := I + 1;
         end if;
         if Is_Letter (Char_At (I)) or else Char_At (I) = '_' then
            Diag.Error (Start, I - Start + 1,
                        "A number can't run straight into letters.",
                        Hint => "Put a space between them, or start a name "
                                & "with a letter.");
         end if;
         Add (T_Int, Start, I - Start);
         Result (Result.Last_Index).Value := V;
      end Scan_Number;

      procedure Scan_Text (Start : Positive) is
         Content : Unbounded_String;
      begin
         I := I + 1;
         loop
            if I > S'Last or else S (I) = ASCII.LF then
               Diag.Error (Start, 1, "This text has no closing quote.",
                           Hint => "Text goes between double quotes, all on "
                                   & "one line: ""like this""");
            end if;
            if S (I) = '"' then
               if Char_At (I + 1) = '"' then
                  Append (Content, '"');
                  I := I + 2;
               else
                  I := I + 1;
                  exit;
               end if;
            else
               Append (Content, S (I));
               I := I + 1;
            end if;
         end loop;
         Add (T_String, Start, I - Start);
         Result (Result.Last_Index).Text := Content;
      end Scan_Text;

      procedure Scan_Symbol is
         C    : constant Character := S (I);
         Two  : constant String := C & Char_At (I + 1);
         Kind : Token_Kind := T_EOF;
         Len  : Positive := 1;
      begin
         if Two = ":=" then
            Kind := T_Assign; Len := 2;
         elsif Two = "/=" then
            Kind := T_Neq; Len := 2;
         elsif Two = "<=" then
            Kind := T_Le; Len := 2;
         elsif Two = ">=" then
            Kind := T_Ge; Len := 2;
         elsif Two = ".." then
            Kind := T_DotDot; Len := 2;
         elsif Two = "<>" then
            Kind := T_Box; Len := 2;
         elsif Two = "=>" then
            Kind := T_Arrow; Len := 2;
         elsif Two = "==" then
            Diag.Error (I, 2, "Aegis compares with a single =, not ==.",
                        Hint => "For example: if X = 5 then");
         elsif Two = "!=" then
            Diag.Error (I, 2, "Aegis writes ""not equal"" as /=, not !=.",
                        Hint => "For example: if X /= 5 then");
         elsif Two = "&&" then
            Diag.Error (I, 2, "Aegis uses the word and, not &&.");
         elsif Two = "||" then
            Diag.Error (I, 2, "Aegis uses the word or, not ||.");
         else
            case C is
               when '(' => Kind := T_LParen;
               when ')' => Kind := T_RParen;
               when ',' => Kind := T_Comma;
               when ';' => Kind := T_Semi;
               when ':' => Kind := T_Colon;
               when '=' => Kind := T_Eq;
               when '<' => Kind := T_Lt;
               when '>' => Kind := T_Gt;
               when '+' => Kind := T_Plus;
               when '-' => Kind := T_Minus;
               when '*' => Kind := T_Star;
               when '/' => Kind := T_Slash;
               when '{' | '}' =>
                  Diag.Error (I, 1, "Aegis doesn't use curly braces.",
                              Hint => "Blocks start with begin, then or loop, "
                                      & "and finish with end.");
               when '[' | ']' =>
                  Diag.Error (I, 1,
                              "Square brackets aren't part of Aegis yet.");
               when ''' =>
                  Diag.Error (I, 1, "A character goes between single quotes, "
                                    & "like 'A'.",
                              Hint => "For more than one character, use "
                                      & "double quotes: ""Athena""");
               when '!' =>
                  Diag.Error (I, 1, "Aegis uses the word not, not !.");
               when '%' =>
                  Diag.Error (I, 1,
                              "Aegis uses the words mod and rem, not %.");
               when '&' => Kind := T_Amp;
               when '|' => Kind := T_Bar;
               when '.' => Kind := T_Dot;
               when others =>
                  Diag.Error (I, 1, "I don't understand the character "
                                    & C & " here.");
            end case;
         end if;
         Add (Kind, I, Len);
         I := I + Len;
      end Scan_Symbol;

   begin
      while I <= S'Last loop
         declare
            C     : constant Character := S (I);
            Start : constant Positive := I;
         begin
            if C in ' ' | ASCII.HT | ASCII.LF | ASCII.CR then
               I := I + 1;

            elsif C = '-' and then Char_At (I + 1) = '-' then
               --  a comment, to the end of the line
               while I <= S'Last and then S (I) /= ASCII.LF loop
                  I := I + 1;
               end loop;

            elsif Is_Letter (C) then
               while Is_Alphanumeric (Char_At (I)) or else Char_At (I) = '_' loop
                  I := I + 1;
               end loop;
               declare
                  Word : constant String := To_Lower (S (Start .. I - 1));
                  Kind : Token_Kind := T_Ident;
               begin
                  for K in Keyword loop
                     if Word_Of (K) = Word then
                        Kind := K;
                     end if;
                  end loop;
                  Add (Kind, Start, I - Start);
                  Result (Result.Last_Index).Text :=
                    To_Unbounded_String (Word);
               end;

            elsif Is_Digit (C) then
               Scan_Number (Start);

            elsif C = '"' then
               Scan_Text (Start);

            elsif C = ''' and then Char_At (I + 2) = '''
              and then Char_At (I + 1) /= ASCII.LF
            then
               Add (T_Char, Start, 3);
               Result (Result.Last_Index).Value := Character'Pos (S (I + 1));
               I := I + 3;

            else
               Scan_Symbol;
            end if;
         end;
      end loop;
      Add (T_EOF, S'Last + 1, 0);
      return Result;
   end Scan;

end Aegis.Lexer;
