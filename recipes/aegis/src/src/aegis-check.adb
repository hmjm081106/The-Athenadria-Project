-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
with Ada.Containers.Indefinite_Hashed_Maps;
with Ada.Characters.Handling; use Ada.Characters.Handling;
with Ada.Strings.Hash;
with Aegis.Diag;
with Aegis.Lexer;             use Aegis.Lexer;

package body Aegis.Check is

   LF  : constant Character := ASCII.LF;
   Min : constant Long_Long_Integer := Long_Long_Integer'First;
   Max : constant Long_Long_Integer := Long_Long_Integer'Last;

   package Type_Vectors is new Ada.Containers.Vectors (Positive, Type_Info);
   package Sym_Vectors is new Ada.Containers.Vectors (Positive, Sym_Info);
   package Name_Vectors is new Ada.Containers.Vectors
     (Positive, Unbounded_String);
   package Scope_Maps is new Ada.Containers.Indefinite_Hashed_Maps
     (String, Sym_Id, Ada.Strings.Hash, "=");
   package Scope_Vectors is new Ada.Containers.Vectors
     (Positive, Scope_Maps.Map, Scope_Maps."=");

   package Bool_Vectors is new Ada.Containers.Vectors (Positive, Boolean);

   type Sig_Info is record
      Params : Type_Id_Vectors.Vector;
      Names  : Name_Vectors.Vector;
      Refs   : Bool_Vectors.Vector;  --  which are in out
      Ret    : Type_Id := No_Type;
   end record;
   package Sig_Vectors is new Ada.Containers.Vectors (Positive, Sig_Info);

   type Expr_Pair is array (1 .. 2) of Expr;

   package Field_Vectors is new Ada.Containers.Vectors (Positive, Field_Info);
   Fields  : Field_Vectors.Vector;
   Types   : Type_Vectors.Vector;
   Syms    : Sym_Vectors.Vector;
   Scopes  : Scope_Vectors.Vector;
   Sigs    : Sig_Vectors.Vector;
   Globals : Natural := 0;
   Natural_T : Type_Id := No_Type;
   Null_T    : Type_Id := No_Type;

   --  The subprogram being checked.
   Cur_Sub    : Natural := 0;
   Cur_Name   : Unbounded_String;
   Next_Slot  : Natural := 0;
   Loop_Depth : Natural := 0;

   function Info (T : Type_Id) return Type_Info is (Types (Positive (T)));
   function Sym (S : Sym_Id) return Sym_Info is (Syms (Positive (S)));
   function Type_Name (T : Type_Id) return String is
     (To_String (Info (T).Name));
   function Needs_Check (T : Type_Id) return Boolean is
     (Info (T).Kind in Int_Type | Char_Type | Enum_Type
      and then (Info (T).Low > Min or else Info (T).High < Max));
   function Global_Size return Natural is (8 * Globals);
   function Param_Types (Sub : Positive) return Type_Id_Vectors.Vector is
     (Sigs (Sub).Params);
   function Param_Name (Sub : Positive; Index : Positive) return String is
     (To_String (Sigs (Sub).Names (Index)));
   function Return_Type (Sub : Positive) return Type_Id is (Sigs (Sub).Ret);
   function Param_By_Ref (Sub : Positive; Index : Positive) return Boolean is
     (Sigs (Sub).Refs (Index));
   function Is_Array (T : Type_Id) return Boolean is
     (Info (T).Kind = Array_Type);
   function Is_Modular (T : Type_Id) return Boolean is
     (Info (T).Modulus > 0);
   function Is_Aggregate (T : Type_Id) return Boolean is
     (Info (T).Kind in Array_Type | Record_Type);
   function Is_Access (T : Type_Id) return Boolean is
     (Info (T).Kind = Access_Type);
   function Is_Unconstrained (T : Type_Id) return Boolean is
     (Info (T).Kind = Array_Type and then Info (T).Unconstrained);
   function Through (T : Type_Id) return Type_Id is
     (if Is_Access (T) then Info (T).Designated else T);
   --  The any-size array an array type belongs to.
   function Family_Of (T : Type_Id) return Type_Id is
     (if Is_Unconstrained (T) then T else Info (T).Family);
   function Param_Offset_Extra (Sub : Positive) return Natural is
     (if Sigs (Sub).Ret /= No_Type and then Is_Aggregate (Sigs (Sub).Ret)
      then 8 else 0);
   function Field (I : Positive) return Field_Info is (Fields (I));

   function Needs_Init (T : Type_Id) return Boolean is
   begin
      case Info (T).Kind is
         when Text_Type =>
            return True;
         when Array_Type =>
            return Needs_Init (Info (T).Elem);
         when Record_Type =>
            for I in Info (T).First_Field .. Info (T).Last_Field loop
               if Needs_Init (Fields (I).Typ) then
                  return True;
               end if;
            end loop;
            return False;
         when others =>
            return False;
      end case;
   end Needs_Init;

   function Is_Int (T : Type_Id) return Boolean is
     (Info (T).Kind in Int_Type | Univ_Type);
   function Base (T : Type_Id) return Type_Id is
     (if Info (T).Kind = Univ_Type then T else Info (T).Base);
   function A (T : Type_Id) return String is (Diag.Article (Type_Name (T)));
   function Show (E : Expr) return String is (Diag.Slice (E.Pos, E.Len));
   function Line (Pos : Positive) return String is
     (Diag.Image (Long_Long_Integer (Diag.Line_Of (Pos))));
   function Range_Text (T : Type_Id) return String is
     (Diag.Image (Info (T).Low) & " to " & Diag.Image (Info (T).High));
   function Kind_Words (T : Type_Id) return String is
     (case Info (T).Kind is
         when Bool_Type => "True/False",
         when Text_Type => "text",
         when Char_Type => "a character",
         when Array_Type => "a whole array",
         when Record_Type => "a whole record",
         when Enum_Type | Access_Type =>
            Diag.Article (To_String (Info (T).Name)),
         when Null_Type => "null",
         when others    => "a number");

   --  "the value for X" -> "The value for X"; names stay as written.
   function Cap (S : String) return String is
     (if S'Length >= 4 and then S (S'First .. S'First + 3) = "the "
      then "The " & S (S'First + 4 .. S'Last)
      elsif S'Length >= 5 and then S (S'First .. S'First + 4) = "each "
      then "Each " & S (S'First + 5 .. S'Last) else S);

   function Add_Type
     (Name : String; Kind : Type_Kind; Low, High : Long_Long_Integer;
      Base_Of : Type_Id := No_Type) return Type_Id
   is
   begin
      Types.Append (Type_Info'(Name => To_Unbounded_String (Name),
                               Kind => Kind, Low => Low, High => High,
                               Base => Base_Of, others => <>));
      if Base_Of = No_Type then
         Types (Types.Last_Index).Base := Type_Id (Types.Last_Index);
      end if;
      return Type_Id (Types.Last_Index);
   end Add_Type;

   --  Names -------------------------------------------------------------

   procedure Open_Scope is
   begin
      Scopes.Append (Scope_Maps.Empty_Map);
   end Open_Scope;

   procedure Close_Scope is
   begin
      Scopes.Delete_Last;
   end Close_Scope;

   --  The package whose declarations are being checked ("" for none):
   --  inside it, its own names are found without the package's name.
   Cur_Package : Unbounded_String;

   function Lookup (Name : String) return Sym_Id is
      Own : constant String := To_String (Cur_Package) & "." & Name;
   begin
      for I in reverse Scopes.First_Index + 1 .. Scopes.Last_Index loop
         if Scopes (I).Contains (Name) then
            return Scopes (I).Element (Name);
         end if;
      end loop;
      if Scopes.Is_Empty then
         return No_Sym;
      elsif Cur_Package /= Null_Unbounded_String
        and then Scopes (1).Contains (Own)
      then
         return Scopes (1).Element (Own);
      elsif Scopes (1).Contains (Name) then
         return Scopes (1).Element (Name);
      end if;
      return No_Sym;
   end Lookup;

   function Find (Name : String) return Sym_Id is
     (if Scopes.Is_Empty or else not Scopes (1).Contains (Name) then No_Sym
      else Scopes (1).Element (Name));

   function What_Is (S : Sym_Info) return String is
   begin
      case S.Kind is
         when Var_Sym     => return "a variable";
         when Const_Sym   => return "a constant";
         when Loop_Sym    => return "a loop counter";
         when Param_Sym   => return "a value passed in";
         when Type_Sym    => return "a type";
         when Builtin_Sym => return "an operation";
         when Sub_Sym     =>
            return (if Sigs (S.Sub).Ret = No_Type then "a procedure"
                    else "a function");
      end case;
   end What_Is;

   function Without_Article (S : String) return String is
     (if S'Length > 3 and then S (S'First .. S'First + 2) = "an "
      then S (S'First + 3 .. S'Last)
      elsif S'Length > 2 and then S (S'First .. S'First + 1) = "a "
      then S (S'First + 2 .. S'Last) else S);

   function Declare_Sym
     (Name : Unbounded_String; S : Sym_Info; Len : Natural) return Sym_Id
   is
      Key : constant String := To_String (Name);

      --  A name inside a procedure or function may hide a global one (as
      --  in Ada), so only the procedure's own names are checked for a
      --  clash; outside them, every global name is.
      function Clash return Sym_Id is
      begin
         for I in reverse Scopes.First_Index .. Scopes.Last_Index loop
            exit when I = 1 and then Scopes.Last_Index > 1;
            if Scopes (I).Contains (Key) then
               return Scopes (I).Element (Key);
            end if;
         end loop;
         return No_Sym;
      end Clash;

      Old : constant Sym_Id := Clash;

      --  The name without a package in front ("cat.put" -> "put").
      function Last_Part return String is
      begin
         for I in reverse Key'Range loop
            if Key (I) = '.' then
               return Key (I + 1 .. Key'Last);
            end if;
         end loop;
         return Key;
      end Last_Part;
   begin
      --  Print, Put, Print_Error and Put_Error are statements the parser
      --  knows by name, so a procedure called Put could never be called:
      --  every "Put (...);" would print instead.
      if Last_Part in "print" | "put" | "print_error" | "put_error" then
         Diag.Error (S.Pos, Len, To_String (S.Spelling)
                     & " is already the name of a built-in operation.",
                     Hint => "Choose another name.");
      end if;
      if Key'Length > 6 and then Key (Key'First .. Key'First + 5) = "aegis_"
        and then not Diag.In_Prelude (S.Pos)
      then
         Diag.Error (S.Pos, Len, "Names starting with Aegis_ belong to Aegis "
                     & "itself.",
                     Hint => "Choose another name.");
      end if;
      if Old /= No_Sym then
         declare
            O : constant Sym_Info := Sym (Old);
         begin
            if O.Builtin or else Diag.In_Prelude (O.Pos) then
               Diag.Error (S.Pos, Len, To_String (S.Spelling)
                           & " is already the name of a built-in "
                           & Without_Article (What_Is (O)) & ".",
                           Hint => "Choose another name.");
            end if;
            Diag.Error (S.Pos, Len, To_String (S.Spelling)
                        & " is already used, as " & What_Is (O)
                        & " on line " & Line (O.Pos) & ".",
                        Hint => "Choose another name.");
         end;
      end if;
      Syms.Append (S);
      Scopes (Scopes.Last_Index).Insert (Key, Sym_Id (Syms.Last_Index));
      return Sym_Id (Syms.Last_Index);
   end Declare_Sym;

   function Distance (X, Y : String) return Natural is
      D : array (0 .. X'Length, 0 .. Y'Length) of Natural;
   begin
      for I in 0 .. X'Length loop
         D (I, 0) := I;
      end loop;
      for J in 0 .. Y'Length loop
         D (0, J) := J;
      end loop;
      for I in 1 .. X'Length loop
         for J in 1 .. Y'Length loop
            D (I, J) := Natural'Min
              (Natural'Min (D (I - 1, J) + 1, D (I, J - 1) + 1),
               D (I - 1, J - 1)
               + (if X (X'First + I - 1) = Y (Y'First + J - 1) then 0
                  else 1));
         end loop;
      end loop;
      return D (X'Length, Y'Length);
   end Distance;

   --  "Did you mean Total?" for a name that is nearly one we know.
   function Suggest (Name : String; Types_Only : Boolean := False)
     return String
   is
      Best  : Natural := 3;
      Found : Unbounded_String;
   begin
      for Scope of Scopes loop
         for C in Scope.Iterate loop
            declare
               K : constant String := Scope_Maps.Key (C);
               S : constant Sym_Info := Sym (Scope_Maps.Element (C));
               D : constant Natural := Distance (Name, K);
            begin
               if (not Types_Only or else S.Kind = Type_Sym)
                 and then not (K'Length > 6
                               and then K (K'First .. K'First + 5) = "aegis_")
                 and then D < Best and then D < Name'Length
               then
                  Best := D;
                  Found := S.Spelling;
               end if;
            end;
         end loop;
      end loop;
      if Found = Null_Unbounded_String then
         return "";
      end if;
      return "Did you mean " & To_String (Found) & "?";
   end Suggest;

   procedure Unknown (Pos : Positive; Len : Natural;
                      Name, Spelling : Unbounded_String) with No_Return;
   procedure Unknown (Pos : Positive; Len : Natural;
                      Name, Spelling : Unbounded_String) is
      Hint : constant String := Suggest (To_String (Name));
      Sp   : constant String := To_String (Spelling);
   begin
      Diag.Error (Pos, Len, "I don't know what " & Sp & " is.",
                  Hint => (if Hint /= "" then Hint
                           else "If it's a new variable, declare it before "
                                & "begin, like: " & Sp & " : Integer := 0;"));
   end Unknown;

   function Resolve_Type (Name, Spelling : Unbounded_String;
                          Pos : Positive; Len : Natural) return Type_Id
   is
      S : constant Sym_Id := Lookup (To_String (Name));
   begin
      if S = No_Sym or else Sym (S).Kind /= Type_Sym then
         declare
            Hint : constant String :=
              Suggest (To_String (Name), Types_Only => True);
         begin
            Diag.Error (Pos, Len, "I don't know a type called "
                        & To_String (Spelling) & ".",
                        Hint => (if Hint /= "" then Hint
                                 else "The built-in types are Integer, "
                                      & "Natural, Positive, Boolean, "
                                      & "Character, Text, Address, I8, I16, "
                                      & "I32, I64, U8, U16 and U32."));
         end;
      end if;
      return Sym (S).Typ;
   end Resolve_Type;

   --  Room for a value (8 bytes), or Bytes for an array.
   function Alloc_Slot (Bytes : Natural := 8) return Integer is
   begin
      Next_Slot := Next_Slot + Natural'Max (1, (Bytes + 7) / 8);
      return -(8 * Next_Slot);
   end Alloc_Slot;

   function Alloc_Global (Bytes : Natural := 8) return Integer is
      Addr : constant Integer := Global_Base + 8 * Globals;
   begin
      Globals := Globals + Natural'Max (1, (Bytes + 7) / 8);
      return Addr;
   end Alloc_Global;

   --  Values that fit where they are put ---------------------------------

   function Static_Value (E : Expr; V : out Long_Long_Integer)
     return Boolean is
   begin
      V := 0;
      if E.Kind = E_Int then
         V := E.Value;
         return True;
      elsif E.Kind = E_Unary and then E.U_Op = T_Minus
        and then E.Operand.Kind = E_Int
      then
         V := -(E.Operand.Value);
         return True;
      end if;
      return False;
   end Static_Value;

   --  E (already checked) is being put into something of type T, which
   --  Who names ("Total", "the value for Count", "the result of Square").
   procedure Require_Fits (T : Type_Id; E : Expr; Who : String) is
      V   : constant Type_Id := E.Typ;
      K   : constant Type_Kind := Info (T).Kind;
      Lit : Long_Long_Integer;
   begin
      if K = Access_Type and then (Info (V).Kind = Null_Type
                                   or else (E.Kind = E_New
                                            and then Info (V).Designated
                                                     = Info (T).Designated))
      then
         return;   --  null, or new of what T points at
      end if;
      if K = Array_Type and then Info (V).Kind = Array_Type
        and then Family_Of (T) /= No_Type and then Family_Of (T) = Family_Of (V)
      then
         --  Arrays of one family: their lengths must match (checked when
         --  the program runs if either has any size).
         if not Is_Unconstrained (T) and then not Is_Unconstrained (V)
           and then Info (T).High - Info (T).Low /= Info (V).High - Info (V).Low
         then
            Diag.Error (E.Pos, E.Len, Cap (Who) & " holds "
                        & Diag.Image (Info (T).High - Info (T).Low + 1)
                        & " elements, but this has "
                        & Diag.Image (Info (V).High - Info (V).Low + 1) & ".");
         end if;
         return;
      end if;
      if K in Array_Type | Record_Type | Enum_Type | Access_Type
        or else Info (V).Kind in Array_Type | Record_Type | Enum_Type
                                 | Access_Type | Null_Type
      then
         if V /= T then
            Diag.Error (E.Pos, E.Len, Cap (Who) & " is " & A (T)
                        & ", so it can't hold "
                        & (if Info (V).Kind in Array_Type | Record_Type
                                               | Enum_Type
                           then A (V) else Kind_Words (V))
                        & ".",
                        Explain => (if K = Info (V).Kind
                                      and then K in Array_Type | Record_Type
                                    then "Two types never mix, even with the "
                                         & "same shape."
                                    else ""));
         end if;
         return;
      end if;
      if K in Bool_Type | Text_Type | Char_Type then
         if Info (V).Kind /= K then
            Diag.Error (E.Pos, E.Len, Cap (Who) & " holds "
                        & (case K is
                              when Bool_Type => "True/False",
                              when Text_Type => "text",
                              when others    => "a character")
                        & ", so it can't hold " & Kind_Words (V) & ".",
                        Hint => (if K = Text_Type and then Is_Int (V)
                                 then "To turn a number into text, use: "
                                      & "Image (" & Show (E) & ")"
                                 elsif K = Char_Type and then Is_Int (V)
                                 then "Convert it on purpose: Character ("
                                      & Show (E) & ")"
                                 else ""));
         end if;
         return;
      end if;

      if not Is_Int (V) then
         Diag.Error (E.Pos, E.Len, Cap (Who) & " is " & A (T)
                     & ", so it can't hold " & Kind_Words (V) & ".",
                     Hint => (if Info (V).Kind = Char_Type
                              then "Convert it on purpose: " & Type_Name (T)
                                   & " (" & Show (E) & ")"
                              else ""));
      elsif V = Univ_T then
         if Static_Value (E, Lit)
           and then (Lit < Info (T).Low or else Lit > Info (T).High)
         then
            Diag.Error (E.Pos, E.Len, Diag.Image (Lit)
                        & " doesn't fit in " & Who & ".",
                        Explain => Cap (Who) & " is " & A (T)
                                   & ", which holds " & Range_Text (T) & ".");
         end if;
      elsif Base (V) /= Base (T) then
         Diag.Error (E.Pos, E.Len, Cap (Who) & " is " & A (T)
                     & ", but this value is " & A (V) & ".",
                     Explain => "Aegis never turns one number type into "
                                & "another on its own," & LF
                                & "so nothing changes by accident.",
                     Hint => "Convert it on purpose: " & Type_Name (T)
                             & " (" & Show (E) & ")");
      end if;
   end Require_Fits;

   --  Expressions -------------------------------------------------------

   function Check_Expr (E : Expr) return Type_Id;

   procedure Require_Bool (E : Expr; What : String) is
      T : constant Type_Id := Check_Expr (E);
   begin
      if T /= Boolean_T then
         Diag.Error (E.Pos, E.Len, What & " needs a True/False condition, "
                     & "but this is " & Kind_Words (T) & ".",
                     Hint => (if Is_Int (T)
                              then "Did you mean " & Show (E) & " /= 0 ?"
                              else ""));
      end if;
   end Require_Bool;

   procedure Require_Number (E : Expr; What : String) is
      T : constant Type_Id := Check_Expr (E);
   begin
      if not Is_Int (T) then
         Diag.Error (E.Pos, E.Len, What & " must be a whole number, but this "
                     & "is " & Kind_Words (T) & ".");
      end if;
   end Require_Number;

   --  The type of L op R for two numbers.
   function Unify (E : Expr; L, R : Type_Id) return Type_Id is
      Op : constant Token_Kind := E.B_Op;
      function Int_Like (T : Type_Id) return Boolean is
        (T = Univ_T or else Base (T) = Integer_T);
   begin
      --  Addresses move by whole numbers, and two addresses are a
      --  distance apart.
      if Op in T_Plus | T_Minus then
         if Base (L) = Address_T and then Int_Like (R) then
            return Address_T;
         elsif Op = T_Plus and then Base (R) = Address_T and then Int_Like (L)
         then
            return Address_T;
         elsif Op = T_Minus and then Base (L) = Address_T
           and then Base (R) = Address_T
         then
            return Integer_T;
         end if;
      end if;
      if L = Univ_T then
         return Base (R);
      elsif R = Univ_T then
         return Base (L);
      elsif Base (L) = Base (R) then
         return Base (L);
      end if;
      Diag.Error (E.Op_Pos, E.Op_Len, "You can't mix " & A (L) & " and "
                  & A (R) & " here.",
                  Explain => Show (E.Left) & " is " & A (L) & " and "
                             & Show (E.Right) & " is " & A (R) & "." & LF
                             & "Aegis never mixes number types on its own, "
                             & "so nothing changes by accident.",
                  Hint => "Convert one of them on purpose, for example: "
                          & Type_Name (L) & " (" & Show (E.Right) & ")");
   end Unify;

   function Count_Words (N : Natural) return String is
     (if N = 0 then "no values" elsif N = 1 then "1 value"
      else Diag.Image (Long_Long_Integer (N)) & " values");

   --  Whether E names a variable that can be changed (for in out values
   --  and Read_Bytes): a variable, or an in out value passed in.
   function Writable_Sym (S : Sym_Id) return Boolean is
     (S /= No_Sym
      and then (Sym (S).Kind = Var_Sym
                or else (Sym (S).Kind = Param_Sym and then Sym (S).By_Ref)));

   function Writable (E : Expr) return Boolean is
     (case E.Kind is
         when E_Name   => Writable_Sym (E.Sym),
         when E_Call   => E.Mode in Call_Element | Call_Array_Slice
                          and then (Is_Access (Sym (E.Target).Typ)
                                    or else Writable_Sym (E.Target)
                                    or else (Sym (E.Target).Kind = Param_Sym
                                             and then Is_Unconstrained
                                                        (Sym (E.Target).Typ)
                                             and then Sym (E.Target).By_Ref)),
         when E_Select => Is_Access (E.Prefix.Typ) or else Writable (E.Prefix),
         when E_Index  => not E.Of_Text
                          and then (Is_Access (E.Base_Of.Typ)
                                    or else Writable (E.Base_Of)),
         when E_Deref  => True,
         when others   => False);

   procedure Require_Writable (E : Expr; Who : String) is
   begin
      if not Writable (E) then
         Diag.Error (E.Pos, E.Len, Cap (Who) & " is changed by the call, so "
                     & "it must be a variable.",
                     Explain => (if E.Kind = E_Name and then E.Sym /= No_Sym
                                 then Show (E) & " is "
                                      & What_Is (Sym (E.Sym)) & "."
                                 else Show (E) & " isn't a variable."),
                     Hint => (if E.Kind = E_Name and then E.Sym /= No_Sym
                                and then Sym (E.Sym).Kind = Param_Sym
                              then "To let " & To_String (Cur_Name)
                                   & " change it, pass it in out: ("
                                   & Show (E) & " : in out "
                                   & Type_Name (E.Typ) & ")"
                              else ""));
      end if;
   end Require_Writable;

   procedure Check_Args (E : Expr; S : Sym_Info) is
      Sig   : constant Sig_Info := Sigs (S.Sub);
      Need  : constant Natural := Natural (Sig.Params.Length);
      Given : constant Natural := Natural (E.Args.Length);
   begin
      if Given /= Need then
         Diag.Error (E.Pos, E.Len, To_String (S.Spelling) & " needs "
                     & Count_Words (Need) & ", but "
                     & (if Given = 0 then "none were given"
                        else "you gave it " & Count_Words (Given)) & ".",
                     Explain => (if Diag.In_Prelude (S.Pos) then ""
                                 else "It is declared on line " & Line (S.Pos)
                                      & "."));
      end if;
      for I in 1 .. Need loop
         declare
            Arg   : constant Expr := E.Args (I);
            Dummy : constant Type_Id := Check_Expr (Arg);
         begin
            Require_Fits (Sig.Params (I), Arg,
                          "the value for " & To_String (Sig.Names (I)));
            --  A sized array passed as an any-size one: its descriptor.
            if Is_Unconstrained (Sig.Params (I))
              and then not Is_Unconstrained (Arg.Typ)
            then
               Arg.Desc := Alloc_Slot (24);
            end if;
            if Sig.Refs (I) then
               Require_Writable (Arg, "the value for "
                                      & To_String (Sig.Names (I)));
               --  A byte inside an array of bytes has no room for the
               --  whole value the procedure could store through it.
               if not Is_Aggregate (Arg.Typ)
                 and then ((Arg.Kind = E_Call
                            and then Info (Sym (Arg.Target).Typ).Elem_Size = 1)
                           or else (Arg.Kind = E_Index
                                    and then Info (Arg.Base_Of.Typ).Elem_Size
                                               = 1))
               then
                  Diag.Error (Arg.Pos, Arg.Len, "An element of an array of "
                              & "bytes can't be passed in out yet.",
                              Hint => "Copy it into a variable, pass that, "
                                      & "and put it back.");
               end if;
               --  The callee changes the caller's own variable, so the
               --  types must be exactly the same (a Natural can't be
               --  passed where an Integer could be made negative).
               --  (An array of any size may be given any array of its
               --  family: its length travels with it.)
               if Arg.Typ /= Sig.Params (I)
                 and then not (Is_Unconstrained (Sig.Params (I))
                               and then Is_Array (Arg.Typ)
                               and then Family_Of (Arg.Typ)
                                        = Sig.Params (I))
               then
                  Diag.Error (Arg.Pos, Arg.Len, "The value for "
                              & To_String (Sig.Names (I)) & " is in out "
                              & A (Sig.Params (I)) & ", but " & Show (Arg)
                              & " is " & A (Arg.Typ) & ".",
                              Explain => "An in out value must be exactly "
                                         & "the same type, because it can be "
                                         & "changed.");
               end if;
            end if;
         end;
      end loop;
   end Check_Args;

   --  The Unchecked_ operations. Statement: used on its own line.
   procedure Check_Builtin (E : Expr; I : Sym_Info; Statement : Boolean) is
      Sp           : constant String := To_String (I.Spelling);
      Given        : constant Natural := Natural (E.Args.Length);
      Is_Procedure : constant Boolean :=
        I.Op in Op_Poke_8 | Op_Poke_64 | Op_Copy | Op_Write_Bytes | Op_Free
               | Op_Zero | Op_Jump;

      --  Argument Index must be an array of bytes (U8, Character, ...).
      procedure Byte_Array (Index : Positive) is
         Arg : constant Expr := E.Args (Index);
         T   : constant Type_Id := Check_Expr (Arg);
      begin
         if Info (T).Kind /= Array_Type or else Info (T).Elem_Size /= 1 then
            Diag.Error (Arg.Pos, Arg.Len, Sp & " needs an array of bytes "
                        & "here, but " & Show (Arg) & " is "
                        & (if Info (T).Kind = Array_Type then A (T)
                           else Kind_Words (T)) & ".",
                        Hint => "For example: type Buffer is array "
                                & "(1 .. 4096) of U8;");
         end if;
      end Byte_Array;

      procedure Need (N : Natural; Values : String) is
      begin
         if Given /= N then
            Diag.Error (E.Pos, E.Len, Sp & " needs " & Count_Words (N)
                        & ": " & Values & ".");
         end if;
      end Need;

      procedure Arg_Is (Index : Positive; T : Type_Id; Who : String) is
         Arg   : constant Expr := E.Args (Index);
         Dummy : constant Type_Id := Check_Expr (Arg);
      begin
         Require_Fits (T, Arg, Who);
      end Arg_Is;
   begin
      if Statement and then not Is_Procedure
        and then I.Op not in Op_Syscall | Op_Firmware_Call | Op_C_Call
      then
         Diag.Error (E.Pos, E.Len, Sp & " gives back a value, so that value "
                     & "needs to be used.");
      elsif not Statement and then Is_Procedure then
         Diag.Error (E.Pos, E.Len, Sp & " doesn't give back a value.",
                     Hint => "Use it on its own line: " & Show (E) & ";");
      end if;
      E.Mode := Call_Builtin;
      case I.Op is
         when Op_Peek_8 | Op_Peek_64 =>
            Need (1, "an Address");
            Arg_Is (1, Address_T, "the address");
            E.Typ := Integer_T;
         when Op_Poke_8 | Op_Poke_64 =>
            Need (2, "an Address and the number to put there");
            Arg_Is (1, Address_T, "the address");
            Arg_Is (2, Integer_T, "the number to put there");
         when Op_Copy =>
            Need (3, "where from, where to (two Addresses), and how many "
                     & "bytes");
            Arg_Is (1, Address_T, "where to copy from");
            Arg_Is (2, Address_T, "where to copy to");
            Arg_Is (3, Integer_T, "how many bytes");
         when Op_Syscall =>
            if Given not in 1 .. 7 then
               Diag.Error (E.Pos, E.Len, Sp & " needs the call's number and "
                           & "up to 6 values.");
            end if;
            for Arg of E.Args loop
               Require_Number (Arg, "Each value for " & Sp);
            end loop;
            E.Typ := Integer_T;
         when Op_C_Call =>
            if Given not in 1 .. 9 then
               Diag.Error (E.Pos, E.Len, Sp & " needs the C function's "
                           & "address and up to 8 values.");
            end if;
            for Arg of E.Args loop
               Require_Number (Arg, "Each value for " & Sp);
            end loop;
            E.Typ := Integer_T;
         when Op_Firmware_Call =>
            if Given not in 1 .. 7 then
               Diag.Error (E.Pos, E.Len, Sp & " needs the function's address "
                           & "and up to 6 values.");
            end if;
            for Arg of E.Args loop
               Require_Number (Arg, "Each value for " & Sp);
            end loop;
            E.Typ := Integer_T;
         when Op_Jump =>
            Need (3, "where to jump, and the values for rdi and rsi");
            for Arg of E.Args loop
               Require_Number (Arg, "Each value for " & Sp);
            end loop;
         when Op_Address_Of =>
            Need (1, "some text or an array");
            if not Is_Aggregate (Check_Expr (E.Args (1))) then
               Arg_Is (1, Text_T, "the value");
            end if;
            E.Typ := Address_T;
         when Op_Read_Bytes =>
            Need (2, "a file number and the array to read into");
            Arg_Is (1, Integer_T, "the file number");
            Byte_Array (2);
            Require_Writable (E.Args (2), "the array to read into");
            E.Typ := Integer_T;
         when Op_Write_All =>
            Need (3, "a file number, an array of bytes, and how many of "
                     & "them to write");
            Arg_Is (1, Integer_T, "the file number");
            Byte_Array (2);
            Arg_Is (3, Integer_T, "how many bytes");
            E.Typ := Integer_T;
         when Op_Write_Bytes =>
            Need (3, "a file number, an array of bytes, and how many of "
                     & "them to write");
            Arg_Is (1, Integer_T, "the file number");
            Byte_Array (2);
            Arg_Is (3, Integer_T, "how many bytes");
         when Op_Shift_Left | Op_Shift_Right =>
            Need (2, "a number and how many bits to move it by");
            Require_Number (E.Args (1), "What " & Sp & " moves");
            Arg_Is (2, Integer_T, "how many bits");
            E.Typ := (if E.Args (1).Typ = Univ_T then Integer_T
                      else Base (E.Args (1).Typ));
         when Op_Zero =>
            Need (2, "where (an Address) and how many bytes");
            Arg_Is (1, Address_T, "where to clear");
            Arg_Is (2, Integer_T, "how many bytes");
         when Op_Free =>
            --  Free (P): give back what P points at; P becomes null.
            Need (1, "an access variable");
            declare
               Arg : constant Expr := E.Args (1);
               T   : constant Type_Id := Check_Expr (Arg);
            begin
               if not Is_Access (T) then
                  Diag.Error (Arg.Pos, Arg.Len, "Free gives back what an "
                              & "access value points at, but " & Show (Arg)
                              & " is " & Kind_Words (T) & ".");
               end if;
               Require_Writable (Arg, "the access value");
            end;
         when Op_First | Op_Last =>
            Need (1, "an array");
            declare
               Arg : constant Expr := E.Args (1);
               T   : constant Type_Id := Through (Check_Expr (Arg));
            begin
               if not Is_Array (T) then
                  Diag.Error (Arg.Pos, Arg.Len, Sp & " gives an array's "
                              & (if I.Op = Op_First then "first" else "last")
                              & " position, but " & Show (Arg) & " is "
                              & Kind_Words (T) & ".");
               end if;
               E.Typ := (if Is_Unconstrained (T) and then Info (T).Index
                                                        /= No_Type
                         then Base (Info (T).Index) else Integer_T);
            end;
         when Op_Array_Length =>
            E.Typ := Natural_T;
         when Op_Text_At =>
            Need (1, "an Address");
            Arg_Is (1, Address_T, "the address");
            E.Typ := Text_T;
         when Op_None =>
            raise Program_Error;
      end case;
   end Check_Builtin;

   procedure Check_Binary (E : Expr) is
      L  : constant Type_Id := Check_Expr (E.Left);
      R  : constant Type_Id := Check_Expr (E.Right);
      LK : constant Type_Kind := Info (L).Kind;
      RK : constant Type_Kind := Info (R).Kind;
   begin
      case E.B_Op is
         when T_Amp =>
            for Side of Expr_Pair'(E.Left, E.Right) loop
               if Info (Side.Typ).Kind not in Text_Type | Char_Type then
                  Diag.Error (Side.Pos, Side.Len, "& joins text and "
                              & "characters, but " & Show (Side) & " is "
                              & Kind_Words (Side.Typ) & ".",
                              Hint => (if Is_Int (Side.Typ)
                                       then "To turn a number into text, "
                                            & "use: Image (" & Show (Side)
                                            & ")"
                                       else ""));
               end if;
            end loop;
            E.Typ := Text_T;

         when T_Plus | T_Minus | T_Star | T_Slash | K_Mod | K_Rem =>
            for Side of Expr_Pair'(E.Left, E.Right) loop
               case Info (Side.Typ).Kind is
                  when Bool_Type =>
                     Diag.Error (Side.Pos, Side.Len, "You can't do arithmetic "
                                 & "with True/False values.",
                                 Explain => Show (Side) & " is True or False, "
                                            & "not a number.");
                  when Text_Type =>
                     Diag.Error (Side.Pos, Side.Len, "You can't do arithmetic "
                                 & "with text.",
                                 Hint => (if E.B_Op = T_Plus
                                          then "To join text, use &"
                                          else ""));
                  when Array_Type | Record_Type =>
                     Diag.Error (Side.Pos, Side.Len, "You can't do arithmetic "
                                 & "with " & Kind_Words (Side.Typ) & ".",
                                 Hint => (if Is_Array (Side.Typ)
                                          then "Take one element of it, like: "
                                               & Show (Side) & " (1)"
                                          else "Use one of its fields, like: "
                                               & Show (Side) & "."
                                               & To_String (Fields (Info
                                                   (Side.Typ).First_Field)
                                                     .Spelling)));
                  when Enum_Type =>
                     Diag.Error (Side.Pos, Side.Len, "You can't do arithmetic "
                                 & "with " & Kind_Words (Side.Typ) & ".",
                                 Hint => "Integer (" & Show (Side) & ") gives "
                                         & "its position, counting from 0.");
                  when Char_Type =>
                     Diag.Error (Side.Pos, Side.Len, "You can't do arithmetic "
                                 & "with characters.",
                                 Hint => "Convert it to a number first: "
                                         & "Integer (" & Show (Side) & ")");
                  when others =>
                     null;
               end case;
            end loop;
            E.Typ := Unify (E, L, R);

         when T_Eq | T_Neq | T_Lt | T_Le | T_Gt | T_Ge =>
            if LK = Bool_Type and then RK = Bool_Type then
               if E.B_Op not in T_Eq | T_Neq then
                  Diag.Error (E.Op_Pos, E.Op_Len, "True/False values can "
                              & "only be compared with = and /=.");
               end if;
            elsif (LK = Text_Type and then RK = Text_Type)
              or else (LK = Char_Type and then RK = Char_Type)
              or else (LK = Enum_Type and then L = R)
            then
               null;
            elsif (LK = Access_Type or else LK = Null_Type)
              and then (RK = Access_Type or else RK = Null_Type)
              and then (L = R or else LK = Null_Type or else RK = Null_Type)
            then
               if E.B_Op not in T_Eq | T_Neq then
                  Diag.Error (E.Op_Pos, E.Op_Len, "Access values can only be "
                              & "compared with = and /=.");
               end if;
            elsif LK = Array_Type and then RK = Array_Type
              and then Family_Of (L) /= No_Type
              and then (L = R or else Family_Of (L) = Family_Of (R))
            then
               --  Arrays are equal when they hold the same elements.
               if E.B_Op not in T_Eq | T_Neq then
                  Diag.Error (E.Op_Pos, E.Op_Len, "Arrays can only be "
                              & "compared with = and /=.");
               end if;
               for Side of Expr_Pair'(E.Left, E.Right) loop
                  if not Is_Unconstrained (Side.Typ) then
                     Side.Temp := Alloc_Slot (24);
                  end if;
               end loop;
            elsif Is_Int (L) and then Is_Int (R) then
               declare
                  Dummy : constant Type_Id := Unify (E, L, R);
               begin
                  null;
               end;
            else
               Diag.Error (E.Op_Pos, E.Op_Len, "You can't compare "
                           & Kind_Words (L) & " with " & Kind_Words (R) & ".",
                           Explain => Show (E.Left) & " is " & Kind_Words (L)
                                      & " and " & Show (E.Right) & " is "
                                      & Kind_Words (R) & ".");
            end if;
            E.Typ := Boolean_T;

         when K_And | K_Or | K_Xor =>
            declare
               Op : constant String := Diag.Slice (E.Op_Pos, E.Op_Len);
            begin
               --  On two numbers they work bit by bit: 8#755# and 8#077#.
               if Is_Int (L) and then Is_Int (R) then
                  E.Typ := Unify (E, L, R);
                  return;
               end if;
               for Side of Expr_Pair'(E.Left, E.Right) loop
                  if Side.Typ /= Boolean_T then
                     Diag.Error (Side.Pos, Side.Len, To_Lower (Op)
                                 & " joins True/False conditions, but "
                                 & Show (Side) & " is "
                                 & Kind_Words (Side.Typ) & ".",
                                 Hint => (if Is_Int (Side.Typ)
                                          then "Did you mean " & Show (Side)
                                               & " /= 0 ?"
                                          else ""));
                  end if;
               end loop;
            end;
            E.Typ := Boolean_T;

         when T_DotDot =>
            Diag.Error (E.Op_Pos, E.Op_Len, "A range like 1 .. 5 only works "
                        & "for part of a text, like Name (1 .. 5), or in a "
                        & "for loop.");

         when others =>
            raise Program_Error;
      end case;
   end Check_Binary;

   procedure Check_Conversion (E : Expr; I : Sym_Info) is
      Sp : constant String := To_String (E.Callee_Spelling);
   begin
      if Natural (E.Args.Length) /= 1 then
         Diag.Error (E.Pos, E.Len, "Converting to " & Sp
                     & " takes exactly one value.",
                     Hint => "For example: " & Sp & " (Total)");
      end if;
      declare
         Arg  : constant Expr := E.Args (1);
         T    : constant Type_Id := Check_Expr (Arg);
         From : constant Type_Kind := Info (T).Kind;
         To   : constant Type_Kind := Info (I.Typ).Kind;
         Num  : constant Boolean :=
           From in Int_Type | Univ_Type | Char_Type | Enum_Type;
      begin
         if (To in Int_Type | Char_Type | Enum_Type and then not Num)
           or else (To = Bool_Type and then From /= Bool_Type)
           or else To in Text_Type | Array_Type | Record_Type
           or else From in Array_Type | Record_Type
         then
            Diag.Error (Arg.Pos, Arg.Len,
                        "This can't be converted to " & Sp & ".",
                        Explain => Show (Arg) & " is " & Kind_Words (T) & ".",
                        Hint => (if To = Text_Type and then Num
                                 then "To turn a number into text, use: "
                                      & "Image (" & Show (Arg) & ")"
                                 else ""));
         end if;
      end;
      E.Mode := Call_Convert;
      E.Typ := I.Typ;
   end Check_Conversion;

   --  The position Arg of an element of Typ (an array called Sp).
   procedure Check_Position (Arg : Expr; Typ : Type_Id; Sp : String) is
      T   : constant Type_Info := Info (Typ);
      Lit : Long_Long_Integer;
   begin
      Require_Number (Arg, "The position of an element");
      if not T.Unconstrained and then Static_Value (Arg, Lit)
        and then (Lit < T.Low or else Lit > T.High)
      then
         Diag.Error (Arg.Pos, Arg.Len, Sp & " has no element "
                     & Diag.Image (Lit) & ".",
                     Explain => Sp & " is " & A (Typ) & ", with elements "
                                & Diag.Image (T.Low) & " to "
                                & Diag.Image (T.High) & ".");
      end if;
   end Check_Position;

   --  Buffer (3): one element of an array.
   procedure Check_Element (E : Expr; I : Sym_Info) is
      Sp  : constant String := To_String (E.Callee_Spelling);
      T   : constant Type_Info := Info (Through (I.Typ));
      Arg : constant Expr := (if E.Args.Is_Empty then null else E.Args (1));
   begin
      if Arg /= null and then Arg.Kind = E_Binary and then Arg.B_Op = T_DotDot
        and then Natural (E.Args.Length) = 1
      then
         --  Buffer (2 .. 5): a part, of the same family of arrays.
         Require_Number (Arg.Left, "Where the part starts");
         Require_Number (Arg.Right, "Where the part ends");
         Arg.Typ := Integer_T;
         E.Mode := Call_Array_Slice;
         E.Typ := Family_Of (Through (I.Typ));
         E.Temp := Alloc_Slot (24);
         return;
      end if;
      if Natural (E.Args.Length) /= 1 then
         Diag.Error (E.Pos, E.Len, "Take one element at a time, like " & Sp
                     & " (" & Diag.Image (T.Low) & ").");
      end if;
      Check_Position (E.Args (1), Through (I.Typ), Sp);
      E.Mode := Call_Element;
      E.Typ := T.Elem;
   end Check_Element;

   --  Name (3) or Name (2 .. 5), where Name holds text.
   procedure Check_Text_Part (E : Expr; I : Sym_Info) is
      Sp : constant String := To_String (E.Callee_Spelling);
   begin
      if Is_Array (Through (I.Typ)) then
         Check_Element (E, I);
         return;
      end if;
      if Info (Through (I.Typ)).Kind = Record_Type then
         Diag.Error (E.Pos, E.Len, Sp & " is a record, so it has fields, not "
                     & "positions.",
                     Hint => "For example: " & Sp & "."
                             & To_String (Fields (Info (I.Typ).First_Field)
                                            .Spelling));
      end if;
      if I.Typ /= Text_T then
         Diag.Error (E.Pos, Sp'Length, Sp & " is " & What_Is (I)
                     & ", so it can't be called.");
      end if;
      if Natural (E.Args.Length) /= 1 then
         Diag.Error (E.Pos, E.Len, "Take one character, like " & Sp
                     & " (1), or a part, like " & Sp & " (2 .. 5).");
      end if;
      declare
         Arg : constant Expr := E.Args (1);
      begin
         if Arg.Kind = E_Binary and then Arg.B_Op = T_DotDot then
            Require_Number (Arg.Left, "Where the part starts");
            Require_Number (Arg.Right, "Where the part ends");
            Arg.Typ := Integer_T;
            E.Mode := Call_Slice;
            E.Typ := Text_T;
         else
            Require_Number (Arg, "The position of a character");
            E.Mode := Call_Index;
            E.Typ := Character_T;
         end if;
      end;
   end Check_Text_Part;

   --  Whether a choice (a value or a range, in a case or after in) can be
   --  compared with a subject of type T.
   procedure Check_Choice (C : Expr; T : Type_Id; What : String) is
      Ends : constant Expr_Pair :=
        (if C.Kind = E_Binary and then C.B_Op = T_DotDot
         then (C.Left, C.Right) else (C, C));
   begin
      for Side of Ends loop
         declare
            V  : constant Type_Id := Check_Expr (Side);
            Ok : Boolean;
         begin
            case Info (T).Kind is
               when Char_Type | Text_Type | Bool_Type =>
                  Ok := Info (V).Kind = Info (T).Kind;
               when Enum_Type =>
                  Ok := V = T;
               when Record_Type =>
                  Ok := False;
               when Int_Type | Univ_Type =>
                  Ok := Is_Int (V)
                    and then (V = Univ_T or else T = Univ_T
                              or else Base (V) = Base (T));
               when Array_Type | Access_Type | Null_Type =>
                  Ok := False;
            end case;
            if not Ok then
               Diag.Error (Side.Pos, Side.Len, Show (Side) & " can't be "
                           & What & ": it is " & Kind_Words (V)
                           & (if Is_Int (V) and then Is_Int (T)
                              then " (" & A (V) & ")" else "")
                           & ", and the value being checked is "
                           & (if Is_Int (T) and then T /= Univ_T then A (T)
                              else Kind_Words (T)) & ".");
            end if;
         end;
      end loop;
      if C.Kind = E_Binary and then Info (T).Kind = Bool_Type then
         Diag.Error (C.Pos, C.Len, "True/False values don't have ranges.");
      end if;
      C.Typ := T;
   end Check_Choice;

   procedure Check_In (E : Expr) is
      T : constant Type_Id := Check_Expr (E.Subject);
   begin
      if Is_Aggregate (T) then
         Diag.Error (E.Subject.Pos, E.Subject.Len, "in checks a single "
                     & "value, but " & Show (E.Subject) & " is "
                     & Kind_Words (T) & ".");
      end if;
      for C of E.Choices loop
         Check_Choice (C, T, "compared with " & Show (E.Subject));
      end loop;
      E.In_Slot := Alloc_Slot;
      E.Typ := Boolean_T;
   end Check_In;

   --  Info.Size
   procedure Check_Select (E : Expr) is
      T  : constant Type_Id := Through (Check_Expr (E.Prefix));
      Fl : constant String := To_String (E.Field);
      Pr : constant String := Show (E.Prefix);
   begin
      if Info (T).Kind /= Record_Type then
         Diag.Error (E.Field_Pos - 1, E.Field_Len + 1, Pr & " is "
                     & (if Is_Int (T) or else Info (T).Kind = Enum_Type
                        then A (T) else Kind_Words (T))
                     & ", not a record, so it has no fields.");
      end if;
      for I in Info (T).First_Field .. Info (T).Last_Field loop
         if To_String (Fields (I).Name) = Fl then
            E.Field_Offset := Fields (I).Offset;
            E.Typ := Fields (I).Typ;
            return;
         end if;
      end loop;
      declare
         Names : Unbounded_String;
      begin
         for I in Info (T).First_Field .. Info (T).Last_Field loop
            if Names /= Null_Unbounded_String then
               Append (Names, (if I = Info (T).Last_Field then " and "
                               else ", "));
            end if;
            Append (Names, Fields (I).Spelling);
         end loop;
         Diag.Error (E.Field_Pos, E.Field_Len, "A" & A (T) (2 .. A (T)'Last)
                     & " has no field "
                     & "called " & To_String (E.Field_Spelling) & ".",
                     Explain => "Its fields are " & To_String (Names) & ".");
      end;
   end Check_Select;

   --  Info.Parts (3), or Info.Name (2) / Info.Name (1 .. 4) for text.
   procedure Check_Index (E : Expr) is
      T : constant Type_Id := Through (Check_Expr (E.Base_Of));
      P : constant Expr := E.Position;
   begin
      if T = Text_T then
         E.Of_Text := True;
         if P.Kind = E_Binary and then P.B_Op = T_DotDot then
            Require_Number (P.Left, "Where the part starts");
            Require_Number (P.Right, "Where the part ends");
            P.Typ := Integer_T;
            E.Typ := Text_T;
         else
            Require_Number (P, "The position of a character");
            E.Typ := Character_T;
         end if;
         return;
      end if;
      if not Is_Array (T) then
         Diag.Error (E.Pos, E.Len, Show (E.Base_Of) & " is "
                     & Kind_Words (T) & ", so it has no elements.");
      end if;
      if P.Kind = E_Binary and then P.B_Op = T_DotDot then
         Require_Number (P.Left, "Where the part starts");
         Require_Number (P.Right, "Where the part ends");
         P.Typ := Integer_T;
         E.Is_Slice := True;
         E.Typ := Family_Of (T);
         E.Temp := Alloc_Slot (24);
         return;
      end if;
      Check_Position (P, T, Show (E.Base_Of));
      E.Typ := Info (T).Elem;
   end Check_Index;

   --  new Node  /  new Bytes (0 .. N - 1)
   procedure Check_New (E : Expr) is
      Sp  : constant String := To_String (E.New_Spelling);
      Id  : constant Sym_Id := Lookup (To_String (E.New_Name));
      T   : Type_Id;
   begin
      if Id = No_Sym or else Sym (Id).Kind /= Type_Sym then
         Diag.Error (E.Pos, E.Len, "I don't know a type called " & Sp & ".");
      end if;
      T := Sym (Id).Typ;
      if Is_Unconstrained (T) then
         if E.New_Low = null then
            Diag.Error (E.Pos, E.Len, Sp & " can have any size, so new needs "
                        & "its positions.",
                        Hint => "For example: new " & Sp & " (0 .. N - 1)");
         end if;
         Require_Number (E.New_Low, "Where it starts");
         Require_Number (E.New_High, "Where it ends");
      elsif E.New_Low /= null then
         Diag.Error (E.Pos, E.Len, Sp & " has a fixed size, so new takes "
                     & "no positions.", Hint => "Write: new " & Sp);
      end if;
      --  Its type: the access type pointing at T.
      for X in 1 .. Natural (Types.Length) loop
         if Types (X).Kind = Access_Type and then Types (X).Designated = T then
            E.Typ := Type_Id (X);
            return;
         end if;
      end loop;
      Diag.Error (E.Pos, E.Len, "new makes " & A (T) & ", but no access type "
                  & "points at " & Type_Name (T) & ".",
                  Hint => "Declare one first, like: type " & Type_Name (T)
                          & "_Ptr is access " & Type_Name (T) & ";");
   end Check_New;

   function Check_Expr (E : Expr) return Type_Id is
   begin
      case E.Kind is
         when E_Int =>
            E.Typ := Univ_T;

         when E_Char =>
            E.Typ := Character_T;

         when E_Bool =>
            E.Typ := Boolean_T;

         when E_String =>
            E.Typ := Text_T;

         when E_Name =>
            declare
               S  : constant Sym_Id := Lookup (To_String (E.Name));
               Sp : constant String := To_String (E.Spelling);
            begin
               if S = No_Sym then
                  Unknown (E.Pos, E.Len, E.Name, E.Spelling);
               end if;
               declare
                  I : constant Sym_Info := Sym (S);
               begin
                  case I.Kind is
                     when Var_Sym | Const_Sym | Loop_Sym | Param_Sym =>
                        E.Sym := S;
                        E.Typ := I.Typ;
                     when Sub_Sym =>
                        --  A function with nothing passed in is called by
                        --  its name alone, as in Ada: Argument_Count.
                        if Sigs (I.Sub).Ret = No_Type then
                           Diag.Error (E.Pos, E.Len, Sp & " is a procedure, "
                                       & "so it doesn't give back a value.");
                        elsif not Sigs (I.Sub).Params.Is_Empty then
                           Diag.Error (E.Pos, E.Len, Sp & " needs "
                                       & Count_Words (Natural
                                           (Sigs (I.Sub).Params.Length))
                                       & " in brackets, like: " & Sp
                                       & " (...)");
                        end if;
                        E.Sym := S;
                        E.Typ := Sigs (I.Sub).Ret;
                        if E.Typ /= No_Type and then Is_Aggregate (E.Typ) then
                           E.Temp := Alloc_Slot (Info (E.Typ).Size);
                        end if;
                     when Type_Sym =>
                        Diag.Error (E.Pos, E.Len, Sp & " is a type, not a "
                                    & "value.",
                                    Hint => "To convert a value to it, write: "
                                            & Sp & " (X)");
                     when Builtin_Sym =>
                        Diag.Error (E.Pos, E.Len, Sp & " needs its values in "
                                    & "brackets: " & Sp & " (...)");
                  end case;
               end;
            end;

         when E_Call =>
            declare
               S    : constant Sym_Id := Lookup (To_String (E.Callee));
               Sp   : constant String := To_String (E.Callee_Spelling);
               Name : constant Natural := Sp'Length;
            begin
               if S = No_Sym then
                  Unknown (E.Pos, Name, E.Callee, E.Callee_Spelling);
               end if;
               declare
                  I : constant Sym_Info := Sym (S);
               begin
                  E.Target := S;
                  case I.Kind is
                     when Type_Sym =>
                        Check_Conversion (E, I);
                     when Sub_Sym =>
                        --  Length (Buffer): an array's length is known
                        --  when the program is built.
                        if To_String (E.Callee) = "length"
                          and then Diag.In_Prelude (I.Pos)
                          and then Natural (E.Args.Length) = 1
                          and then Is_Array (Through (Check_Expr (E.Args (1))))
                        then
                           E.Mode := Call_Builtin;
                           E.Typ := Natural_T;
                           return E.Typ;
                        end if;
                        --  Image (Kind): the name of an enumeration value.
                        if To_String (E.Callee) = "image"
                          and then Diag.In_Prelude (I.Pos)
                          and then Natural (E.Args.Length) = 1
                          and then Info (Check_Expr (E.Args (1))).Kind
                                   = Enum_Type
                        then
                           E.Mode := Call_Builtin;
                           E.Typ := Text_T;
                           return E.Typ;
                        end if;
                        if Sigs (I.Sub).Ret = No_Type then
                           Diag.Error (E.Pos, Name, Sp & " is a procedure, so "
                                       & "it doesn't give back a value.",
                                       Hint => "Call it on its own line "
                                               & "instead: " & Show (E)
                                               & ";");
                        end if;
                        Check_Args (E, I);
                        E.Mode := Call_Sub;
                        E.Typ := Sigs (I.Sub).Ret;
                        if Is_Aggregate (E.Typ) then
                           E.Temp := Alloc_Slot (Info (E.Typ).Size);
                        end if;
                     when Builtin_Sym =>
                        Check_Builtin (E, I, Statement => False);
                     when Var_Sym | Const_Sym | Loop_Sym | Param_Sym =>
                        Check_Text_Part (E, I);
                  end case;
               end;
            end;

         when E_Unary =>
            declare
               T : constant Type_Id := Check_Expr (E.Operand);
            begin
               if E.U_Op = T_Minus then
                  if not Is_Int (T) then
                     Diag.Error (E.Pos, E.Len, "Only numbers can be made "
                                 & "negative, but this is " & Kind_Words (T)
                                 & ".");
                  end if;
                  E.Typ := Base (T);
               elsif Is_Int (T) then
                  E.Typ := Base (T);  --  bit by bit: every bit flipped
               else
                  if T /= Boolean_T then
                     Diag.Error (E.Pos, E.Len, "not works on True/False "
                                 & "values and numbers, but this is "
                                 & Kind_Words (T) & ".",
                                 Hint => (if Is_Int (T)
                                          then "To make a number negative, "
                                               & "use -"
                                          else ""));
                  end if;
                  E.Typ := Boolean_T;
               end if;
            end;

         when E_Binary =>
            Check_Binary (E);

         when E_In =>
            Check_In (E);

         when E_Select =>
            Check_Select (E);

         when E_Index =>
            Check_Index (E);

         when E_Null =>
            E.Typ := Null_T;

         when E_New =>
            Check_New (E);

         when E_Deref =>
            declare
               T : constant Type_Id := Check_Expr (E.Pointer);
            begin
               if not Is_Access (T) then
                  Diag.Error (E.Pos, E.Len, ".all needs an access value, but "
                              & Show (E.Pointer) & " is " & Kind_Words (T)
                              & ".");
               end if;
               E.Typ := Info (T).Designated;
            end;
      end case;
      return E.Typ;
   end Check_Expr;

   --  Statements --------------------------------------------------------

   procedure Check_Stmts (L : Stmt_Vectors.Vector);

   procedure Check_Case (S : Stmt) is
      T : constant Type_Id := Check_Expr (S.Selector);
      type Span is record
         Low, High : Long_Long_Integer;
         Pos       : Positive;
      end record;
      package Span_Vectors is new Ada.Containers.Vectors (Positive, Span);
      Seen : Span_Vectors.Vector;
      Lo, Hi : Long_Long_Integer;

      function Static (E : Expr) return Long_Long_Integer is
         V : Long_Long_Integer;
      begin
         if E.Kind = E_Char then
            return E.Char_Value;
         elsif E.Kind = E_Name and then E.Sym /= No_Sym
           and then Sym (E.Sym).Literal
         then
            return Sym (E.Sym).Value;
         elsif Static_Value (E, V) then
            return V;
         end if;
         Diag.Error (E.Pos, E.Len, "A choice in a case must be written out, "
                     & "like 5 or 'a' or 1 .. 9.",
                     Explain => "Aegis checks when the program is built that "
                                & "every value is handled exactly once," & LF
                                & "so it needs to know each choice then.");
      end Static;

      function Show_Value (V : Long_Long_Integer) return String is
        (if Info (T).Kind = Enum_Type
         then To_String (Sym (Sym_Id (Info (T).First_Field
                                       + Natural (V))).Spelling)
         elsif Info (T).Kind = Char_Type
         then (if Is_Alphanumeric (Character'Val (V))
                 and then V < 128
               then "'" & Character'Val (V) & "'"
               else "Character (" & Diag.Image (V) & ")")
         else Diag.Image (V));

      function Show_Span (L, H : Long_Long_Integer) return String is
        (if L = H then Show_Value (L)
         else Show_Value (L) & " .. " & Show_Value (H));
   begin
      if Info (T).Kind not in Int_Type | Univ_Type | Char_Type | Enum_Type then
         Diag.Error (S.Selector.Pos, S.Selector.Len, "A case chooses between "
                     & "numbers, characters or the values of an enumeration, "
                     & "but this is "
                     & Kind_Words (T) & ".",
                     Hint => (if T = Boolean_T then "Use if ... else instead."
                              elsif T = Text_T then "Use if ... elsif ... "
                                   & "instead: if " & Show (S.Selector)
                                   & " = ""..."" then"
                              else ""));
      end if;
      for L of S.Choices loop
         for C of L loop
            Check_Choice (C, T, "a choice here");
            if C.Kind = E_Binary then
               Lo := Static (C.Left);
               Hi := Static (C.Right);
               if Lo > Hi then
                  Diag.Error (C.Pos, C.Len, "This range is empty: "
                              & Show_Value (Lo) & " comes after "
                              & Show_Value (Hi) & ".");
               end if;
            else
               Lo := Static (C);
               Hi := Lo;
            end if;
            if Lo < Info (T).Low or else Hi > Info (T).High then
               Diag.Error (C.Pos, C.Len, Show (S.Selector) & " can never be "
                           & Show_Span (Lo, Hi) & ".",
                           Explain => Show (S.Selector) & " is " & A (T)
                                      & ", which holds " & Range_Text (T)
                                      & ".");
            end if;
            for Old of Seen loop
               if Lo <= Old.High and then Hi >= Old.Low then
                  Diag.Error (C.Pos, C.Len, Show_Span
                                (Long_Long_Integer'Max (Lo, Old.Low),
                                 Long_Long_Integer'Min (Hi, Old.High))
                              & " is already handled, on line "
                              & Line (Old.Pos) & ".",
                              Explain => "In a case, every value is "
                                         & "handled exactly once.");
               end if;
            end loop;
            Seen.Append (Span'(Lo, Hi, C.Pos));
         end loop;
      end loop;

      if not S.Has_Others then
         --  Every value must be handled: walk up from the lowest.
         declare
            Next : Long_Long_Integer := Info (T).Low;
            Done : Boolean := False;
            Best : Natural;
         begin
            while not Done loop
               Best := 0;
               for I in 1 .. Natural (Seen.Length) loop
                  if Seen (I).Low <= Next and then Seen (I).High >= Next then
                     Best := I;
                  end if;
               end loop;
               if Best = 0 then
                  declare
                     Gap_End : Long_Long_Integer := Info (T).High;
                  begin
                     for Sp of Seen loop
                        if Sp.Low > Next and then Sp.Low - 1 < Gap_End then
                           Gap_End := Sp.Low - 1;
                        end if;
                     end loop;
                     Diag.Error (S.Pos, S.Len, "This case doesn't handle "
                                 & "every value " & Show (S.Selector)
                                 & " can have.",
                                 Explain => "Nothing here handles "
                                            & Show_Span (Next, Gap_End) & ".",
                                 Hint => "Add the missing choices, or end "
                                         & "with: when others => null;");
                  end;
               end if;
               if Seen (Best).High = Info (T).High then
                  Done := True;
               else
                  Next := Seen (Best).High + 1;
               end if;
            end loop;
         end;
      end if;

      S.Sel_Slot := Alloc_Slot;
      for B of S.Alts loop
         Check_Stmts (B);
      end loop;
      Check_Stmts (S.Others_Part);
   end Check_Case;

   procedure Check_Stmt (S : Stmt) is
   begin
      case S.Kind is
         when S_Assign =>
            declare
               Id : constant Sym_Id := Lookup (To_String (S.Target));
               Sp : constant String := To_String (S.Target_Spelling);
            begin
               if Id = No_Sym then
                  Unknown (S.Pos, S.Len, S.Target, S.Target_Spelling);
               end if;
               declare
                  I     : constant Sym_Info := Sym (Id);
                  Dummy : Type_Id;
               begin
                  --  Changing what an access value points at doesn't change
                  --  the access value itself, constant or not.
                  if S.Path /= null and then Is_Access (I.Typ) then
                     goto Ok;
                  end if;
                  case I.Kind is
                     when Var_Sym =>
                        null;
                     when Const_Sym =>
                        Diag.Error (S.Pos, S.Len, Sp & " is a constant, so it "
                                    & "can't be changed.",
                                    Explain => "It is declared on line "
                                               & Line (I.Pos) & ".",
                                    Hint => "If it needs to change, declare "
                                            & "it without the word constant.");
                     when Loop_Sym =>
                        Diag.Error (S.Pos, S.Len, Sp & " is the loop counter, "
                                    & "so it can't be changed inside the "
                                    & "loop.",
                                    Hint => "The for loop moves it on by "
                                            & "itself each time round.");
                     when Param_Sym =>
                        if I.By_Ref then
                           goto Ok;  --  in out: the caller's own variable
                        end if;
                        Diag.Error (S.Pos, S.Len, Sp & " was passed in to "
                                    & To_String (Cur_Name) & ", so it can't "
                                    & "be changed here.",
                                    Hint => "Copy it into a variable first, "
                                            & "for example: My_" & Sp & " : "
                                            & Type_Name (I.Typ) & " := " & Sp
                                            & ";");
                     when Sub_Sym | Type_Sym | Builtin_Sym =>
                        Diag.Error (S.Pos, S.Len, Sp & " is " & What_Is (I)
                                    & ", not a variable, so it can't be "
                                    & "given a value.");
                  end case;
                  <<Ok>>
                  S.Target_Sym := Id;
                  Dummy := Check_Expr (S.Value);
                  if S.Path = null then
                     Require_Fits (I.Typ, S.Value, Sp);
                  else
                     --  Buffer (I) := ...;  Info.Size := ...;
                     Dummy := Check_Expr (S.Path);
                     if not Writable (S.Path) then
                        Diag.Error (S.Path.Pos, S.Path.Len, "Only a part of "
                                    & "an array or a record can be changed "
                                    & "like this.",
                                    Explain => (if (S.Path.Kind = E_Call
                                                    and then S.Path.Mode
                                                      in Call_Index
                                                       | Call_Slice)
                                                  or else (S.Path.Kind
                                                             = E_Index
                                                           and then S.Path
                                                             .Of_Text)
                                                then "Text never changes once "
                                                     & "made; build a new one "
                                                     & "with & instead."
                                                else Show (S.Path) & " isn't "
                                                     & "part of an array or "
                                                     & "a record."));
                     end if;
                     Require_Fits (S.Path.Typ, S.Value, Show (S.Path));
                  end if;
               end;
            end;

         when S_Call =>
            declare
               E  : constant Expr := S.Call;
               Sp : constant String := To_String (E.Callee_Spelling);
               Id : constant Sym_Id := Lookup (To_String (E.Callee));
            begin
               if Id = No_Sym then
                  Unknown (E.Pos, Sp'Length, E.Callee, E.Callee_Spelling);
               end if;
               declare
                  I : constant Sym_Info := Sym (Id);
               begin
                  E.Target := Id;
                  if I.Kind = Builtin_Sym then
                     Check_Builtin (E, I, Statement => True);
                     return;
                  end if;
                  if I.Kind /= Sub_Sym then
                     Diag.Error (E.Pos, Sp'Length, Sp & " is " & What_Is (I)
                                 & ", so it can't be called.");
                  end if;
                  if Sigs (I.Sub).Ret /= No_Type then
                     Diag.Error (E.Pos, E.Len, Sp & " gives back a value, so "
                                 & "that value needs to be used.",
                                 Hint => "For example: Result := " & Show (E)
                                         & ";");
                  end if;
                  E.Mode := Call_Sub;
                  Check_Args (E, I);
               end;
            end;

         when S_If =>
            for C of S.Conds loop
               Require_Bool (C, "An if");
            end loop;
            for B of S.Branches loop
               Check_Stmts (B);
            end loop;
            Check_Stmts (S.Else_Part);

         when S_While =>
            if S.While_Cond /= null then
               Require_Bool (S.While_Cond, "A while loop");
            end if;
            Loop_Depth := Loop_Depth + 1;
            Check_Stmts (S.While_Body);
            Loop_Depth := Loop_Depth - 1;

         when S_For =>
            declare
               L : constant Type_Id := Check_Expr (S.Low);
               H : constant Type_Id := Check_Expr (S.High);
               T : Type_Id;
            begin
               for Side of Expr_Pair'(S.Low, S.High) loop
                  if not Is_Int (Side.Typ) then
                     Diag.Error (Side.Pos, Side.Len, "A for loop counts with "
                                 & "whole numbers, but this is "
                                 & Kind_Words (Side.Typ) & ".");
                  end if;
               end loop;
               if L = Univ_T and then H = Univ_T then
                  T := Integer_T;
               elsif L = Univ_T then
                  T := H;
               elsif H = Univ_T or else Base (L) = Base (H) then
                  T := L;
               else
                  Diag.Error (S.High.Pos, S.High.Len, "The two ends of this "
                              & "range are different number types.",
                              Explain => Show (S.Low) & " is " & A (L)
                                         & " and " & Show (S.High) & " is "
                                         & A (H) & ".",
                              Hint => "Convert one of them, for example: "
                                      & Type_Name (L) & " (" & Show (S.High)
                                      & ")");
               end if;
               Open_Scope;
               S.Var_Sym := Declare_Sym
                 (S.Var,
                  (Kind => Loop_Sym, Spelling => S.Var_Spelling, Typ => T,
                   Offset => Alloc_Slot, Global => False, Sub => 0,
                   Op => Op_None, Pos => S.Var_Pos, Builtin => False, By_Ref => False, others => <>),
                  S.Var_Len);
               S.Hi_Slot := Alloc_Slot;
               Loop_Depth := Loop_Depth + 1;
               Check_Stmts (S.For_Body);
               Loop_Depth := Loop_Depth - 1;
               Close_Scope;
            end;

         when S_Return =>
            declare
               Ret   : constant Type_Id := Sigs (Cur_Sub).Ret;
               Sp    : constant String := To_String (Cur_Name);
               Dummy : Type_Id;
            begin
               if Ret = No_Type then
                  if S.Result /= null then
                     Diag.Error (S.Result.Pos, S.Result.Len, Sp & " is a "
                                 & "procedure, so return can't give back a "
                                 & "value.",
                                 Hint => "To give back a value, make it a "
                                         & "function: function " & Sp
                                         & " return Integer is");
                  end if;
               else
                  if S.Result = null then
                     Diag.Error (S.Pos, S.Len, Sp & " is a function, so "
                                 & "return needs a value, like: return X;");
                  end if;
                  Dummy := Check_Expr (S.Result);
                  Require_Fits (Ret, S.Result, "the result of " & Sp);
               end if;
            end;

         when S_Print =>
            for It of S.Items loop
               if Is_Aggregate (Check_Expr (It)) then
                  Diag.Error (It.Pos, It.Len, Cap ("the " & Without_Article
                                (Kind_Words (It.Typ))) & " can't be printed "
                              & "at once.",
                              Hint => (if Is_Array (It.Typ)
                                       then "Print its elements one at a "
                                            & "time, in a for loop."
                                       else "Print its fields one at a "
                                            & "time."));
               end if;
            end loop;

         when S_Case =>
            Check_Case (S);

         when S_Exit =>
            if Loop_Depth = 0 then
               Diag.Error (S.Pos, S.Len,
                           "exit can only be used inside a loop.");
            end if;
            if S.Exit_Cond /= null then
               Require_Bool (S.Exit_Cond, "exit when");
            end if;

         when S_Null =>
            null;
      end case;
   end Check_Stmt;

   procedure Check_Stmts (L : Stmt_Vectors.Vector) is
   begin
      for S of L loop
         Check_Stmt (S);
      end loop;
   end Check_Stmts;

   --  Declarations, global or inside a subprogram.
   procedure Check_Decl (D : in out Var_Decl; Global : Boolean) is
      T     : constant Type_Id := Resolve_Type (D.Type_Name, D.Type_Spelling,
                                                D.Type_Pos, D.Type_Len);
      Size  : constant Natural := Info (T).Size;
      Dummy : Type_Id;
   begin
      if Is_Unconstrained (T) then
         Diag.Error (D.Type_Pos, D.Type_Len, Type_Name (T) & " can have any "
                     & "size, so a variable needs it sized.",
                     Hint => "Use a subtype with positions, like: subtype "
                             & "Block is " & Type_Name (T) & " (0 .. 4095); "
                             & "or make one with new.");
      end if;
      if not Global and then Size > 1_048_576 then
         Diag.Error (D.Pos, D.Len, To_String (D.Spelling) & " is too big to "
                     & "keep inside a procedure (" & Diag.Image
                       (Long_Long_Integer (Size)) & " bytes).",
                     Explain => "Each procedure's variables share a small "
                                & "space, up to 1 megabyte.",
                     Hint => "Declare it outside every procedure instead, "
                             & "as a global variable.");
      end if;
      if D.Init /= null then
         Dummy := Check_Expr (D.Init);
         Require_Fits (T, D.Init, To_String (D.Spelling));
      end if;
      D.Sym := Declare_Sym
        (D.Name,
         (Kind => (if D.Is_Constant then Const_Sym else Var_Sym),
          Spelling => D.Spelling, Typ => T,
          Offset => (if Global then Alloc_Global (Size)
                     else Alloc_Slot (Size)),
          Global => Global, Sub => 0, Op => Op_None, Pos => D.Pos,
          Builtin => False, By_Ref => False, others => <>),
         D.Len);
   end Check_Decl;

   --  The whole program -------------------------------------------------

   function C_Bits (T : Type_Id) return Natural is
      I : constant Type_Info := Info (T);
   begin
      if I.Kind = Bool_Type then
         return 1;
      elsif I.Kind in Int_Type | Char_Type | Enum_Type
        and then Base (T) /= Address_T
        and then ((I.Low >= -2**31 and then I.High <= 2**31 - 1)
                  or else (I.Low >= 0 and then I.High <= 2**32 - 1))
      then
         return 32;
      end if;
      return 64;
   end C_Bits;

   --  What a C program can pass in or get back: a number, a Boolean, a
   --  Character, an enumeration value or an Address - one register each.
   function C_Can_Pass (T : Type_Id) return Boolean is
     (Base (T) = Address_T
      or else Info (T).Kind in Int_Type | Bool_Type | Char_Type | Enum_Type);

   procedure Check_Exports (P : in out Program) is
   begin
      for E of P.Exports loop
         declare
            S : constant Sym_Id :=
              (if E.Is_Data then No_Sym else Lookup (To_String (E.Name)));
         begin
            if E.Unlocked and E.Variadic then
               Diag.Error (E.Pos, E.Len, "An export can't be both variadic and "
                           & "unlocked.",
                           Explain => "A variadic export keeps its caller's "
                           & "values where the library lock protects them.");
            end if;
            if E.Is_Data then
               null;              --  a number C programs read: nothing to check
            elsif S = No_Sym or else Sym (S).Kind /= Sub_Sym then
               Diag.Error (E.Pos, E.Len, "There is no procedure or function "
                           & "called " & To_String (E.Spelling) & " to export.");
            else
               E.Sub := Sym (S).Sub;
               declare
                  G : constant Sig_Info := Sigs (E.Sub);
               begin
                  if Natural (G.Params.Length) > 6 then
                     Diag.Error (E.Pos, E.Len, "A C program can pass at most "
                                 & "six values to an exported subprogram.");
                  end if;
                  for J in 1 .. Natural (G.Params.Length) loop
                     if not C_Can_Pass (G.Params (J))
                       or else Param_By_Ref (E.Sub, J)
                     then
                        Diag.Error (E.Pos, E.Len, "A C program can't pass "
                                    & Param_Name (E.Sub, J) & " to "
                                    & To_String (E.Spelling) & ".",
                                    Explain => "Exported subprograms take "
                                    & "numbers, Booleans, Characters and "
                                    & "Addresses (not in out, text, arrays or "
                                    & "records). A C string comes in as an "
                                    & "Address.");
                     end if;
                  end loop;
                  if G.Ret /= No_Type and then not C_Can_Pass (G.Ret) then
                     Diag.Error (E.Pos, E.Len, To_String (E.Spelling)
                                 & " gives back something a C program can't "
                                 & "take.",
                                 Explain => "Give back a number, a Boolean, a "
                                 & "Character or an Address (for text, the "
                                 & "address of its bytes).");
                  end if;
               end;
            end if;
            for F of P.Exports loop
               if F.C_Name = E.C_Name and then F.Pos < E.Pos then
                  Diag.Error (E.C_Pos, E.C_Len, "This name is exported twice.");
               end if;
            end loop;
         end;
      end loop;
   end Check_Exports;

   procedure Analyze (P : in out Program) is
      Dummy : Type_Id;
      S     : Sym_Id;
      pragma Unreferenced (S);  --  only the name check in Declare_Sym matters

      procedure Builtin_Type (Name : String; T : Type_Id) is
      begin
         S := Declare_Sym (To_Unbounded_String (To_Lower (Name)),
                           (Kind => Type_Sym,
                            Spelling => To_Unbounded_String (Name),
                            Typ => T, Offset => 0, Global => False, Sub => 0,
                            Op => Op_None, Pos => 1, Builtin => True, By_Ref => False, others => <>),
                           0);
      end Builtin_Type;

      procedure Builtin_Op_Sym (Name : String; Op : Builtin_Op) is
      begin
         S := Declare_Sym (To_Unbounded_String (To_Lower (Name)),
                           (Kind => Builtin_Sym,
                            Spelling => To_Unbounded_String (Name),
                            Typ => No_Type, Offset => 0, Global => False,
                            Sub => 0, Op => Op, Pos => 1, Builtin => True, By_Ref => False, others => <>),
                           0);
      end Builtin_Op_Sym;

   begin
      Cur_Package := Null_Unbounded_String;
      Types.Clear;
      Syms.Clear;
      Scopes.Clear;
      Sigs.Clear;
      Globals := 0;
      Open_Scope;

      --  The order matters: these are Integer_T .. Address_T.
      Dummy := Add_Type ("Integer", Int_Type, Min, Max);
      Dummy := Add_Type ("Boolean", Bool_Type, 0, 1);
      Dummy := Add_Type ("number", Univ_Type, Min, Max);
      Dummy := Add_Type ("Text", Text_Type, 0, 0);
      Dummy := Add_Type ("Character", Char_Type, 0, 255);
      Dummy := Add_Type ("Address", Int_Type, Min, Max);
      Builtin_Type ("Integer", Integer_T);
      Builtin_Type ("Boolean", Boolean_T);
      Builtin_Type ("Text", Text_T);
      Builtin_Type ("Character", Character_T);
      Builtin_Type ("Address", Address_T);
      Natural_T := Add_Type ("Natural", Int_Type, 0, Max, Integer_T);
      Null_T := Add_Type ("null", Null_Type, 0, 0);
      Builtin_Type ("Natural", Natural_T);
      Builtin_Type ("Positive",
                    Add_Type ("Positive", Int_Type, 1, Max, Integer_T));
      Builtin_Type ("I8", Add_Type ("I8", Int_Type, -2**7, 2**7 - 1));
      Builtin_Type ("I16", Add_Type ("I16", Int_Type, -2**15, 2**15 - 1));
      Builtin_Type ("I32", Add_Type ("I32", Int_Type, -2**31, 2**31 - 1));
      Builtin_Type ("I64", Add_Type ("I64", Int_Type, Min, Max));
      Builtin_Type ("U8", Add_Type ("U8", Int_Type, 0, 2**8 - 1));
      Builtin_Type ("U16", Add_Type ("U16", Int_Type, 0, 2**16 - 1));
      Builtin_Type ("U32", Add_Type ("U32", Int_Type, 0, 2**32 - 1));

      Builtin_Op_Sym ("Unchecked_Peek_8", Op_Peek_8);
      Builtin_Op_Sym ("Unchecked_Peek_64", Op_Peek_64);
      Builtin_Op_Sym ("Unchecked_Poke_8", Op_Poke_8);
      Builtin_Op_Sym ("Unchecked_Poke_64", Op_Poke_64);
      Builtin_Op_Sym ("Unchecked_Copy", Op_Copy);
      Builtin_Op_Sym ("Unchecked_Syscall", Op_Syscall);
      Builtin_Op_Sym ("Unchecked_Firmware_Call", Op_Firmware_Call);
      Builtin_Op_Sym ("Unchecked_Jump", Op_Jump);
      Builtin_Op_Sym ("Unchecked_C_Call", Op_C_Call);
      Builtin_Op_Sym ("Unchecked_Address", Op_Address_Of);
      Builtin_Op_Sym ("Unchecked_Text", Op_Text_At);
      Builtin_Op_Sym ("Read_Bytes", Op_Read_Bytes);
      Builtin_Op_Sym ("Write_Bytes", Op_Write_Bytes);
      Builtin_Op_Sym ("Shift_Left", Op_Shift_Left);
      Builtin_Op_Sym ("Write_All", Op_Write_All);
      Builtin_Op_Sym ("Free", Op_Free);
      Builtin_Op_Sym ("Unchecked_Zero", Op_Zero);
      Builtin_Op_Sym ("First", Op_First);
      Builtin_Op_Sym ("Last", Op_Last);
      Builtin_Op_Sym ("Shift_Right", Op_Shift_Right);

      for D of P.Types loop
         Cur_Package := D.Pkg;
         if D.Low > D.High then
            Diag.Error (D.Range_Pos, D.Range_Len, "This range is empty: "
                        & Diag.Image (D.Low) & " is bigger than "
                        & Diag.Image (D.High) & ".",
                        Hint => "Put the smaller number first, like: "
                                & "range 0 .. 100");
         end if;
         if D.Is_Array then
            declare
               E     : constant Type_Id :=
                 Resolve_Type (D.Elem_Name, D.Elem_Spelling, D.Elem_Pos,
                               D.Elem_Len);
               EI    : constant Type_Info := Info (E);
               Count : constant Long_Long_Integer := D.High - D.Low + 1;
               T     : Type_Id;
            begin
               if EI.Size = 0 or else Is_Unconstrained (E) then
                  Diag.Error (D.Elem_Pos, D.Elem_Len, "An array's elements "
                              & "need a fixed size, but " & Type_Name (E)
                              & " can have any size.");
               end if;
               T := Add_Type (To_String (D.Spelling), Array_Type, D.Low,
                              D.High);
               Types (Positive (T)).Elem := E;
               if D.Unconstrained then
                  Types (Positive (T)).Unconstrained := True;
                  Types (Positive (T)).Index :=
                    Resolve_Type (D.Index_Name, D.Index_Spelling, D.Index_Pos,
                                  D.Index_Len);
                  Types (Positive (T)).Low := Info (Types (Positive (T)).Index).Low;
                  Types (Positive (T)).High :=
                    Info (Types (Positive (T)).Index).High;
               end if;
               --  Small values (U8, Character, ...) take a byte each, so
               --  an array of them is a buffer the kernel can fill.
               Types (Positive (T)).Elem_Size :=
                 (if EI.Kind in Char_Type | Bool_Type
                    or else (EI.Kind in Int_Type | Enum_Type
                             and then EI.Low >= 0 and then EI.High <= 255)
                  then 1
                  else EI.Size);
               if not D.Unconstrained
                 and then Count > 2**30 / Long_Long_Integer
                                         (Types (Positive (T)).Elem_Size)
               then
                  Diag.Error (D.Range_Pos, D.Range_Len, "This array would be "
                              & "too big: the most Aegis allows is a "
                              & "gigabyte.");
               end if;
               if D.Unconstrained then
                  Types (Positive (T)).Size := 0;   --  no variables of it
                  Types (Positive (T)).Family := T;
               else
                  Types (Positive (T)).Size :=
                    Natural (Count) * Types (Positive (T)).Elem_Size;
                  --  Its parts belong to an any-size twin of it.
                  declare
                     Twin : constant Type_Id :=
                       Add_Type (To_String (D.Spelling), Array_Type, Min, Max);
                  begin
                     Types (Positive (Twin)).Elem := E;
                     Types (Positive (Twin)).Elem_Size :=
                       Types (Positive (T)).Elem_Size;
                     Types (Positive (Twin)).Unconstrained := True;
                     Types (Positive (Twin)).Index := Integer_T;
                     Types (Positive (Twin)).Size := 0;
                     Types (Positive (Twin)).Family := Twin;
                     Types (Positive (T)).Family := Twin;
                  end;
               end if;
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False, others => <>),
                  D.Len);
            end;
            goto Next_Type;
         end if;
         if D.Is_Subtype then
            --  subtype Block is Bytes (0 .. 4095);
            declare
               P : constant Type_Id :=
                 Resolve_Type (D.Parent_Name, D.Parent_Spelling, D.Parent_Pos,
                               D.Parent_Len);
               T : Type_Id;
            begin
               if not Is_Unconstrained (P) then
                  Diag.Error (D.Parent_Pos, D.Parent_Len, "A subtype with "
                              & "positions is part of an array type of any "
                              & "size, but " & Type_Name (P) & " isn't one.");
               end if;
               if D.Low < Info (P).Low or else D.High > Info (P).High then
                  Diag.Error (D.Range_Pos, D.Range_Len, "These positions are "
                              & "outside " & Type_Name (P) & "'s.");
               end if;
               T := Add_Type (To_String (D.Spelling), Array_Type, D.Low,
                              D.High);
               Types (Positive (T)).Elem := Info (P).Elem;
               Types (Positive (T)).Elem_Size := Info (P).Elem_Size;
               Types (Positive (T)).Family := P;
               Types (Positive (T)).Size :=
                 Natural (Long_Long_Integer'Max (0, D.High - D.Low + 1))
                 * Info (P).Elem_Size;
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False,
                   others => <>),
                  D.Len);
            end;
            goto Next_Type;
         end if;
         if D.Is_Access then
            declare
               T : constant Type_Id :=
                 Add_Type (To_String (D.Spelling), Access_Type, 0, 0);
            begin
               Types (Positive (T)).Designated :=
                 Resolve_Type (D.Parent_Name, D.Parent_Spelling, D.Parent_Pos,
                               D.Parent_Len);
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False,
                   others => <>),
                  D.Len);
            end;
            goto Next_Type;
         end if;
         if D.Is_Record then
            declare
               T      : constant Type_Id :=
                 Add_Type (To_String (D.Spelling), Record_Type, 0, 0);
               Offset : Natural := 0;
            begin
               Types (Positive (T)).First_Field := Fields.Last_Index + 1;
               for F of D.Fields loop
                  declare
                     FT : constant Type_Id :=
                       Resolve_Type (F.Type_Name, F.Type_Spelling, F.Type_Pos,
                                     F.Type_Len);
                  begin
                     if FT = T then
                        Diag.Error (F.Type_Pos, F.Type_Len, "A record can't "
                                    & "hold itself.");
                     end if;
                     for I in Types (Positive (T)).First_Field
                              .. Fields.Last_Index
                     loop
                        if Fields (I).Name = F.Name then
                           Diag.Error (F.Pos, F.Len, "This record already "
                                       & "has a field called "
                                       & To_String (F.Spelling) & ".");
                        end if;
                     end loop;
                     Fields.Append (Field_Info'(F.Name, F.Spelling, FT,
                                                Offset));
                     Offset := Offset + (Info (FT).Size + 7) / 8 * 8;
                  end;
               end loop;
               Types (Positive (T)).Last_Field := Fields.Last_Index;
               Types (Positive (T)).Size := Offset;
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False,
                   others => <>),
                  D.Len);
            end;
            goto Next_Type;
         end if;
         if D.Is_Enum then
            declare
               T : constant Type_Id :=
                 Add_Type (To_String (D.Spelling), Enum_Type, 0,
                           Long_Long_Integer (D.Literals.Length) - 1);
               V : Long_Long_Integer := 0;
            begin
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False,
                   others => <>),
                  D.Len);
               Types (Positive (T)).First_Field := Syms.Last_Index + 1;
               for L of D.Literals loop
                  S := Declare_Sym
                    (L.Text,
                     (Kind => Const_Sym, Spelling => L.Spelling, Typ => T,
                      Offset => 0, Global => False, Sub => 0, Op => Op_None,
                      Pos => L.Pos, Builtin => False, Literal => True,
                      Value => V, By_Ref => False),
                     L.Len);
                  V := V + 1;
               end loop;
               Types (Positive (T)).Last_Field := Syms.Last_Index;
            end;
            goto Next_Type;
         end if;
         if D.Modulus > 0 then
            declare
               T : constant Type_Id :=
                 Add_Type (To_String (D.Spelling), Int_Type, D.Low, D.High);
            begin
               Types (Positive (T)).Modulus := D.Modulus;
               S := Declare_Sym
                 (D.Name,
                  (Kind => Type_Sym, Spelling => D.Spelling, Typ => T,
                   Offset => 0, Global => False, Sub => 0, Op => Op_None,
                   Pos => D.Pos, Builtin => False, By_Ref => False,
                   others => <>),
                  D.Len);
            end;
            goto Next_Type;
         end if;
         S := Declare_Sym
           (D.Name,
            (Kind => Type_Sym, Spelling => D.Spelling,
             Typ => Add_Type (To_String (D.Spelling), Int_Type, D.Low, D.High),
             Offset => 0, Global => False, Sub => 0, Op => Op_None,
             Pos => D.Pos, Builtin => False, By_Ref => False, others => <>),
            D.Len);
         <<Next_Type>>
      end loop;

      --  Every procedure and function is known before any body is
      --  checked, so they can call each other in any order.
      declare
         Index : Natural := 0;
      begin
         for Sub of P.Subs loop
            Index := Index + 1;
            Cur_Package := Sub.Pkg;
            declare
               Sig : Sig_Info;
            begin
               for Prm of Sub.Params loop
                  Sig.Params.Append (Resolve_Type (Prm.Type_Name,
                                                   Prm.Type_Spelling,
                                                   Prm.Type_Pos,
                                                   Prm.Type_Len));
                  Sig.Names.Append (Prm.Spelling);
                  Sig.Refs.Append (Prm.By_Ref);
               end loop;
               if Sub.Is_Function then
                  Sig.Ret := Resolve_Type (Sub.Return_Name,
                                           Sub.Return_Spelling,
                                           Sub.Return_Pos, Sub.Return_Len);
                  if Is_Unconstrained (Sig.Ret) then
                     Diag.Error (Sub.Return_Pos, Sub.Return_Len, "A function "
                                 & "can't give back an array of any size yet.",
                                 Hint => "Give back a sized one, or an access "
                                         & "value pointing at one.");
                  end if;
               end if;
               Sigs.Append (Sig);
            end;
            Sub.Sym := Declare_Sym
              (Sub.Name,
               (Kind => Sub_Sym, Spelling => Sub.Spelling, Typ => No_Type,
                Offset => 0, Global => False, Sub => Index, Op => Op_None,
                Pos => Sub.Pos, Builtin => False, By_Ref => False, others => <>),
               Sub.Len);
         end loop;
      end;

      for D of P.Globals loop
         Cur_Package := D.Pkg;
         Check_Decl (D, Global => True);
      end loop;
      Cur_Package := Null_Unbounded_String;

      declare
         M : constant Sym_Id := Lookup ("main");
      begin
         if Library_Mode then
            Check_Exports (P);
         elsif not P.Exports.Is_Empty then
            Diag.Error (P.Exports (1).Pos, P.Exports (1).Len,
                        "Only a library exports names.",
                        Explain => "Build it as one:  aegis build --library "
                                   & "libname.so.1 FILE.aeg");
         elsif M = No_Sym or else Sym (M).Kind /= Sub_Sym then
            Diag.Error (Diag.User_Start, 0,
                        "This program has no procedure called Main.",
                        Explain => "Every Aegis program starts at a "
                                   & "procedure called Main:" & LF & LF
                                   & "   procedure Main is" & LF
                                   & "   begin" & LF
                                   & "      Print (""Hello"");" & LF
                                   & "   end Main;");
         elsif Sigs (Sym (M).Sub).Ret /= No_Type
           or else not Sigs (Sym (M).Sub).Params.Is_Empty
         then
            Diag.Error (Sym (M).Pos, 4, "Main must be a procedure with no "
                        & "values passed in, like: procedure Main is");
         end if;
      end;

      declare
         Index : Natural := 0;
      begin
         for Sub of P.Subs loop
            Index := Index + 1;
            Cur_Sub := Index;
            Cur_Name := Sub.Spelling;
            Cur_Package := Sub.Pkg;
            Next_Slot := 0;
            Loop_Depth := 0;
            Open_Scope;
            declare
               N : constant Natural := Natural (Sub.Params.Length);
               J : Natural := 0;
            begin
               for Prm of Sub.Params loop
                  J := J + 1;
                  Prm.Sym := Declare_Sym
                    (Prm.Name,
                     (Kind => Param_Sym, Spelling => Prm.Spelling,
                      Typ => Sigs (Index).Params (J),
                      Offset => 16 + Param_Offset_Extra (Index) + 8 * (N - J),
                      Global => False, Sub => 0,
                      Op => Op_None, Pos => Prm.Pos, Builtin => False,
                      By_Ref => Prm.By_Ref, others => <>),
                     Prm.Len);
               end loop;
            end;
            for D of Sub.Decls loop
               Check_Decl (D, Global => False);
            end loop;
            Check_Stmts (Sub.Code);
            Sub.Frame_Size := ((8 * Next_Slot + 15) / 16) * 16;
            Close_Scope;
         end loop;
      end;
   end Analyze;

end Aegis.Check;
