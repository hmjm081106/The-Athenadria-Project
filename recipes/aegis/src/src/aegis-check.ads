-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
--  Making sure a program makes sense before it is turned into machine
--  code: every name is known, every value has the right type.
with Ada.Containers.Vectors;
with Ada.Strings.Unbounded; use Ada.Strings.Unbounded;
with Aegis.Syntax;          use Aegis.Syntax;

package Aegis.Check is

   type Type_Kind is
     (Int_Type, Bool_Type, Text_Type, Char_Type, Univ_Type, Array_Type,
      Record_Type, Enum_Type, Access_Type, Null_Type);
   --  Null_Type: the type of null, which fits any access type.
   --  Univ_Type: a plain number written in the program, which fits any
   --  number type.

   type Type_Info is record
      Name      : Unbounded_String;
      Kind      : Type_Kind := Int_Type;
      Low, High : Long_Long_Integer := 0;
      Base      : Type_Id := No_Type;
      --  Types with the same Base mix freely (Natural with Integer);
      --  every other pair of number types needs a conversion.
      --  An array: Low .. High are its positions, Elem the type of each
      --  element, Elem_Size its bytes (1 or 8) and Size the whole array's.
      Elem      : Type_Id := No_Type;
      Elem_Size : Natural := 8;
      Size      : Natural := 8;
      --  A record: its fields are Field (First_Field .. Last_Field).
      --  An enumeration: its values are 0 .. High, named by the literal
      --  symbols First_Field .. Last_Field.
      First_Field : Positive := 1;
      Last_Field  : Natural := 0;
      --  A modular type (type Word is mod 2**32): arithmetic wraps around
      --  within 0 .. Modulus - 1. 0 for every other type.
      Modulus     : Long_Long_Integer := 0;
      --  An array of any size (array (Natural range <>) of U8): its value
      --  is the address of a descriptor: first, last, address of the
      --  elements. Index is the type of its positions.
      Unconstrained : Boolean := False;
      Index         : Type_Id := No_Type;
      --  A sized array: the any-size array it is a part of (from subtype,
      --  or made for it), so its parts can be taken and passed on.
      Family        : Type_Id := No_Type;
      --  An access type: what it points at.
      Designated    : Type_Id := No_Type;
   end record;

   type Field_Info is record
      Name, Spelling : Unbounded_String;
      Typ            : Type_Id := No_Type;
      Offset         : Natural := 0;
   end record;
   function Field (I : Positive) return Field_Info;

   Integer_T   : constant Type_Id := 1;
   Boolean_T   : constant Type_Id := 2;
   Univ_T      : constant Type_Id := 3;
   Text_T      : constant Type_Id := 4;
   Character_T : constant Type_Id := 5;
   Address_T   : constant Type_Id := 6;

   type Sym_Kind is
     (Var_Sym, Const_Sym, Loop_Sym, Param_Sym, Sub_Sym, Type_Sym,
      Builtin_Sym);

   type Builtin_Op is
     (Op_None, Op_Peek_8, Op_Peek_64, Op_Poke_8, Op_Poke_64, Op_Copy,
      Op_Syscall, Op_Address_Of, Op_Text_At, Op_Array_Length,
      Op_Read_Bytes, Op_Write_Bytes, Op_Shift_Left, Op_Shift_Right, Op_Write_All,
      Op_Free, Op_First, Op_Last, Op_Zero, Op_Firmware_Call, Op_Jump,
      Op_C_Call);

   type Sym_Info is record
      Kind     : Sym_Kind := Var_Sym;
      Spelling : Unbounded_String;
      Typ      : Type_Id := No_Type;
      Offset   : Integer := 0;
      --  A variable inside a subprogram: where it lives, from rbp.
      --  A global variable (Global = True): its address.
      Global   : Boolean := False;
      Sub      : Natural := 0;  --  Sub_Sym: index in Program.Subs
      Op       : Builtin_Op := Op_None;
      Pos      : Positive := 1; --  where it is declared
      Builtin  : Boolean := False;
      Literal  : Boolean := False;  --  a value of an enumeration
      Value    : Long_Long_Integer := 0;
      By_Ref   : Boolean := False;
      --  An in out value (Param_Sym): its slot holds the address of the
      --  caller's variable. (An array is always passed by its address.)
   end record;

   Global_Base : constant := 16#1000_0000#;
   --  Where global variables live in the running program.

   package Type_Id_Vectors is new Ada.Containers.Vectors (Positive, Type_Id);

   function Info (T : Type_Id) return Type_Info;
   function Sym (S : Sym_Id) return Sym_Info;
   function Find (Name : String) return Sym_Id;
   --  A name declared outside every subprogram (lower case).
   function Type_Name (T : Type_Id) return String;
   function Needs_Check (T : Type_Id) return Boolean;
   --  Whether values put into T must be checked against its range.
   function Global_Size return Natural;
   function Is_Array (T : Type_Id) return Boolean;
   function Is_Aggregate (T : Type_Id) return Boolean;
   function Is_Modular (T : Type_Id) return Boolean;
   function Is_Access (T : Type_Id) return Boolean;
   function Is_Unconstrained (T : Type_Id) return Boolean;
   --  An array of any size: a descriptor, not the elements themselves.
   function Through (T : Type_Id) return Type_Id;
   --  What a value of type T is used as: for an access type, what it
   --  points at (P.Size, P (3)); otherwise T.
   function Param_Offset_Extra (Sub : Positive) return Natural;
   --  8 when the function gives back a record or array (the address to
   --  put it in is passed last, below the values passed in).
   --  An array or a record: its value is the address where it lives.
   function Needs_Init (T : Type_Id) return Boolean;
   --  Whether T holds text somewhere (which must start as "").
   --  Bytes taken by global variables.

   function Param_Types (Sub : Positive) return Type_Id_Vectors.Vector;
   function Param_Name (Sub : Positive; Index : Positive) return String;
   function Return_Type (Sub : Positive) return Type_Id;
   function Param_By_Ref (Sub : Positive; Index : Positive) return Boolean;
   --  No_Type for a procedure.

   Library_Mode : Boolean := False;
   --  Building a shared library (aegis build --library): no Main, and the
   --  export lines say what C programs can call.

   function C_Bits (T : Type_Id) return Natural;
   --  How many bits of a register a C caller fills for a value of type T:
   --  32 for a type within -2**31 .. 2**31 - 1 or 0 .. 2**32 - 1 (C's int
   --  and unsigned), 1 for Boolean (any non-zero int is True), else 64.

   procedure Analyze (P : in out Program);

end Aegis.Check;
