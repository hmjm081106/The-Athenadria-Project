-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  The shape of an Aegis program (its syntax tree), and the parser that
--  builds it from tokens.
with Ada.Containers.Vectors;
with Ada.Strings.Unbounded; use Ada.Strings.Unbounded;
with Aegis.Lexer;           use Aegis.Lexer;

package Aegis.Syntax is

   type Type_Id is new Natural;
   No_Type : constant Type_Id := 0;
   type Sym_Id is new Natural;
   No_Sym : constant Sym_Id := 0;

   --  Expressions -------------------------------------------------------

   type Expr_Kind is
     (E_Int, E_Char, E_Bool, E_String, E_Name, E_Call, E_Unary, E_Binary,
      E_In,
      E_Select,  --  Info.Size: one field of a record
      E_Index,   --  Info.Parts (3): an element of an array inside something
      E_Null,    --  null: an access value pointing at nothing
      E_New,     --  new Node, new Bytes (0 .. N - 1)
      E_Deref);  --  P.all

   type Call_Mode is
     (Call_Sub,      --  a procedure or function
      Call_Convert,  --  a type name: Integer (C)
      Call_Index,    --  one character of a text: Name (3)
      Call_Slice,    --  part of a text: Name (2 .. 5)
      Call_Builtin,  --  one of the Unchecked_ operations, Read_Bytes, ...
      Call_Element,  --  one element of an array: Buffer (3)
      Call_Array_Slice); --  a part of an array: Buffer (2 .. 5)
   type Expr_Node (Kind : Expr_Kind);
   type Expr is access Expr_Node;
   package Expr_Vectors is new Ada.Containers.Vectors (Positive, Expr);

   type Expr_Node (Kind : Expr_Kind) is record
      Pos : Positive := 1;
      Len : Natural := 0;
      Typ : Type_Id := No_Type;  --  filled in by Aegis.Check
      Temp : Integer := 0;
      --  A frame slot (24 bytes) for the bounds-and-address descriptor of
      --  an array part, or for a record or array a function gives back.
      Desc : Integer := 0;
      --  A frame slot (24 bytes) for the descriptor made when a sized
      --  array is passed as an array of any size.
      case Kind is
         when E_Int =>
            Value : Long_Long_Integer := 0;
         when E_Char =>
            Char_Value : Long_Long_Integer := 0;
         when E_Bool =>
            Truth : Boolean := False;
         when E_String =>
            Text : Unbounded_String;
         when E_Name =>
            Name, Spelling : Unbounded_String;
            Sym            : Sym_Id := No_Sym;
         when E_Call =>
            Callee, Callee_Spelling : Unbounded_String;
            Args          : Expr_Vectors.Vector;
            Target        : Sym_Id := No_Sym;
            Mode          : Call_Mode := Call_Sub;
         when E_Unary =>
            U_Op    : Token_Kind := T_Minus;
            Operand : Expr;
         when E_Binary =>
            B_Op        : Token_Kind := T_Plus;
            Op_Pos      : Positive := 1;
            Op_Len      : Natural := 0;
            Left, Right : Expr;
         when E_In =>
            --  X in 1 .. 5 | 7: each choice is a value or a range (an
            --  E_Binary with T_DotDot).
            Subject : Expr;
            Choices : Expr_Vectors.Vector;
            Negated : Boolean := False;
            In_Slot : Integer := 0;  --  where the subject is kept
         when E_Select =>
            Prefix                  : Expr;
            Field, Field_Spelling   : Unbounded_String;
            Field_Pos               : Positive := 1;
            Field_Len               : Natural := 0;
            Field_Offset            : Natural := 0;  --  filled in by Check
         when E_Index =>
            Base_Of  : Expr;
            Position : Expr;     --  for text, maybe a range: a part of it
            Of_Text  : Boolean := False;  --  a character or part of a text
            Is_Slice : Boolean := False;  --  a part of an array
         when E_Null =>
            null;
         when E_New =>
            New_Name, New_Spelling : Unbounded_String;
            New_Low, New_High      : Expr;  --  bounds, for an array of any size
         when E_Deref =>
            Pointer : Expr;
      end case;
   end record;

   --  Statements --------------------------------------------------------

   type Stmt_Kind is
     (S_Assign, S_Call, S_If, S_While, S_For, S_Return, S_Print, S_Null,
      S_Exit, S_Case);
   type Stmt_Node (Kind : Stmt_Kind);
   type Stmt is access Stmt_Node;
   package Stmt_Vectors is new Ada.Containers.Vectors (Positive, Stmt);
   package Block_Vectors is new Ada.Containers.Vectors
     (Positive, Stmt_Vectors.Vector, Stmt_Vectors."=");
   package Choice_Vectors is new Ada.Containers.Vectors
     (Positive, Expr_Vectors.Vector, Expr_Vectors."=");

   type Stmt_Node (Kind : Stmt_Kind) is record
      Pos : Positive := 1;
      Len : Natural := 0;
      case Kind is
         when S_Assign =>
            Target, Target_Spelling : Unbounded_String;
            Target_Sym              : Sym_Id := No_Sym;
            Path                    : Expr;
            --  Buffer (I) := ...;  Info.Size := ...;  (null for a name)
            Value                   : Expr;
         when S_Call =>
            Call : Expr;
         when S_If =>
            Conds     : Expr_Vectors.Vector;
            Branches  : Block_Vectors.Vector;
            Else_Part : Stmt_Vectors.Vector;
         when S_While =>
            While_Cond : Expr;  --  null for a plain loop
            While_Body : Stmt_Vectors.Vector;
         when S_For =>
            Var, Var_Spelling : Unbounded_String;
            Var_Pos           : Positive := 1;
            Var_Len           : Natural := 0;
            Var_Sym           : Sym_Id := No_Sym;
            Low, High         : Expr;
            For_Body          : Stmt_Vectors.Vector;
            Hi_Slot           : Integer := 0;  --  where the end value is kept
            Backward          : Boolean := False;  --  for I in reverse ...
         when S_Return =>
            Result : Expr;  --  null in a procedure
         when S_Print =>
            Items    : Expr_Vectors.Vector;
            To_Error : Boolean := False;  --  Put_Error, Print_Error
            Newline  : Boolean := True;   --  Print, Print_Error
         when S_Null =>
            null;
         when S_Exit =>
            Exit_Cond : Expr;  --  null for a plain exit
         when S_Case =>
            Selector    : Expr;
            Choices     : Choice_Vectors.Vector;  --  one list per when
            Alts        : Block_Vectors.Vector;
            Has_Others  : Boolean := False;
            Others_Part : Stmt_Vectors.Vector;
            Sel_Slot    : Integer := 0;
      end case;
   end record;

   --  Declarations ------------------------------------------------------

   type Var_Decl is record
      Name, Spelling           : Unbounded_String;
      Type_Name, Type_Spelling : Unbounded_String;
      Pos                      : Positive := 1;
      Len                      : Natural := 0;
      Type_Pos                 : Positive := 1;
      Type_Len                 : Natural := 0;
      Is_Constant              : Boolean := False;
      By_Ref                   : Boolean := False;  --  an in out value
      Pkg                      : Unbounded_String;  --  its package, or ""
      Init                     : Expr;
      Sym                      : Sym_Id := No_Sym;
   end record;
   package Decl_Vectors is new Ada.Containers.Vectors (Positive, Var_Decl);

   type Subprogram is record
      Name, Spelling               : Unbounded_String;
      Pos                          : Positive := 1;
      Len                          : Natural := 0;
      Is_Function                  : Boolean := False;
      Params                       : Decl_Vectors.Vector;
      Return_Name, Return_Spelling : Unbounded_String;
      Return_Pos                   : Positive := 1;
      Return_Len                   : Natural := 0;
      Decls                        : Decl_Vectors.Vector;
      Code                         : Stmt_Vectors.Vector;
      End_Pos                      : Positive := 1;
      Sym                          : Sym_Id := No_Sym;
      Frame_Size                   : Natural := 0;
      Pkg                          : Unbounded_String;
   end record;
   package Sub_Vectors is new Ada.Containers.Vectors (Positive, Subprogram);

   type Type_Decl is record
      Name, Spelling : Unbounded_String;
      Pos            : Positive := 1;
      Len            : Natural := 0;
      Low, High      : Long_Long_Integer := 0;
      Range_Pos      : Positive := 1;
      Range_Len      : Natural := 0;
      Modulus        : Long_Long_Integer := 0;  --  type Word is mod 2**32;
      --  type Buffer is array (1 .. 4096) of U8;  (Low .. High: its
      --  positions)
      Is_Array                 : Boolean := False;
      Elem_Name, Elem_Spelling : Unbounded_String;
      Elem_Pos                 : Positive := 1;
      Elem_Len                 : Natural := 0;
      --  type Info is record ... end record;
      Is_Record                : Boolean := False;
      Fields                   : Decl_Vectors.Vector;
      --  type Kind is (Regular, Directory, Link);
      Is_Enum                  : Boolean := False;
      Literals                 : Token_Vectors.Vector;
      --  type Bytes is array (Natural range <>) of U8;  (Elem_* as above;
      --  the index type is Index_*)
      Unconstrained            : Boolean := False;
      Index_Name, Index_Spelling : Unbounded_String;
      Index_Pos                : Positive := 1;
      Index_Len                : Natural := 0;
      --  subtype Block is Bytes (0 .. 4095);  (Parent_*, Low .. High)
      Is_Subtype               : Boolean := False;
      --  type Node_Ptr is access Node;  (Parent_* is what it points at)
      Is_Access                : Boolean := False;
      Parent_Name, Parent_Spelling : Unbounded_String;
      Parent_Pos               : Positive := 1;
      Parent_Len               : Natural := 0;
      Pkg                      : Unbounded_String;
   end record;
   package Type_Decl_Vectors is new Ada.Containers.Vectors
     (Positive, Type_Decl);

   --  export Name as "c_name" version "V1";  (a library only: Name is
   --  given to C programs as c_name, in symbol version V1)
   --  export Name as "c_name" variadic;  (C may pass more values after
   --  Name's own, as to printf; C_Next_Argument reads them)
   --  export 242 as "c_name";  (a number C programs read: a data symbol)
   --  export Name as "c_name" unlocked;  (other threads may be in the
   --  library meanwhile: for a function that only reads and waits)
   type Export_Decl is record
      Name, Spelling  : Unbounded_String;
      Pos             : Positive := 1;
      Len             : Natural := 0;
      C_Name          : Unbounded_String;
      C_Pos           : Positive := 1;
      C_Len           : Natural := 0;
      Version         : Unbounded_String;  --  "" for none
      Variadic        : Boolean := False;  --  C may pass more values (...)
      Unlocked        : Boolean := False;  --  runs without the library lock
      Is_Data         : Boolean := False;  --  export 242 as "name": a number
      Value           : Long_Long_Integer := 0;
      Sub             : Natural := 0;      --  set by Check: which one
   end record;
   package Export_Vectors is new Ada.Containers.Vectors
     (Positive, Export_Decl);

   type Program is record
      Types   : Type_Decl_Vectors.Vector;
      Globals : Decl_Vectors.Vector;  --  variables outside any subprogram
      Subs    : Sub_Vectors.Vector;
      Exports : Export_Vectors.Vector;
   end record;

   function Parse (Tokens : Token_Vectors.Vector) return Program;

end Aegis.Syntax;
