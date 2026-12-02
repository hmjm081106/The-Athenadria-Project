-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
with Aegis.Diag;

package body Aegis.Syntax is

   LF : constant Character := ASCII.LF;

   Toks : Token_Vectors.Vector;
   Cur  : Positive := 1;

   --  The package being parsed ("" outside every package), and whether
   --  the declarations being parsed are its own (not a subprogram's).
   Cur_Pkg  : Unbounded_String;
   At_Top   : Boolean := True;

   --  A name declared in the package being parsed: "cat.main".
   function Qualified (Name : Unbounded_String) return Unbounded_String is
     (if Cur_Pkg = Null_Unbounded_String or else not At_Top then Name
      else Cur_Pkg & "." & Name);

   function Peek return Token is (Toks (Cur));
   function Kind_At (Ahead : Natural) return Token_Kind is
     (if Cur + Ahead <= Toks.Last_Index then Toks (Cur + Ahead).Kind
      else T_EOF);
   function Prev return Token is (Toks (Positive'Max (1, Cur - 1)));
   function End_Of (T : Token) return Positive is (T.Pos + T.Len);
   function Line (Pos : Positive) return String is
     (Diag.Image (Long_Long_Integer (Diag.Line_Of (Pos))));

   procedure Advance is
   begin
      if Cur < Toks.Last_Index then
         Cur := Cur + 1;
      end if;
   end Advance;

   procedure Fail_Expected (What : String) with No_Return;
   procedure Fail_Expected (What : String) is
      T : constant Token := Peek;
   begin
      Diag.Error (T.Pos, T.Len, "I expected " & What & " here, but found "
                                & Describe (T) & ".");
   end Fail_Expected;

   procedure Expect (K : Token_Kind; What : String := "") is
   begin
      if Peek.Kind = K then
         Advance;
         return;
      end if;
      --  A missing ; at the end of a line is the commonest slip: point at
      --  the end of that line rather than at the next one.
      if K = T_Semi and then Cur > 1
        and then Diag.Line_Of (Peek.Pos) > Diag.Line_Of (End_Of (Prev))
      then
         Diag.Error (End_Of (Prev), 1, "This line needs a ; at the end.",
                     Hint => "In Aegis, every statement and declaration "
                             & "ends with a ;");
      end if;
      Fail_Expected (if What = "" then Describe (K) else What);
   end Expect;

   function Expect_Ident (What : String) return Token is
      T : constant Token := Peek;
   begin
      if T.Kind = T_Ident then
         Advance;
         return T;
      end if;
      if T.Kind in Keyword then
         Diag.Error (T.Pos, T.Len,
                     To_String (T.Spelling) & " is a reserved word in Aegis, "
                     & "so it can't be used as a name here.",
                     Hint => "I expected " & What & ".");
      end if;
      Fail_Expected (What);
   end Expect_Ident;

   --  "the word while" -> "while"
   function Word (K : Token_Kind) return String is
      D : constant String := Describe (K);
   begin
      return D (D'First + 9 .. D'Last);
   end Word;

   --  Expressions -------------------------------------------------------

   function Parse_Expr return Expr;
   function Parse_Simple return Expr;
   function Make_Binary (Op : Token; L, R : Expr) return Expr;

   --  .Field and (Index) after a name: Info.Size, Entries (3).Name,
   --  Info.Parts (2).
   function Postfix (Start : Expr) return Expr is
      E : Expr := Start;
   begin
      loop
         if Peek.Kind = T_Dot and then Kind_At (1) = K_All then
            --  P.all: what the access value P points at.
            Advance;
            Advance;
            declare
               D : constant Expr := new Expr_Node (E_Deref);
            begin
               D.Pointer := E;
               D.Pos := E.Pos;
               D.Len := End_Of (Prev) - E.Pos;
               E := D;
            end;
         elsif Peek.Kind = T_Dot then
            Advance;
            declare
               F : constant Token := Expect_Ident ("the name of a field "
                                                   & "after the .");
               S : constant Expr := new Expr_Node (E_Select);
            begin
               S.Prefix := E;
               S.Field := F.Text;
               S.Field_Spelling := F.Spelling;
               S.Field_Pos := F.Pos;
               S.Field_Len := F.Len;
               S.Pos := E.Pos;
               S.Len := End_Of (F) - E.Pos;
               E := S;
            end;
         elsif Peek.Kind = T_LParen and then E.Kind in E_Select | E_Index | E_Call then
            Advance;
            declare
               X : constant Expr := new Expr_Node (E_Index);
            begin
               X.Base_Of := E;
               X.Position := Parse_Expr;
               if Peek.Kind = T_DotDot then
                  declare
                     Op : constant Token := Peek;
                     R  : Expr;
                  begin
                     Advance;
                     R := Parse_Expr;
                     X.Position := Make_Binary (Op, X.Position, R);
                  end;
               end if;
               Expect (T_RParen, "a ) after the position");
               X.Pos := E.Pos;
               X.Len := End_Of (Prev) - E.Pos;
               E := X;
            end;
         else
            return E;
         end if;
      end loop;
   end Postfix;

   function Parse_Primary return Expr is
      T : constant Token := Peek;
   begin
      case T.Kind is
         when T_Int =>
            Advance;
            return new Expr_Node'(Kind => E_Int, Pos => T.Pos, Len => T.Len,
                                  Typ => No_Type, Temp => 0, Desc => 0, Value => T.Value);
         when T_Char =>
            Advance;
            return new Expr_Node'(Kind => E_Char, Pos => T.Pos, Len => T.Len,
                                  Typ => No_Type, Temp => 0, Desc => 0, Char_Value => T.Value);
         when K_True | K_False =>
            Advance;
            return new Expr_Node'(Kind => E_Bool, Pos => T.Pos,
                                  Len => T.Len, Typ => No_Type, Temp => 0, Desc => 0,
                                  Truth => T.Kind = K_True);
         when T_String =>
            Advance;
            return new Expr_Node'(Kind => E_String, Pos => T.Pos,
                                  Len => T.Len, Typ => No_Type, Temp => 0, Desc => 0,
                                  Text => T.Text);
         when T_Ident =>
            Advance;
            if Peek.Kind = T_LParen then
               declare
                  E : constant Expr := new Expr_Node (E_Call);
               begin
                  E.Pos := T.Pos;
                  E.Callee := T.Text;
                  E.Callee_Spelling := T.Spelling;
                  Advance;
                  if Peek.Kind /= T_RParen then
                     loop
                        declare
                           Arg : Expr := Parse_Expr;
                        begin
                           if Peek.Kind = T_DotDot then
                              declare
                                 Op : constant Token := Peek;
                                 R  : Expr;
                              begin
                                 Advance;
                                 R := Parse_Expr;
                                 Arg := Make_Binary (Op, Arg, R);
                              end;
                           end if;
                           E.Args.Append (Arg);
                        end;
                        exit when Peek.Kind /= T_Comma;
                        Advance;
                     end loop;
                  end if;
                  Expect (T_RParen, "a ) to close the brackets");
                  E.Len := End_Of (Prev) - T.Pos;
                  return Postfix (E);
               end;
            end if;
            declare
               E : constant Expr := new Expr_Node (E_Name);
            begin
               E.Pos := T.Pos;
               E.Len := T.Len;
               E.Name := T.Text;
               E.Spelling := T.Spelling;
               return Postfix (E);
            end;
         when T_LParen =>
            Advance;
            declare
               E : constant Expr := Parse_Expr;
            begin
               Expect (T_RParen, "a ) to close the brackets");
               return E;
            end;
         when K_Null =>
            Advance;
            return new Expr_Node'(Kind => E_Null, Pos => T.Pos, Len => T.Len,
                                  Typ => No_Type, Temp => 0, Desc => 0);
         when K_New =>
            --  new Node  /  new Bytes (0 .. N - 1)
            Advance;
            declare
               N : constant Token := Expect_Ident ("the type to make, as in: "
                                                   & "new Node");
               E : constant Expr := new Expr_Node (E_New);
            begin
               E.Pos := T.Pos;
               E.New_Name := N.Text;
               E.New_Spelling := N.Spelling;
               if Peek.Kind = T_LParen then
                  Advance;
                  E.New_Low := Parse_Simple;
                  Expect (T_DotDot, "the two dots of its positions, as in: "
                                    & "new Bytes (0 .. 99)");
                  E.New_High := Parse_Simple;
                  Expect (T_RParen, "a ) after the positions");
               end if;
               E.Len := End_Of (Prev) - T.Pos;
               return Postfix (E);
            end;
         when T_Minus =>
            Diag.Error (T.Pos, T.Len, "A negative number here needs "
                                      & "brackets around it.",
                        Hint => "For example: 7 mod (-2)  or  X * (-1)");
         when others =>
            Fail_Expected
              ("a value (a number, a name, True, False or some text)");
      end case;
   end Parse_Primary;

   function Make_Binary (Op : Token; L, R : Expr) return Expr is
      E : constant Expr := new Expr_Node (E_Binary);
   begin
      E.B_Op := Op.Kind;
      E.Op_Pos := Op.Pos;
      E.Op_Len := Op.Len;
      E.Left := L;
      E.Right := R;
      E.Pos := L.Pos;
      E.Len := R.Pos + R.Len - L.Pos;
      return E;
   end Make_Binary;

   function Parse_Factor return Expr is
      T : constant Token := Peek;
   begin
      if T.Kind = K_Not then
         Advance;
         declare
            Operand : constant Expr := Parse_Factor;
            E       : constant Expr := new Expr_Node (E_Unary);
         begin
            E.U_Op := K_Not;
            E.Operand := Operand;
            E.Pos := T.Pos;
            E.Len := Operand.Pos + Operand.Len - T.Pos;
            return E;
         end;
      end if;
      return Parse_Primary;
   end Parse_Factor;

   function Parse_Term return Expr is
      L : Expr := Parse_Factor;
   begin
      while Peek.Kind in T_Star | T_Slash | K_Mod | K_Rem loop
         declare
            Op : constant Token := Peek;
            R  : Expr;
         begin
            Advance;
            R := Parse_Factor;
            L := Make_Binary (Op, L, R);
         end;
      end loop;
      return L;
   end Parse_Term;

   function Parse_Simple return Expr is
      L : Expr;
   begin
      if Peek.Kind = T_Minus then
         declare
            T       : constant Token := Peek;
            Operand : Expr;
            E       : constant Expr := new Expr_Node (E_Unary);
         begin
            Advance;
            Operand := Parse_Term;
            E.U_Op := T_Minus;
            E.Operand := Operand;
            E.Pos := T.Pos;
            E.Len := Operand.Pos + Operand.Len - T.Pos;
            L := E;
         end;
      else
         L := Parse_Term;
      end if;
      while Peek.Kind in T_Plus | T_Minus | T_Amp loop
         declare
            Op : constant Token := Peek;
            R  : Expr;
         begin
            Advance;
            R := Parse_Term;
            L := Make_Binary (Op, L, R);
         end;
      end loop;
      return L;
   end Parse_Simple;

   --  A value or a range (1 .. 5), for case choices and in.
   function Parse_Choice return Expr is
      V : constant Expr := Parse_Simple;
   begin
      if Peek.Kind = T_DotDot then
         declare
            Op : constant Token := Peek;
            R  : Expr;
         begin
            Advance;
            R := Parse_Simple;
            return Make_Binary (Op, V, R);
         end;
      end if;
      return V;
   end Parse_Choice;

   function Parse_Relation return Expr is
      L : constant Expr := Parse_Simple;
   begin
      if Peek.Kind = K_In
        or else (Peek.Kind = K_Not and then Kind_At (1) = K_In)
      then
         declare
            E : constant Expr := new Expr_Node (E_In);
         begin
            E.Subject := L;
            E.Negated := Peek.Kind = K_Not;
            if E.Negated then
               Advance;
            end if;
            Advance;
            loop
               E.Choices.Append (Parse_Choice);
               exit when Peek.Kind /= T_Bar;
               Advance;
            end loop;
            E.Pos := L.Pos;
            E.Len := End_Of (Prev) - L.Pos;
            return E;
         end;
      end if;
      if Peek.Kind in T_Eq | T_Neq | T_Lt | T_Le | T_Gt | T_Ge then
         declare
            Op : constant Token := Peek;
            R  : Expr;
         begin
            Advance;
            R := Parse_Simple;
            if Peek.Kind in T_Eq | T_Neq | T_Lt | T_Le | T_Gt | T_Ge then
               Diag.Error (Peek.Pos, Peek.Len, "Compare one pair at a time.",
                           Hint => "Join comparisons with and, for example: "
                                   & "A < B and B < C");
            end if;
            return Make_Binary (Op, L, R);
         end;
      end if;
      return L;
   end Parse_Relation;

   function Parse_Expr return Expr is
      L     : Expr := Parse_Relation;
      First : Token_Kind := T_EOF;
   begin
      while Peek.Kind in K_And | K_Or | K_Xor loop
         declare
            Op : constant Token := Peek;
            R  : Expr;
         begin
            if First = T_EOF then
               First := Op.Kind;
            elsif First /= Op.Kind then
               Diag.Error (Op.Pos, Op.Len, "Mixing and, or and xor is "
                           & "confusing.",
                           Hint => "Add brackets to show which comes first, "
                                   & "for example: A and (B or C)");
            end if;
            Advance;
            --  Ada's "and then" / "or else" mean the same here: Aegis
            --  always stops as soon as the answer is known.
            if Op.Kind = K_And and then Peek.Kind = K_Then then
               Advance;
            elsif Op.Kind = K_Or and then Peek.Kind = K_Else then
               Advance;
            end if;
            R := Parse_Relation;
            L := Make_Binary (Op, L, R);
         end;
      end loop;
      return L;
   end Parse_Expr;

   --  Statements --------------------------------------------------------

   function Parse_Statements return Stmt_Vectors.Vector;

   function New_Stmt (K : Stmt_Kind; T : Token) return Stmt is
      S : constant Stmt := new Stmt_Node (K);
   begin
      S.Pos := T.Pos;
      S.Len := T.Len;
      return S;
   end New_Stmt;

   --  end if; / end loop;  (Opened is the token that began the block)
   procedure Expect_End (K : Token_Kind; Opened : Token) is
   begin
      if Peek.Kind = T_EOF then
         Diag.Error (Opened.Pos, Opened.Len,
                     "This " & Word (Opened.Kind) & " never ends.",
                     Hint => "Finish it with: end " & Word (K) & ";");
      end if;
      Expect (K_End);
      if Peek.Kind /= K then
         Diag.Error (Prev.Pos, Prev.Len,
                     "This end should say: end " & Word (K) & ";",
                     Explain => "It finishes the " & Word (Opened.Kind)
                                & " on line " & Line (Opened.Pos) & ".");
      end if;
      Advance;
      Expect (T_Semi);
   end Expect_End;

   function Parse_Statement return Stmt is
      T : constant Token := Peek;
   begin
      case T.Kind is
         when K_Null =>
            Advance;
            Expect (T_Semi);
            return New_Stmt (S_Null, T);

         when K_If =>
            declare
               S : constant Stmt := New_Stmt (S_If, T);
            begin
               Advance;
               S.Conds.Append (Parse_Expr);
               Expect (K_Then, "the word then (after the condition)");
               S.Branches.Append (Parse_Statements);
               loop
                  if Peek.Kind = K_Elsif then
                     Advance;
                     S.Conds.Append (Parse_Expr);
                     Expect (K_Then, "the word then (after the condition)");
                     S.Branches.Append (Parse_Statements);
                  elsif Peek.Kind = K_Else then
                     Advance;
                     --  else if on one line is a slip for elsif; an if
                     --  on the next line is a real if inside the else.
                     if Peek.Kind = K_If
                       and then Diag.Line_Of (Peek.Pos) = Diag.Line_Of (Prev.Pos)
                     then
                        Diag.Error (Prev.Pos, End_Of (Peek) - Prev.Pos,
                                    "Aegis writes else if as one word: elsif.",
                                    Hint => "For example: elsif X > 10 then");
                     end if;
                     S.Else_Part := Parse_Statements;
                     exit;
                  else
                     exit;
                  end if;
               end loop;
               Expect_End (K_If, T);
               return S;
            end;

         when K_While | K_Loop =>
            declare
               S : constant Stmt := New_Stmt (S_While, T);
            begin
               Advance;
               if T.Kind = K_While then
                  S.While_Cond := Parse_Expr;
                  Expect (K_Loop, "the word loop (after the condition)");
               end if;
               S.While_Body := Parse_Statements;
               Expect_End (K_Loop, T);
               return S;
            end;

         when K_For =>
            declare
               S : constant Stmt := New_Stmt (S_For, T);
               V : Token;
            begin
               Advance;
               V := Expect_Ident ("the name of the loop counter");
               S.Var := V.Text;
               S.Var_Spelling := V.Spelling;
               S.Var_Pos := V.Pos;
               S.Var_Len := V.Len;
               Expect (K_In, "the word in, as in: for I in 1 .. 10 loop");
               if Peek.Kind = K_Reverse then
                  S.Backward := True;
                  Advance;
               end if;
               S.Low := Parse_Expr;
               Expect (T_DotDot, "the two dots of a range, as in: 1 .. 10");
               S.High := Parse_Expr;
               Expect (K_Loop, "the word loop");
               S.For_Body := Parse_Statements;
               Expect_End (K_Loop, T);
               return S;
            end;

         when K_Case =>
            declare
               S : constant Stmt := New_Stmt (S_Case, T);
            begin
               Advance;
               S.Selector := Parse_Expr;
               Expect (K_Is, "the word is, as in: case X is");
               if Peek.Kind /= K_When then
                  Fail_Expected ("the word when, as in: when 1 => ...");
               end if;
               while Peek.Kind = K_When loop
                  declare
                     W : constant Token := Peek;
                  begin
                     Advance;
                     if Peek.Kind = K_Others then
                        if S.Has_Others then
                           Diag.Error (Peek.Pos, Peek.Len, "This case already "
                                       & "has a when others.");
                        end if;
                        Advance;
                        Expect (T_Arrow, "=> after when others");
                        S.Has_Others := True;
                        S.Others_Part := Parse_Statements;
                        if Peek.Kind = K_When then
                           Diag.Error (W.Pos, W.Len, "when others must come "
                                       & "last in a case.",
                                       Explain => "It catches every value the "
                                                  & "choices before it don't, "
                                                  & "so nothing can follow "
                                                  & "it.");
                        end if;
                     else
                        declare
                           L : Expr_Vectors.Vector;
                        begin
                           loop
                              L.Append (Parse_Choice);
                              exit when Peek.Kind /= T_Bar;
                              Advance;
                           end loop;
                           if Peek.Kind = T_Comma then
                              Diag.Error (Peek.Pos, Peek.Len,
                                          "Choices in a case are joined "
                                          & "with |, not a comma.",
                                          Hint => "For example: when 'a' | "
                                                  & "'e' | 'i' =>");
                           end if;
                           Expect (T_Arrow, "=> after the choices, as in: "
                                            & "when 1 | 2 => ...");
                           S.Choices.Append (L);
                           S.Alts.Append (Parse_Statements);
                        end;
                     end if;
                  end;
               end loop;
               Expect_End (K_Case, T);
               return S;
            end;

         when K_Return =>
            declare
               S : constant Stmt := New_Stmt (S_Return, T);
            begin
               Advance;
               if Peek.Kind /= T_Semi then
                  S.Result := Parse_Expr;
               end if;
               Expect (T_Semi);
               return S;
            end;

         when K_Exit =>
            declare
               S : constant Stmt := New_Stmt (S_Exit, T);
            begin
               Advance;
               if Peek.Kind = K_When then
                  Advance;
                  S.Exit_Cond := Parse_Expr;
               end if;
               Expect (T_Semi);
               return S;
            end;

         when T_Ident =>
            if To_String (T.Text) in "print" | "put" | "print_error"
                                     | "put_error"
            then
               declare
                  S    : constant Stmt := New_Stmt (S_Print, T);
                  Name : constant String := To_String (T.Text);
               begin
                  S.Newline := Name in "print" | "print_error";
                  S.To_Error := Name in "print_error" | "put_error";
                  Advance;
                  if Peek.Kind = T_LParen then
                     Advance;
                     if Peek.Kind /= T_RParen then
                        loop
                           S.Items.Append (Parse_Expr);
                           exit when Peek.Kind /= T_Comma;
                           Advance;
                        end loop;
                     end if;
                     Expect (T_RParen, "a ) to close the brackets");
                  end if;
                  Expect (T_Semi);
                  return S;
               end;
            end if;

            case Kind_At (1) is
               when T_Assign =>
                  declare
                     S : constant Stmt := New_Stmt (S_Assign, T);
                  begin
                     Advance;
                     Advance;
                     S.Target := T.Text;
                     S.Target_Spelling := T.Spelling;
                     S.Value := Parse_Expr;
                     Expect (T_Semi);
                     return S;
                  end;

               when T_Eq =>
                  Diag.Error (Toks (Cur + 1).Pos, 1,
                              "To give " & To_String (T.Spelling)
                              & " a new value, use := (not =).",
                              Hint => "= only compares two values, as in: "
                                      & "if X = 5 then");

               when T_Plus | T_Minus | T_Star | T_Slash =>
                  if Kind_At (2) = T_Eq then
                     declare
                        Op : constant String := Describe (Kind_At (1));
                        N  : constant String := To_String (T.Spelling);
                     begin
                        Diag.Error (Toks (Cur + 1).Pos, 2,
                                    "Aegis has no " & Op & "=.",
                                    Hint => "Write it out in full: " & N
                                            & " := " & N & " " & Op
                                            & " ...;");
                     end;
                  end if;
                  Advance;
                  Fail_Expected (":= (to change " & To_String (T.Spelling)
                                 & ") or ( (to call it)");

               when T_LParen | T_Semi | T_Dot =>
                  declare
                     S : constant Stmt := New_Stmt (S_Call, T);
                     E : Expr := Parse_Primary;
                  begin
                     if E.Kind = E_Name then
                        declare
                           C : constant Expr := new Expr_Node (E_Call);
                        begin
                           C.Pos := E.Pos;
                           C.Len := E.Len;
                           C.Callee := E.Name;
                           C.Callee_Spelling := E.Spelling;
                           E := C;
                        end;
                     end if;
                     if Peek.Kind = T_Assign then
                        --  Buffer (I) := V;  Info.Size := V;  changes one
                        --  part of a variable.
                        declare
                           A : constant Stmt := New_Stmt (S_Assign, T);
                        begin
                           if E.Kind = E_Call
                             and then Natural (E.Args.Length) /= 1
                           then
                              Diag.Error (E.Pos, E.Len, "Only one element "
                                          & "can be changed at a time, like: "
                                          & To_String (T.Spelling)
                                          & " (3) := 0;");
                           end if;
                           Advance;
                           A.Target := T.Text;
                           A.Target_Spelling := T.Spelling;
                           A.Path := E;
                           A.Len := E.Len;
                           A.Value := Parse_Expr;
                           Expect (T_Semi);
                           return A;
                        end;
                     elsif Peek.Kind = T_Eq then
                        Diag.Error (Peek.Pos, 1,
                                    "To give it a new value, use := (not =).");
                     end if;
                     if E.Kind /= E_Call then
                        Fail_Expected (":= (to change " & Diag.Slice (E.Pos,
                                       E.Len) & ")");
                     end if;
                     S.Call := E;
                     S.Len := E.Len;
                     Expect (T_Semi);
                     return S;
                  end;

               when others =>
                  Advance;
                  Fail_Expected (":= (to change " & To_String (T.Spelling)
                                 & ") or ( (to call it)");
            end case;

         when others =>
            Fail_Expected ("a statement");
      end case;
   end Parse_Statement;

   function Parse_Statements return Stmt_Vectors.Vector is
      L : Stmt_Vectors.Vector;
   begin
      while Peek.Kind not in K_End | K_Elsif | K_Else | K_When | T_EOF loop
         L.Append (Parse_Statement);
      end loop;
      return L;
   end Parse_Statements;

   --  Declarations ------------------------------------------------------

   procedure Parse_Decls (D : in out Decl_Vectors.Vector) is
   begin
      while Peek.Kind = T_Ident loop
         if Kind_At (1) in T_Assign | T_LParen | T_Semi then
            Diag.Error (Peek.Pos, Peek.Len, "Statements go after begin.",
                        Explain => "Between is and begin, Aegis expects "
                                   & "declarations, like:" & LF
                                   & "   Total : Integer := 0;");
         end if;
         declare
            Names : Token_Vectors.Vector;
            Const : Boolean := False;
            Ty    : Token;
            Init  : Expr;
         begin
            loop
               Names.Append (Expect_Ident ("a name"));
               exit when Peek.Kind /= T_Comma;
               Advance;
            end loop;
            Expect (T_Colon, "a : and then a type, as in: Total : Integer;");
            if Peek.Kind = K_Constant then
               Const := True;
               Advance;
            end if;
            Ty := Expect_Ident ("a type name, like Integer");
            if Peek.Kind = T_Assign then
               Advance;
               Init := Parse_Expr;
            elsif Peek.Kind = T_Eq then
               Diag.Error (Peek.Pos, Peek.Len,
                           "A starting value is given with := (not =).",
                           Hint => "For example: Total : Integer := 0;");
            end if;
            if Const and then Init = null then
               Diag.Error (Names.First_Element.Pos, Names.First_Element.Len,
                           "A constant needs its value straight away.",
                           Hint => "For example: "
                             & To_String (Names.First_Element.Spelling)
                             & " : constant " & To_String (Ty.Spelling)
                             & " := 10;");
            end if;
            Expect (T_Semi);
            for N of Names loop
               D.Append (Var_Decl'(Name          => Qualified (N.Text),
                          Spelling      => N.Spelling,
                          Type_Name     => Ty.Text,
                          Type_Spelling => Ty.Spelling,
                          Pos           => N.Pos,
                          Len           => N.Len,
                          Type_Pos      => Ty.Pos,
                          Type_Len      => Ty.Len,
                          Is_Constant   => Const,
                          By_Ref        => False,
                          Pkg           => Cur_Pkg,
                          Init          => Init,
                          Sym           => No_Sym));
            end loop;
         end;
      end loop;
   end Parse_Decls;

   function Parse_Sub return Subprogram is
      Start : constant Token := Peek;
      What  : constant String :=
        (if Start.Kind = K_Function then "function" else "procedure");
      S     : Subprogram;
      N     : Token;
   begin
      S.Is_Function := Start.Kind = K_Function;
      Advance;
      N := Expect_Ident ("the name of the " & What);
      S.Name := Qualified (N.Text);
      S.Pkg := Cur_Pkg;
      S.Spelling := N.Spelling;
      S.Pos := N.Pos;
      S.Len := N.Len;

      if Peek.Kind = T_LParen then
         Advance;
         if Peek.Kind = T_RParen then
            Advance;
         else
            loop
               declare
                  Names : Token_Vectors.Vector;
                  Ty    : Token;
                  Ref   : Boolean := False;
               begin
                  loop
                     Names.Append
                       (Expect_Ident ("the name of a value passed in"));
                     exit when Peek.Kind /= T_Comma;
                     Advance;
                  end loop;
                  Expect (T_Colon,
                          "a : and then a type, as in: (Count : Integer)");
                  --  in (the usual: it can't be changed) or in out (the
                  --  caller's own variable, which can be).
                  if Peek.Kind = K_In then
                     Advance;
                  end if;
                  if Peek.Kind = K_Out then
                     Ref := True;
                     Advance;
                  end if;
                  Ty := Expect_Ident ("a type name, like Integer");
                  for P of Names loop
                     S.Params.Append
                       (Var_Decl'(Name          => P.Text,
                         Spelling      => P.Spelling,
                         Type_Name     => Ty.Text,
                         Type_Spelling => Ty.Spelling,
                         Pos           => P.Pos,
                         Len           => P.Len,
                         Type_Pos      => Ty.Pos,
                         Type_Len      => Ty.Len,
                         Is_Constant   => not Ref,
                         By_Ref        => Ref,
                         Pkg           => Null_Unbounded_String,
                         Init          => null,
                         Sym           => No_Sym));
                  end loop;
               end;
               exit when Peek.Kind not in T_Semi | T_Comma;
               Advance;
            end loop;
            Expect (T_RParen, "a ) to close the list of values");
         end if;
      end if;

      if S.Is_Function then
         Expect (K_Return, "the word return and the type the function "
                           & "gives back, as in: return Integer");
         declare
            R : constant Token := Expect_Ident ("a type name, like Integer");
         begin
            S.Return_Name := R.Text;
            S.Return_Spelling := R.Spelling;
            S.Return_Pos := R.Pos;
            S.Return_Len := R.Len;
         end;
      elsif Peek.Kind = K_Return then
         Diag.Error (Peek.Pos, Peek.Len,
                     "A procedure doesn't give back a value.",
                     Hint => "To give one back, make it a function: function "
                             & To_String (S.Spelling)
                             & " ... return Integer is");
      end if;

      Expect (K_Is, "the word is");
      At_Top := False;
      Parse_Decls (S.Decls);
      At_Top := True;
      Expect (K_Begin, "the word begin (or a declaration, like X : Integer;)");
      S.Code := Parse_Statements;
      if Peek.Kind = T_EOF then
         Diag.Error (N.Pos, N.Len,
                     "The " & What & " " & To_String (S.Spelling)
                     & " never ends.",
                     Hint => "Finish it with: end " & To_String (S.Spelling)
                             & ";");
      end if;
      S.End_Pos := Peek.Pos;
      Expect (K_End);
      if Peek.Kind = T_Ident then
         if Peek.Text /= N.Text then
            Diag.Error (Peek.Pos, Peek.Len,
                        "This end says " & To_String (Peek.Spelling)
                        & ", but the " & What & " is called "
                        & To_String (S.Spelling) & ".");
         end if;
         Advance;
      end if;
      Expect (T_Semi);
      return S;
   end Parse_Sub;

   function Parse_Static return Long_Long_Integer is
      Neg : Boolean := False;
   begin
      if Peek.Kind = T_Minus then
         Neg := True;
         Advance;
      end if;
      if Peek.Kind /= T_Int then
         Fail_Expected ("a whole number");
      end if;
      Advance;
      return (if Neg then -Prev.Value else Prev.Value);
   end Parse_Static;

   function Parse_Type return Type_Decl is
      D      : Type_Decl;
      N      : Token;
      Lo_Pos : Positive;
      Sub    : constant Boolean := Peek.Kind = K_Subtype;
   begin
      Advance;
      N := Expect_Ident ("the name of the new type");
      D.Name := Qualified (N.Text);
      D.Pkg := Cur_Pkg;
      D.Spelling := N.Spelling;
      D.Pos := N.Pos;
      D.Len := N.Len;
      Expect (K_Is, "the word is");
      if Sub then
         --  subtype Block is Bytes (0 .. 4095);
         D.Is_Subtype := True;
         declare
            P : constant Token := Expect_Ident ("the type it is part of, as "
                                                & "in: Bytes (0 .. 4095)");
         begin
            D.Parent_Name := P.Text;
            D.Parent_Spelling := P.Spelling;
            D.Parent_Pos := P.Pos;
            D.Parent_Len := P.Len;
         end;
         Expect (T_LParen, "a ( and then the positions, as in: "
                           & "Bytes (0 .. 4095)");
         Lo_Pos := Peek.Pos;
         D.Low := Parse_Static;
         Expect (T_DotDot, "the two dots of a range, as in: 0 .. 4095");
         D.High := Parse_Static;
         D.Range_Pos := Lo_Pos;
         D.Range_Len := End_Of (Prev) - Lo_Pos;
         Expect (T_RParen, "a ) after the positions");
         Expect (T_Semi);
         return D;
      end if;
      if Peek.Kind = K_Record then
         --  type Info is record  Size : Integer;  ...  end record;
         Advance;
         D.Is_Record := True;
         At_Top := False;
         Parse_Decls (D.Fields);
         At_Top := True;
         for F of D.Fields loop
            if F.Init /= null or else F.Is_Constant then
               Diag.Error (F.Pos, F.Len, "A field of a record can't have a "
                           & "starting value or be constant yet.");
            end if;
         end loop;
         if D.Fields.Is_Empty then
            Fail_Expected ("a field, like: Size : Integer;");
         end if;
         Expect (K_End, "end record; (or another field)");
         Expect (K_Record, "the word record, as in: end record;");
         Expect (T_Semi);
         return D;
      elsif Peek.Kind = T_LParen then
         --  type Kind is (Regular, Directory, Link);
         Advance;
         D.Is_Enum := True;
         loop
            declare
               L : Token := Expect_Ident ("a name for one of the values");
            begin
               L.Text := Qualified (L.Text);
               D.Literals.Append (L);
            end;
            exit when Peek.Kind /= T_Comma;
            Advance;
         end loop;
         Expect (T_RParen, "a ) after the values");
         Expect (T_Semi);
         return D;
      end if;
      if Peek.Kind = K_Access then
         --  type Node_Ptr is access Node;
         Advance;
         D.Is_Access := True;
         declare
            P : constant Token := Expect_Ident ("the type it points at, as "
                                                & "in: access Node;");
         begin
            D.Parent_Name := P.Text;
            D.Parent_Spelling := P.Spelling;
            D.Parent_Pos := P.Pos;
            D.Parent_Len := P.Len;
         end;
         Expect (T_Semi);
         return D;
      end if;
      if Peek.Kind = K_Array then
         Advance;
         D.Is_Array := True;
         Expect (T_LParen, "a ( and then the positions, as in: "
                           & "array (1 .. 100) of U8;");
         Lo_Pos := Peek.Pos;
         if Peek.Kind = T_Ident and then Kind_At (1) = K_Range
           and then Kind_At (2) = T_Box
         then
            --  array (Natural range <>): any size, set when one is made
            D.Unconstrained := True;
            D.Index_Name := Peek.Text;
            D.Index_Spelling := Peek.Spelling;
            D.Index_Pos := Peek.Pos;
            D.Index_Len := Peek.Len;
            Advance;
            Advance;
            Advance;
         else
            D.Low := Parse_Static;
            Expect (T_DotDot, "the two dots of a range, as in: 1 .. 100");
            D.High := Parse_Static;
         end if;
         D.Range_Pos := Lo_Pos;
         D.Range_Len := End_Of (Prev) - Lo_Pos;
         Expect (T_RParen, "a ) after the positions");
         Expect (K_Of, "the word of and then the type of each element, as "
                       & "in: array (1 .. 100) of U8;");
         declare
            E : constant Token := Expect_Ident ("a type name, like U8");
         begin
            D.Elem_Name := E.Text;
            D.Elem_Spelling := E.Spelling;
            D.Elem_Pos := E.Pos;
            D.Elem_Len := E.Len;
         end;
         Expect (T_Semi);
         return D;
      end if;
      if Peek.Kind = K_Mod then
         --  type Word is mod 2**32;  arithmetic wraps around.
         Advance;
         Lo_Pos := Peek.Pos;
         D.Modulus := Parse_Static;
         if Peek.Kind = T_Star and then Kind_At (1) = T_Star then
            Advance;
            Advance;
            declare
               Power : constant Long_Long_Integer := Parse_Static;
            begin
               if D.Modulus /= 2 or else Power not in 1 .. 32 then
                  Diag.Error (Lo_Pos, End_Of (Prev) - Lo_Pos, "A modular type "
                              & "is mod 2**N, with N from 1 to 32.",
                              Hint => "For example: type Word is mod 2**32;");
               end if;
               D.Modulus := 2 ** Natural (Power);
            end;
         end if;
         D.Range_Pos := Lo_Pos;
         D.Range_Len := End_Of (Prev) - Lo_Pos;
         if (for all N in 1 .. 32 => D.Modulus /= 2 ** N) then
            Diag.Error (D.Range_Pos, D.Range_Len, "A modular type's size must "
                        & "be a power of two, up to 2**32.",
                        Hint => "For example: type Word is mod 2**32;");
         end if;
         D.Low := 0;
         D.High := D.Modulus - 1;
         Expect (T_Semi);
         return D;
      end if;
      Expect (K_Range,
              "the word range, as in: type Percent is range 0 .. 100;");
      Lo_Pos := Peek.Pos;
      D.Low := Parse_Static;
      Expect (T_DotDot, "the two dots of a range, as in: 0 .. 100");
      D.High := Parse_Static;
      D.Range_Pos := Lo_Pos;
      D.Range_Len := End_Of (Prev) - Lo_Pos;
      Expect (T_Semi);
      return D;
   end Parse_Type;

   --  export Name as "c_name";  or  export Name as "c_name" version "V";
   function Parse_Export return Export_Decl is
      E : Export_Decl;
      N : Token;
      Peek_Negate : Boolean := False;
   begin
      Advance;                                  --  export
      if Peek.Kind = T_Minus or else Peek.Kind = T_Int then
         --  export 242 as "name": a number for C programs to read
         E.Is_Data := True;
         if Peek.Kind = T_Minus then
            Advance;
            if Peek.Kind /= T_Int then
               Fail_Expected ("a number after the minus sign");
            end if;
            Peek_Negate := True;
         end if;
         E.Value := (if Peek_Negate then -Peek.Value else Peek.Value);
         E.Name := To_Unbounded_String ("");
         E.Spelling := To_Unbounded_String (Long_Long_Integer'Image (E.Value));
         E.Pos := Peek.Pos;
         E.Len := Peek.Len;
         Advance;
      else
         N := Expect_Ident ("the name of the procedure or function to "
                            & "export (or a number)");
         E.Name := N.Text;
         E.Spelling := N.Spelling;
         E.Pos := N.Pos;
         E.Len := N.Len;
      end if;
      if Peek.Kind /= T_Ident or else Peek.Text /= "as" then
         Fail_Expected ("the word as and then the name C programs use, as "
                        & "in: export Udev_New as ""udev_new"";");
      end if;
      Advance;
      if Peek.Kind /= T_String then
         Fail_Expected ("the name C programs use, in quotes, as in: "
                        & "export Udev_New as ""udev_new"";");
      end if;
      E.C_Name := Peek.Text;
      E.C_Pos := Peek.Pos;
      E.C_Len := Peek.Len;
      Advance;
      if Peek.Kind = T_Ident and then Peek.Text = "variadic" then
         E.Variadic := True;
         Advance;
      end if;
      if Peek.Kind = T_Ident and then Peek.Text = "unlocked" then
         E.Unlocked := True;
         Advance;
      end if;
      if Peek.Kind = T_Ident and then Peek.Text = "version" then
         Advance;
         if Peek.Kind /= T_String then
            Fail_Expected ("the version's name in quotes, as in: "
                           & "version ""LIBUDEV_183""");
         end if;
         E.Version := Peek.Text;
         Advance;
      end if;
      Expect (T_Semi);
      return E;
   end Parse_Export;

   function Parse (Tokens : Token_Vectors.Vector) return Program is
      P : Program;
   begin
      Toks := Tokens;
      Cur := 1;
      Cur_Pkg := Null_Unbounded_String;
      At_Top := True;
      --  Package names first (package X is); then every X.Name becomes the
      --  one name "x.name", so the rest of the parser sees plain names.
      declare
         Pkgs   : Token_Vectors.Vector;
         Joined : Token_Vectors.Vector;
         I      : Positive := 1;
         function Is_Pkg (T : Token) return Boolean is
           (T.Kind = T_Ident
            and then (for some P of Pkgs => P.Text = T.Text));
      begin
         for J in 1 .. Natural (Toks.Length) - 2 loop
            if Toks (J).Kind = K_Package and then Toks (J + 1).Kind = T_Ident
            then
               Pkgs.Append (Toks (J + 1));
            end if;
         end loop;
         while I <= Natural (Toks.Length) loop
            if Is_Pkg (Toks (I)) and then I + 2 <= Natural (Toks.Length)
              and then Toks (I + 1).Kind = T_Dot
              and then Toks (I + 2).Kind = T_Ident
              and then (I = 1 or else Toks (I - 1).Kind /= K_Package)
            then
               declare
                  T : Token := Toks (I);
                  N : constant Token := Toks (I + 2);
               begin
                  T.Text := T.Text & "." & N.Text;
                  T.Spelling := T.Spelling & "." & N.Spelling;
                  T.Len := N.Pos + N.Len - T.Pos;
                  Joined.Append (T);
               end;
               I := I + 3;
            else
               Joined.Append (Toks (I));
               I := I + 1;
            end if;
         end loop;
         Toks := Joined;
      end;
      loop
         case Peek.Kind is
            when T_EOF =>
               exit;
            when K_Type | K_Subtype =>
               P.Types.Append (Parse_Type);
            when K_With =>
               --  with Name;  the file was already brought in by
               --  Diag.Load, which only reads them at the top of a file.
               declare
                  W : constant Token := Peek;
                  N : Token;
               begin
                  Advance;
                  N := Expect_Ident ("the name of a file to use, as in: "
                                     & "with Athena;");
                  Expect (T_Semi);
                  if not Diag.Was_Loaded (To_String (N.Text)) then
                     Diag.Error (W.Pos, End_Of (N) - W.Pos, "with goes at "
                                 & "the top of a file, before anything else.");
                  end if;
               end;
            when K_Procedure | K_Function =>
               P.Subs.Append (Parse_Sub);
            when K_Package =>
               --  package Name is ... end Name;
               declare
                  Start : constant Token := Peek;
                  N     : Token;
               begin
                  if Cur_Pkg /= Null_Unbounded_String then
                     Diag.Error (Start.Pos, Start.Len, "A package can't go "
                                 & "inside another package.");
                  end if;
                  Advance;
                  N := Expect_Ident ("the name of the package");
                  Expect (K_Is, "the word is, as in: package Cat is");
                  Cur_Pkg := N.Text;
                  loop
                     case Peek.Kind is
                        when K_Type | K_Subtype =>
                           P.Types.Append (Parse_Type);
                        when K_Procedure | K_Function =>
                           P.Subs.Append (Parse_Sub);
                        when T_Ident =>
                           Parse_Decls (P.Globals);
                        when K_End =>
                           exit;
                        when T_EOF =>
                           Diag.Error (N.Pos, N.Len, "The package "
                                       & To_String (N.Spelling)
                                       & " never ends.",
                                       Hint => "Finish it with: end "
                                               & To_String (N.Spelling) & ";");
                        when others =>
                           Fail_Expected ("a procedure, a function, a type, "
                                          & "a variable, or the end of the "
                                          & "package");
                     end case;
                  end loop;
                  Advance;
                  if Peek.Kind /= T_Ident or else Peek.Text /= N.Text then
                     Diag.Error (Prev.Pos, Prev.Len, "This end should say: end "
                                 & To_String (N.Spelling) & ";",
                                 Explain => "It finishes the package on line "
                                            & Line (N.Pos) & ".");
                  end if;
                  Advance;
                  Expect (T_Semi);
                  Cur_Pkg := Null_Unbounded_String;
               end;
            when T_Ident =>
               if Peek.Text = "export" and then Kind_At (1) in T_Ident | T_Int | T_Minus then
                  P.Exports.Append (Parse_Export);
               else
                  Parse_Decls (P.Globals);
               end if;
            when others =>
               Diag.Error
                 (Peek.Pos, Peek.Len,
                  "I expected a procedure, a function, a type or a "
                  & "variable here.",
                  Explain => "Everything an Aegis program does lives inside "
                             & "a procedure or function." & LF
                             & "The program starts at:  procedure Main is "
                             & "... begin ... end Main;");
         end case;
      end loop;
      return P;
   end Parse;

end Aegis.Syntax;
