-- Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
-- Originally created by The Athenadria Project.
with Ada.Containers.Vectors;
with Ada.Streams.Stream_IO;
with Ada.Strings.Unbounded; use Ada.Strings.Unbounded;
with Interfaces;            use Interfaces;
with GNAT.OS_Lib;
with Aegis.Check;           use Aegis.Check;
with Aegis.Diag;
with Aegis.Lexer;           use Aegis.Lexer;

package body Aegis.Gen is

   --  How the generated program works
   --
   --  Every value is 64 bits and is computed into rax: a number, a
   --  character's code, 0/1 for False/True, an Address, or for a Text the
   --  address of a block holding its length (8 bytes) and then its bytes.
   --  Text blocks are never changed once made, so sharing them is safe.
   --
   --  A binary operation computes its left side, pushes it, computes its
   --  right side, moves it to rcx and pops the left side back into rax.
   --
   --  Procedures and functions use rbp frames. The caller pushes the
   --  values passed in, left to right, and removes them afterwards; a
   --  function's result comes back in rax. Local variables live below rbp,
   --  global ones after the code and text, reached relative to the code
   --  (rip), so the program works wherever it is loaded.
   --
   --  Joining and comparing text, printing it and reading the program's
   --  arguments are done by the runtime, lib/prelude.aeg, which is written
   --  in Aegis and compiled into every program.
   --
   --  Every check (overflow, division by zero, a value outside its type, a
   --  position outside a text) jumps to a small piece of code of its own
   --  at the end, which explains the problem on standard error, naming the
   --  line, and exits with 1.

   subtype LLI is Long_Long_Integer;
   subtype Byte is Unsigned_8;
   type Bytes is array (Positive range <>) of Byte;
   package Byte_Vectors is new Ada.Containers.Vectors (Natural, Byte);

   Code : Byte_Vectors.Vector;
   Data : Byte_Vectors.Vector;  --  text, placed straight after the code

   subtype Label is Natural;
   package Int_Vectors is new Ada.Containers.Vectors (Natural, Integer);
   Labels : Int_Vectors.Vector;  --  code offset of each label, -1 = unplaced

   type Fix_Kind is (To_Label, To_Data, To_Global);
   type Fixup is record
      At_Pos : Natural;  --  where the 32-bit relative offset goes
      Kind   : Fix_Kind;
      Target : Natural;  --  a label, an offset into Data, or a global's
                         --  offset from Global_Base
   end record;
   package Fix_Vectors is new Ada.Containers.Vectors (Positive, Fixup);
   Fixups : Fix_Vectors.Vector;

   type Stub is record
      L         : Label;
      Pre       : Unbounded_String;
      Has_Value : Boolean;
      Post      : Unbounded_String;
   end record;
   package Stub_Vectors is new Ada.Containers.Vectors (Positive, Stub);
   Stubs : Stub_Vectors.Vector;

   package Label_Vectors is new Ada.Containers.Vectors (Positive, Label);
   Sub_Labels : Label_Vectors.Vector;
   package Flag_Vectors is new Ada.Containers.Vectors (Positive, Boolean);
   Needed     : Flag_Vectors.Vector;
   --  Only procedures and functions the program can reach are put in it:
   --  calling one marks it needed.
   Loop_Ends  : Label_Vectors.Vector;

   Print_Int  : Label;

   --  Making a UEFI application rather than a Linux program.
   For_Uefi   : Boolean := False;

   --  Making a shared library: where its global variables start, counted
   --  from the first byte of code (set by Plan_Library before Resolve).
   For_Library     : Boolean := False;
   Library_Globals : LLI := 0;

   Epilogue   : Label;
   Cur_Sub    : Positive := 1;
   Cur_Name   : Unbounded_String;

   --  Machine code --------------------------------------------------------

   procedure Emit (B : Bytes) is
   begin
      for X of B loop
         Code.Append (X);
      end loop;
   end Emit;

   procedure Emit32 (V : LLI) is
      U : constant Unsigned_32 := Unsigned_32 (V mod 2**32);
   begin
      for K in 0 .. 3 loop
         Code.Append (Byte (Shift_Right (U, 8 * K) and 16#FF#));
      end loop;
   end Emit32;

   procedure Emit64 (V : LLI) is
      U : constant Unsigned_64 :=
        (if V >= 0 then Unsigned_64 (V) else not Unsigned_64 (-(V + 1)));
   begin
      for K in 0 .. 7 loop
         Code.Append (Byte (Shift_Right (U, 8 * K) and 16#FF#));
      end loop;
   end Emit64;

   function New_Label return Label is
   begin
      Labels.Append (-1);
      return Labels.Last_Index;
   end New_Label;

   procedure Place (L : Label) is
   begin
      Labels (L) := Integer (Code.Length);
   end Place;

   procedure Rel_To (L : Label) is
   begin
      Fixups.Append (Fixup'(Natural (Code.Length), To_Label, L));
      Emit32 (0);
   end Rel_To;

   J_E  : constant Byte := 16#84#;
   J_NE : constant Byte := 16#85#;
   J_L  : constant Byte := 16#8C#;
   J_G  : constant Byte := 16#8F#;
   J_O  : constant Byte := 16#80#;
   J_NS : constant Byte := 16#89#;

   procedure Jmp (L : Label) is
   begin
      Emit ([16#E9#]);
      Rel_To (L);
   end Jmp;

   procedure Jcc (Cond : Byte; L : Label) is
   begin
      Emit ([16#0F#, Cond]);
      Rel_To (L);
   end Jcc;

   procedure Call (L : Label) is
   begin
      Emit ([16#E8#]);
      Rel_To (L);
   end Call;

   procedure Call_Sub (Sub : Positive) is
   begin
      Needed (Sub) := True;
      Call (Sub_Labels (Sub));
   end Call_Sub;

   procedure Push_Rax is
   begin
      Emit ([16#50#]);
   end Push_Rax;

   procedure Test_Rax is
   begin
      Emit ([16#48#, 16#85#, 16#C0#]);          --  test rax, rax
   end Test_Rax;

   procedure Cmp_Rax_Rcx is
   begin
      Emit ([16#48#, 16#39#, 16#C8#]);          --  cmp rax, rcx
   end Cmp_Rax_Rcx;

   procedure Mov_Rax (V : LLI) is
   begin
      Emit ([16#48#, 16#B8#]);                  --  mov rax, value
      Emit64 (V);
   end Mov_Rax;

   procedure Load_Rax (Off : Integer) is
   begin
      Emit ([16#48#, 16#8B#, 16#85#]);          --  mov rax, [rbp+off]
      Emit32 (LLI (Off));
   end Load_Rax;

   procedure Load_Rcx (Off : Integer) is
   begin
      Emit ([16#48#, 16#8B#, 16#8D#]);          --  mov rcx, [rbp+off]
      Emit32 (LLI (Off));
   end Load_Rcx;

   procedure Store_Rax (Off : Integer) is
   begin
      Emit ([16#48#, 16#89#, 16#85#]);          --  mov [rbp+off], rax
      Emit32 (LLI (Off));
   end Store_Rax;

   --  The 32-bit offset from the next instruction to global Addr.
   procedure Rel_Global (Addr : Integer) is
   begin
      Fixups.Append (Fixup'(Natural (Code.Length), To_Global,
                            Addr - Global_Base));
      Emit32 (0);
   end Rel_Global;

   procedure Load_Global (Addr : Integer) is
   begin
      Emit ([16#48#, 16#8B#, 16#05#]);          --  mov rax, [rip+global]
      Rel_Global (Addr);
   end Load_Global;

   procedure Store_Global (Addr : Integer) is
   begin
      Emit ([16#48#, 16#89#, 16#05#]);          --  mov [rip+global], rax
      Rel_Global (Addr);
   end Store_Global;

   procedure Fix_Empty_Text;

   procedure Store_At (Slot : Integer; Reg_Byte : Byte) is
   begin
      --  mov [rbp+slot], reg  (Reg_Byte: the register's ModRM bits)
      Emit ([16#48#, 16#89#, Reg_Byte]);
      Emit32 (LLI (Slot));
   end Store_At;

   --  Where a variable lives, into rax. An in out value, or an array
   --  passed in, has that address in its slot.
   procedure Address_Of_Sym (S : Sym_Info) is
   begin
      if S.Global then
         Emit ([16#48#, 16#8D#, 16#05#]);       --  lea rax, [rip+global]
         Rel_Global (S.Offset);
      elsif S.Kind = Param_Sym and then (S.By_Ref or else Is_Aggregate (S.Typ))
      then
         Load_Rax (S.Offset);
      else
         Emit ([16#48#, 16#8D#, 16#85#]);       --  lea rax, [rbp+off]
         Emit32 (LLI (S.Offset));
      end if;
   end Address_Of_Sym;

   --  A variable's value into rax. An array's value is its address.
   procedure Load_Sym (S : Sym_Info) is
   begin
      if S.Literal then
         Mov_Rax (S.Value);                     --  an enumeration value
      elsif Is_Aggregate (S.Typ) then
         Address_Of_Sym (S);
      elsif S.Kind = Param_Sym and then S.By_Ref then
         Load_Rax (S.Offset);
         Emit ([16#48#, 16#8B#, 16#00#]);       --  mov rax, [rax]
      elsif S.Global then
         Load_Global (S.Offset);
      else
         Load_Rax (S.Offset);
      end if;
      if S.Typ = Text_T and then (S.Global or else S.By_Ref) then
         Fix_Empty_Text;
      end if;
   end Load_Sym;

   --  Store rax into a variable. For an array, rax is the address of
   --  another array of the same type, which is copied.
   procedure Store_Sym (S : Sym_Info) is
   begin
      if Is_Aggregate (S.Typ) then
         Emit ([16#48#, 16#89#, 16#C6#]);       --  mov rsi, rax
         Address_Of_Sym (S);
         Emit ([16#48#, 16#89#, 16#C7#]);       --  mov rdi, rax
         Emit ([16#B9#]);                       --  mov ecx, size
         Emit32 (LLI (Info (S.Typ).Size));
         Emit ([16#F3#, 16#A4#]);               --  rep movsb
      elsif S.Kind = Param_Sym and then S.By_Ref then
         Load_Rcx (S.Offset);
         Emit ([16#48#, 16#89#, 16#01#]);       --  mov [rcx], rax
      elsif S.Global then
         Store_Global (S.Offset);
      else
         Store_Rax (S.Offset);
      end if;
   end Store_Sym;

   function Add_Data (S : String) return Natural is
      Off : constant Natural := Natural (Data.Length);
   begin
      for C of S loop
         Data.Append (Byte (Character'Pos (C)));
      end loop;
      return Off;
   end Add_Data;

   --  A text block: its length in 8 bytes, then its bytes.
   function Add_Text (S : String) return Natural is
      Off : constant Natural := Natural (Data.Length);
      Len : constant Unsigned_64 := Unsigned_64 (S'Length);
   begin
      for K in 0 .. 7 loop
         Data.Append (Byte (Shift_Right (Len, 8 * K) and 16#FF#));
      end loop;
      for C of S loop
         Data.Append (Byte (Character'Pos (C)));
      end loop;
      return Off;
   end Add_Text;

   procedure Lea_Data (Reg_Byte : Byte; Off : Natural) is
   begin
      Emit ([16#48#, 16#8D#, Reg_Byte]);        --  lea reg, [rip+data]
      Fixups.Append (Fixup'(Natural (Code.Length), To_Data, Off));
      Emit32 (0);
   end Lea_Data;

   procedure Load_Text (Off : Natural) is
   begin
      Lea_Data (16#05#, Off);                   --  lea rax, [rip+text]
   end Load_Text;

   Empty_Text : Natural := 0;  --  offset in Data of the empty text

   --  Text read from memory: a place never given a value holds 0, which
   --  means "". (So arrays and records need no setting up at the start.)
   procedure Fix_Empty_Text is
   begin
      Test_Rax;
      Emit ([16#75#, 16#07#]);                  --  jnz past the lea
      Load_Text (Empty_Text);                   --  7 bytes
   end Fix_Empty_Text;

   procedure Call_Runtime (Name : String; Values : Natural);

   --  Write rdx bytes from rsi to file descriptor rdi: the kernel's write,
   --  or for UEFI the runtime's Aegis_Raw_Write (which uses the firmware's
   --  console).
   procedure Sys_Write is
   begin
      if For_Uefi then
         Emit ([16#57#, 16#56#, 16#52#]);       --  push rdi; push rsi; push rdx
         Call_Runtime ("aegis_raw_write", 3);
      else
         Emit ([16#B8#, 1, 0, 0, 0]);           --  mov eax, 1 (write)
         Emit ([16#0F#, 16#05#]);               --  syscall
      end if;
   end Sys_Write;

   --  End the program with exit code 1: the kernel's exit, or for UEFI the
   --  runtime's Stop (there is nothing to go back to once it went wrong).
   procedure Sys_Exit_1 is
   begin
      if For_Uefi then
         Emit ([16#6A#, 16#01#]);               --  push 1
         Call_Runtime ("stop", 1);
      else
         Emit ([16#BF#, 1, 0, 0, 0]);           --  mov edi, 1
         Emit ([16#B8#, 60, 0, 0, 0]);          --  mov eax, 60 (exit)
         Emit ([16#0F#, 16#05#]);               --  syscall
      end if;
   end Sys_Exit_1;

   --  Write S to file descriptor Fd (1 = output, 2 = errors).
   procedure Write (Fd : Natural; S : String) is
      Off : Natural;
   begin
      if S'Length = 0 then
         return;
      end if;
      Off := Add_Data (S);
      Emit ([16#BF#]);                          --  mov edi, fd
      Emit32 (LLI (Fd));
      Lea_Data (16#35#, Off);                   --  lea rsi, [rip+text]
      Emit ([16#BA#]);                          --  mov edx, length
      Emit32 (LLI (S'Length));
      Sys_Write;
   end Write;

   --  Calling the runtime: the values passed in are already pushed.
   procedure Call_Runtime (Name : String; Values : Natural) is
      S : constant Sym_Id := Find (Name);
   begin
      if S = No_Sym then
         raise Program_Error with "runtime has no " & Name;
      end if;
      Call_Sub (Sym (S).Sub);
      if Values > 0 then
         Emit ([16#48#, 16#81#, 16#C4#]);       --  add rsp, 8 * values
         Emit32 (8 * LLI (Values));
      end if;
   end Call_Runtime;

   --  Checks while the program runs ----------------------------------------

   function Where (Pos : Positive) return String is
     (Diag.Place_Name (Pos) & " stopped at line "
      & Diag.Image (LLI (Diag.Line_Of (Pos))) & ":" & ASCII.LF);

   function Fail_To (Pre : String; Has_Value : Boolean := False;
                     Post : String := "") return Label is
      L : constant Label := New_Label;
   begin
      Stubs.Append (Stub'(L, To_Unbounded_String (Pre), Has_Value,
                          To_Unbounded_String (Post)));
      return L;
   end Fail_To;

   procedure Check_Overflow (Pos : Positive) is
   begin
      Jcc (J_O, Fail_To (Where (Pos) & "   The result of this calculation is"
                         & " too big for a 64-bit number." & ASCII.LF));
   end Check_Overflow;

   --  The value in rax is going into something of type T, named by Who.
   procedure Range_Check (T : Type_Id; Who : String; Pos : Positive) is
      I : constant Type_Info := Info (T);
      L : Label;
   begin
      if not Needs_Check (T) then
         return;
      end if;
      L := Fail_To (Where (Pos) & "   " & Who & " is "
                    & Diag.Article (Type_Name (T)) & ", which holds "
                    & Diag.Image (I.Low) & " to " & Diag.Image (I.High) & ","
                    & ASCII.LF & "   but the value was ",
                    True, "." & ASCII.LF);
      Emit ([16#48#, 16#B9#]);                  --  mov rcx, low
      Emit64 (I.Low);
      Cmp_Rax_Rcx;
      Jcc (J_L, L);
      Emit ([16#48#, 16#B9#]);                  --  mov rcx, high
      Emit64 (I.High);
      Cmp_Rax_Rcx;
      Jcc (J_G, L);
   end Range_Check;

   --  Expressions --------------------------------------------------------

   procedure Gen_Expr (E : Expr);
   procedure Gen_Address (E : Expr);
   procedure Gen_Enum_Image (T : Type_Id);
   procedure Push_Parts (E : Expr);
   procedure Gen_Base (E : Expr);
   procedure Wrap (T : Type_Id);

   procedure Gen_Call (E : Expr) is
      Sub   : constant Positive := Sym (E.Target).Sub;
      Types : constant Type_Id_Vectors.Vector := Param_Types (Sub);
   begin
      for I in 1 .. Natural (E.Args.Length) loop
         if Param_By_Ref (Sub, I) and then not Is_Aggregate (Types (I)) then
            --  in out: pass where the variable lives.
            Gen_Address (E.Args (I));
         elsif Is_Unconstrained (Types (I))
           and then not Is_Unconstrained (E.Args (I).Typ)
         then
            --  A sized array as an any-size one: make its descriptor.
            declare
               A : constant Expr := E.Args (I);
               T : constant Type_Info := Info (A.Typ);
            begin
               Gen_Address (A);
               Store_At (A.Desc + 16, 16#85#);
               Mov_Rax (T.Low);
               Store_At (A.Desc, 16#85#);
               Mov_Rax (T.High);
               Store_At (A.Desc + 8, 16#85#);
               Emit ([16#48#, 16#8D#, 16#85#]);   --  lea rax, [rbp+desc]
               Emit32 (LLI (A.Desc));
            end;
         else
            Gen_Expr (E.Args (I));
            Range_Check (Types (I), "The value for " & Param_Name (Sub, I),
                         E.Args (I).Pos);
         end if;
         Push_Rax;
      end loop;
      if Param_Offset_Extra (Sub) > 0 then
         --  A record or array comes back: where to put it, passed last.
         Emit ([16#48#, 16#8D#, 16#85#]);       --  lea rax, [rbp+temp]
         Emit32 (LLI (E.Temp));
         Push_Rax;
      end if;
      Call_Sub (Sub);
      if not E.Args.Is_Empty or else Param_Offset_Extra (Sub) > 0 then
         Emit ([16#48#, 16#81#, 16#C4#]);       --  add rsp, 8 * count
         Emit32 (8 * LLI (Natural (E.Args.Length)
                          + Param_Offset_Extra (Sub) / 8));
      end if;
   end Gen_Call;

   --  A text, or a character turned into one, pushed for the runtime.
   procedure Push_As_Text (E : Expr) is
   begin
      Gen_Expr (E);
      if E.Typ = Character_T then
         Push_Rax;
         Call_Runtime ("aegis_char_text", 1);
      end if;
      Push_Rax;
   end Push_As_Text;

   procedure Gen_Builtin (E : Expr) is
      Op : constant Builtin_Op := Sym (E.Target).Op;
   begin
      if Sym (E.Target).Kind = Sub_Sym
        and then To_String (Sym (E.Target).Spelling) = "Image"
      then
         Gen_Expr (E.Args (1));
         Gen_Enum_Image (E.Args (1).Typ);
         return;
      elsif Sym (E.Target).Kind = Sub_Sym then
         --  Length (an array): known when the program is built, unless it
         --  can have any size.
         Push_Parts (E.Args (1));
         Emit ([16#58#, 16#59#]);                     --  pop rax; pop rcx
         return;
      elsif Op in Op_First | Op_Last then
         declare
            T : constant Type_Info := Info (Through (E.Args (1).Typ));
         begin
            if T.Unconstrained then
               Gen_Base (E.Args (1));
               if Op = Op_First then
                  Emit ([16#48#, 16#8B#, 16#00#]);       --  mov rax, [rax]
               else
                  Emit ([16#48#, 16#8B#, 16#40#, 16#08#]);  --  mov rax, [rax+8]
               end if;
            else
               Mov_Rax ((if Op = Op_First then T.Low else T.High));
            end if;
         end;
         return;
      elsif Op = Op_Free then
         --  Give the memory back, then make the variable null.
         Gen_Address (E.Args (1));
         Push_Rax;
         Emit ([16#FF#, 16#30#]);                     --  push qword [rax]
         Call_Runtime ("aegis_free", 1);
         Emit ([16#58#]);                             --  pop rax
         Emit ([16#48#, 16#C7#, 16#00#, 0, 0, 0, 0]); --  mov qword [rax], 0
         return;
      elsif Op in Op_Read_Bytes | Op_Write_Bytes | Op_Write_All then
         Gen_Expr (E.Args (1));
         Push_Rax;
         Push_Parts (E.Args (2));                     --  address, length
         if Op = Op_Read_Bytes then
            Call_Runtime ("aegis_read_bytes", 3);
         else
            Gen_Expr (E.Args (3));
            declare
               Bad : constant Label := Fail_To
                 (Where (E.Args (3).Pos) & "   "
                  & (if Op = Op_Write_All then "Write_All" else "Write_Bytes")
                  & " was asked to write ", True, " bytes from "
                  & Diag.Slice (E.Args (2).Pos, E.Args (2).Len) & ","
                  & ASCII.LF
                  & (if Is_Unconstrained (Through (E.Args (2).Typ))
                     then "   which doesn't hold that many."
                     else "   which only holds "
                          & Diag.Image (LLI (Info (E.Args (2).Typ).Size)) & ".")
                  & ASCII.LF);
            begin
               Emit ([16#59#]);                       --  pop rcx (length)
               Test_Rax;
               Jcc (J_L, Bad);
               Cmp_Rax_Rcx;
               Jcc (J_G, Bad);
            end;
            Push_Rax;
            Call_Runtime ((if Op = Op_Write_All then "aegis_write_all"
                           else "aegis_write_bytes"), 3);
         end if;
         return;
      end if;
      for Arg of E.Args loop
         Gen_Expr (Arg);
         Push_Rax;
      end loop;
      case Op is
         when Op_Peek_8 =>
            Emit ([16#58#]);                          --  pop rax
            Emit ([16#0F#, 16#B6#, 16#00#]);          --  movzx eax, byte [rax]
         when Op_Peek_64 =>
            Emit ([16#58#]);                          --  pop rax
            Emit ([16#48#, 16#8B#, 16#00#]);          --  mov rax, [rax]
         when Op_Poke_8 =>
            Emit ([16#58#, 16#59#]);                  --  pop rax; pop rcx
            Emit ([16#88#, 16#01#]);                  --  mov [rcx], al
         when Op_Poke_64 =>
            Emit ([16#58#, 16#59#]);                  --  pop rax; pop rcx
            Emit ([16#48#, 16#89#, 16#01#]);          --  mov [rcx], rax
         when Op_Zero =>
            Emit ([16#59#, 16#5F#]);                  --  pop rcx; pop rdi
            Emit ([16#31#, 16#C0#]);                  --  xor eax, eax
            Emit ([16#F3#, 16#AA#]);                  --  rep stosb
         when Op_Copy =>
            Emit ([16#59#, 16#5F#, 16#5E#]);  --  pop rcx; pop rdi; pop rsi
            Emit ([16#F3#, 16#A4#]);                  --  rep movsb
         when Op_Syscall =>
            --  The values go to rax (the call's number), then rdi, rsi,
            --  rdx, r10, r8 and r9, as the Linux kernel expects.
            for I in reverse 1 .. Natural (E.Args.Length) loop
               case I is
                  when 1 => Emit ([16#58#]);           --  pop rax
                  when 2 => Emit ([16#5F#]);           --  pop rdi
                  when 3 => Emit ([16#5E#]);           --  pop rsi
                  when 4 => Emit ([16#5A#]);           --  pop rdx
                  when 5 => Emit ([16#41#, 16#5A#]);   --  pop r10
                  when 6 => Emit ([16#41#, 16#58#]);   --  pop r8
                  when others => Emit ([16#41#, 16#59#]);  --  pop r9
               end case;
            end loop;
            Emit ([16#0F#, 16#05#]);                  --  syscall
         when Op_Firmware_Call =>
            --  A firmware (UEFI) function, called the Microsoft way: the
            --  first four values in rcx, rdx, r8 and r9, the rest on the
            --  stack above 32 bytes of space the callee may use, and the
            --  stack on a 16-byte boundary. rbx keeps where it was.
            declare
               N     : constant Natural := Natural (E.Args.Length) - 1;
               Extra : constant Natural := Natural'Max (0, N - 4);
               Frame : constant LLI := LLI ((32 + 8 * Extra + 15) / 16 * 16);
               --  Value I (0 = the function) is at [rax + 8 * (N - I)].
               function At_Value (I : Natural) return LLI is (LLI (8 * (N - I)));
            begin
               Emit ([16#48#, 16#89#, 16#E0#]);          --  mov rax, rsp
               Emit ([16#53#]);                          --  push rbx
               Emit ([16#48#, 16#89#, 16#E3#]);          --  mov rbx, rsp
               Emit ([16#48#, 16#83#, 16#E4#, 16#F0#]);  --  and rsp, -16
               Emit ([16#48#, 16#81#, 16#EC#]);          --  sub rsp, frame
               Emit32 (Frame);
               for I in 5 .. N loop
                  Emit ([16#4C#, 16#8B#, 16#90#]);       --  mov r10, [rax+..]
                  Emit32 (At_Value (I));
                  Emit ([16#4C#, 16#89#, 16#94#, 16#24#]);  --  mov [rsp+..], r10
                  Emit32 (LLI (32 + 8 * (I - 5)));
               end loop;
               for I in 1 .. Natural'Min (N, 4) loop
                  case I is
                     when 1 => Emit ([16#48#, 16#8B#, 16#88#]);  --  mov rcx, [rax+..]
                     when 2 => Emit ([16#48#, 16#8B#, 16#90#]);  --  mov rdx, [rax+..]
                     when 3 => Emit ([16#4C#, 16#8B#, 16#80#]);  --  mov r8, [rax+..]
                     when others => Emit ([16#4C#, 16#8B#, 16#88#]);  --  mov r9, [rax+..]
                  end case;
                  Emit32 (At_Value (I));
               end loop;
               Emit ([16#4C#, 16#8B#, 16#98#]);          --  mov r11, [rax+..]
               Emit32 (At_Value (0));
               Emit ([16#41#, 16#FF#, 16#D3#]);          --  call r11
               Emit ([16#48#, 16#89#, 16#DC#]);          --  mov rsp, rbx
               Emit ([16#5B#]);                          --  pop rbx
               Emit ([16#48#, 16#81#, 16#C4#]);          --  add rsp, the values
               Emit32 (LLI (8 * (N + 1)));
            end;
         when Op_C_Call =>
            --  A C function (System V AMD64): the values in rdi, rsi, rdx,
            --  rcx, r8 and r9, the stack on a 16-byte boundary at the call,
            --  al = 0 (no floating-point values, for a variadic one). The
            --  C function keeps rbx; the rest Aegis doesn't keep in
            --  registers anyway.
            declare
               N : constant Natural := Natural (E.Args.Length) - 1;
               function At_Value (I : Natural) return LLI is (LLI (8 * (N - I)));
               type Three is array (1 .. 6) of Bytes (1 .. 3);
               Load : constant Three :=
                 [[16#48#, 16#8B#, 16#B8#], [16#48#, 16#8B#, 16#B0#],
                  [16#48#, 16#8B#, 16#90#], [16#48#, 16#8B#, 16#88#],
                  [16#4C#, 16#8B#, 16#80#], [16#4C#, 16#8B#, 16#88#]];
            begin
               Emit ([16#48#, 16#89#, 16#E0#]);          --  mov rax, rsp
               Emit ([16#53#]);                          --  push rbx
               Emit ([16#48#, 16#89#, 16#E3#]);          --  mov rbx, rsp
               Emit ([16#48#, 16#83#, 16#E4#, 16#F0#]);  --  and rsp, -16
               --  The seventh and eighth on the stack, the seventh lowest,
               --  the stack still on 16 bytes at the call
               if N = 7 then
                  Emit ([16#48#, 16#83#, 16#EC#, 16#08#]);  --  sub rsp, 8
               end if;
               for I in reverse 7 .. N loop
                  Emit ([16#FF#, 16#B0#]);               --  push qword [rax+..]
                  Emit32 (At_Value (I));
               end loop;
               for I in 1 .. Natural'Min (N, 6) loop
                  Emit (Load (I));                       --  mov reg, [rax+..]
                  Emit32 (At_Value (I));
               end loop;
               Emit ([16#4C#, 16#8B#, 16#98#]);          --  mov r11, [rax+..]
               Emit32 (At_Value (0));
               Emit ([16#31#, 16#C0#]);                  --  xor eax, eax
               Emit ([16#41#, 16#FF#, 16#D3#]);          --  call r11
               Emit ([16#48#, 16#89#, 16#DC#]);          --  mov rsp, rbx
               Emit ([16#5B#]);                          --  pop rbx
               Emit ([16#48#, 16#81#, 16#C4#]);          --  add rsp, the values
               Emit32 (LLI (8 * (N + 1)));
            end;
         when Op_Jump =>
            --  Leave for good: interrupts off, rdi and rsi set, jump.
            Emit ([16#5E#, 16#5F#, 16#58#]);          --  pop rsi; pop rdi; pop rax
            Emit ([16#FA#]);                          --  cli
            Emit ([16#FF#, 16#E0#]);                  --  jmp rax
         when Op_Address_Of | Op_Text_At =>
            Emit ([16#58#]);  --  pop rax: the same 64 bits, another type
            if Op = Op_Address_Of and then Is_Unconstrained (E.Args (1).Typ)
            then
               Emit ([16#48#, 16#8B#, 16#40#, 16#10#]);  --  its elements
            end if;
         when Op_Shift_Left | Op_Shift_Right =>
            Emit ([16#59#, 16#58#]);                  --  pop rcx; pop rax
            if Op = Op_Shift_Left then
               Emit ([16#48#, 16#D3#, 16#E0#]);       --  shl rax, cl
               if Is_Modular (E.Typ) then
                  Wrap (E.Typ);
               end if;
            else
               Emit ([16#48#, 16#D3#, 16#E8#]);       --  shr rax, cl
            end if;
         when Op_None | Op_Array_Length | Op_Read_Bytes | Op_Write_Bytes
            | Op_Write_All | Op_Free | Op_First | Op_Last =>
            raise Program_Error;
      end case;
   end Gen_Builtin;

   --  The address of element Index of an array of type Arr (called Name),
   --  into rax, checking that there is such an element. Base generates
   --  the array's own address.
   generic
      with procedure Base;
   procedure Element_Address (Arr : Type_Id; Index : Expr; Name : String);

   procedure Element_Address (Arr : Type_Id; Index : Expr; Name : String) is
      T    : constant Type_Info := Info (Arr);
      Bad  : constant Label := Fail_To
        (Where (Index.Pos) & "   You asked for element ", True,
         " of " & Name & "," & ASCII.LF & "   but its elements are "
         & Diag.Image (T.Low) & " to " & Diag.Image (T.High) & "."
         & ASCII.LF);
   begin
      Gen_Expr (Index);
      Emit ([16#48#, 16#B9#]);                  --  mov rcx, low
      Emit64 (T.Low);
      Cmp_Rax_Rcx;
      Jcc (J_L, Bad);
      Emit ([16#48#, 16#BA#]);                  --  mov rdx, high
      Emit64 (T.High);
      Emit ([16#48#, 16#39#, 16#D0#]);          --  cmp rax, rdx
      Jcc (J_G, Bad);
      Emit ([16#48#, 16#29#, 16#C8#]);          --  sub rax, rcx
      if T.Elem_Size = 8 then
         Emit ([16#48#, 16#C1#, 16#E0#, 16#03#]);  --  shl rax, 3
      elsif T.Elem_Size > 1 then
         Emit ([16#48#, 16#69#, 16#C0#]);          --  imul rax, rax, size
         Emit32 (LLI (T.Elem_Size));
      end if;
      Push_Rax;
      Base;
      Emit ([16#59#]);                          --  pop rcx
      Emit ([16#48#, 16#01#, 16#C8#]);          --  add rax, rcx
   end Element_Address;

   --  rax holds an access value: stop the program if it is null.
   procedure Null_Check (What : Expr) is
   begin
      Test_Rax;
      Jcc (J_E, Fail_To (Where (What.Pos) & "   "
                         & Diag.Slice (What.Pos, What.Len)
                         & " is null here: it points at nothing." & ASCII.LF));
   end Null_Check;


   --  Element Index of the any-size array whose descriptor Desc puts in
   --  rax: its address, into rax.
   generic
      with procedure Desc;
   procedure Dynamic_Element (Elem_Size : Natural; Index : Expr; Name : String);

   procedure Dynamic_Element (Elem_Size : Natural; Index : Expr; Name : String)
   is
      Bad : constant Label := Fail_To
        (Where (Index.Pos) & "   You asked for element ", True,
         " of " & Name & "," & ASCII.LF & "   but it has no such element."
         & ASCII.LF);
   begin
      Gen_Expr (Index);
      Push_Rax;
      Desc;
      Emit ([16#48#, 16#89#, 16#C2#]);          --  mov rdx, rax
      Emit ([16#58#]);                          --  pop rax
      Emit ([16#48#, 16#3B#, 16#02#]);          --  cmp rax, [rdx]
      Jcc (J_L, Bad);
      Emit ([16#48#, 16#3B#, 16#42#, 16#08#]);  --  cmp rax, [rdx+8]
      Jcc (J_G, Bad);
      Emit ([16#48#, 16#2B#, 16#02#]);          --  sub rax, [rdx]
      if Elem_Size = 8 then
         Emit ([16#48#, 16#C1#, 16#E0#, 16#03#]);  --  shl rax, 3
      elsif Elem_Size > 1 then
         Emit ([16#48#, 16#69#, 16#C0#]);          --  imul rax, rax, size
         Emit32 (LLI (Elem_Size));
      end if;
      Emit ([16#48#, 16#03#, 16#42#, 16#10#]);  --  add rax, [rdx+16]
   end Dynamic_Element;

   --  What an array-ish prefix E gives to reach its elements: through an
   --  access value its target (checked not null); an any-size array its
   --  descriptor; a sized array the address of its elements.
   procedure Gen_Base (E : Expr) is
   begin
      if Is_Access (E.Typ) then
         Gen_Expr (E);
         Null_Check (E);
      elsif Is_Unconstrained (E.Typ) then
         Gen_Expr (E);
      else
         Gen_Address (E);
      end if;
   end Gen_Base;

   --  Element Index of the array that Prefix (a name or a path) holds or
   --  points at (Arr: the array type).
   procedure Element_Of (Arr : Type_Id; Index : Expr; Name : String;
                         Prefix_Sym : Sym_Id; Prefix : Expr) is
      procedure Base is
      begin
         if Prefix /= null then
            Gen_Base (Prefix);
         else
            declare
               S : constant Sym_Info := Sym (Prefix_Sym);
            begin
               if Is_Access (S.Typ) then
                  Load_Sym (S);
                  Test_Rax;
                  Jcc (J_E, Fail_To (Where (Index.Pos) & "   "
                                     & To_String (S.Spelling) & " is null "
                                     & "here: it points at nothing."
                                     & ASCII.LF));
               else
                  Address_Of_Sym (S);
               end if;
            end;
         end if;
      end Base;
      procedure Fixed is new Element_Address (Base);
      procedure Any_Size is new Dynamic_Element (Base);
   begin
      if Is_Unconstrained (Arr) then
         Any_Size (Info (Arr).Elem_Size, Index, Name);
      else
         Fixed (Arr, Index, Name);
      end if;
   end Element_Of;

   --  A part Low .. High of the array Prefix holds or points at: a new
   --  descriptor in the frame slot Temp; its address into rax.
   procedure Gen_Slice (Arr : Type_Id; Rng : Expr; Name : String;
                        Prefix_Sym : Sym_Id; Prefix : Expr; Temp : Integer) is
      T     : constant Type_Info := Info (Arr);
      Empty : constant Label := New_Label;
      Bad   : constant Label := Fail_To
        (Where (Rng.Pos) & "   The part " & Diag.Slice (Rng.Pos, Rng.Len)
         & " goes outside " & Name & "." & ASCII.LF);
   begin
      Gen_Expr (Rng.Left);
      Push_Rax;
      Gen_Expr (Rng.Right);
      Push_Rax;
      if Prefix /= null then
         Gen_Base (Prefix);
      else
         declare
            S : constant Sym_Info := Sym (Prefix_Sym);
         begin
            if Is_Access (S.Typ) then
               Load_Sym (S);
               Test_Rax;
               Jcc (J_E, Fail_To (Where (Rng.Pos) & "   "
                                  & To_String (S.Spelling) & " is null here: "
                                  & "it points at nothing." & ASCII.LF));
            else
               Address_Of_Sym (S);
            end if;
         end;
      end if;
      if T.Unconstrained then
         Emit ([16#48#, 16#8B#, 16#30#]);             --  mov rsi, [rax]
         Emit ([16#48#, 16#8B#, 16#78#, 16#08#]);     --  mov rdi, [rax+8]
         Emit ([16#48#, 16#8B#, 16#50#, 16#10#]);     --  mov rdx, [rax+16]
      else
         Emit ([16#48#, 16#89#, 16#C2#]);             --  mov rdx, rax
         Emit ([16#48#, 16#BE#]);                     --  mov rsi, low
         Emit64 (T.Low);
         Emit ([16#48#, 16#BF#]);                     --  mov rdi, high
         Emit64 (T.High);
      end if;
      Emit ([16#59#, 16#58#]);                        --  pop rcx; pop rax
      --  An empty part (Low > High) is fine anywhere.
      Emit ([16#48#, 16#39#, 16#C8#]);                --  cmp rax, rcx
      Jcc (J_G, Empty);
      Emit ([16#48#, 16#39#, 16#F0#]);                --  cmp rax, rsi
      Jcc (J_L, Bad);
      Emit ([16#48#, 16#39#, 16#F9#]);                --  cmp rcx, rdi
      Jcc (J_G, Bad);
      Place (Empty);
      Emit ([16#49#, 16#89#, 16#C0#]);                --  mov r8, rax
      Emit ([16#49#, 16#29#, 16#F0#]);                --  sub r8, rsi
      if T.Elem_Size = 8 then
         Emit ([16#49#, 16#C1#, 16#E0#, 16#03#]);     --  shl r8, 3
      elsif T.Elem_Size > 1 then
         Emit ([16#4D#, 16#69#, 16#C0#]);             --  imul r8, r8, size
         Emit32 (LLI (T.Elem_Size));
      end if;
      Emit ([16#49#, 16#01#, 16#D0#]);                --  add r8, rdx
      Store_At (Temp, 16#85#);                        --  [temp] := rax
      Store_At (Temp + 8, 16#8D#);                    --  [temp+8] := rcx
      Emit ([16#4C#, 16#89#, 16#85#]);                --  mov [rbp+t+16], r8
      Emit32 (LLI (Temp + 16));
      Emit ([16#48#, 16#8D#, 16#85#]);                --  lea rax, [rbp+temp]
      Emit32 (LLI (Temp));
   end Gen_Slice;

   --  Where the thing E names lives, into rax: a variable, an element of
   --  an array, a field of a record, what an access value points at, or a
   --  path of those.
   procedure Gen_Address (E : Expr) is
   begin
      case E.Kind is
         when E_Name =>
            Address_Of_Sym (Sym (E.Sym));
         when E_Call =>
            declare
               S : constant Sym_Info := Sym (E.Target);
            begin
               if E.Mode /= Call_Element then
                  --  a part (its descriptor), or a function's record or
                  --  array result (its value is its address)
                  Gen_Expr (E);
               else
                  Element_Of (Through (S.Typ), E.Args (1),
                              To_String (S.Spelling), E.Target, null);
               end if;
            end;
         when E_Select =>
            if Is_Access (E.Prefix.Typ) then
               Gen_Expr (E.Prefix);
               Null_Check (E.Prefix);
            else
               Gen_Address (E.Prefix);
            end if;
            if E.Field_Offset > 0 then
               Emit ([16#48#, 16#05#]);              --  add rax, offset
               Emit32 (LLI (E.Field_Offset));
            end if;
         when E_Index =>
            if E.Is_Slice then
               Gen_Expr (E);
            else
               Element_Of (Through (E.Base_Of.Typ), E.Position,
                           Diag.Slice (E.Base_Of.Pos, E.Base_Of.Len),
                           No_Sym, E.Base_Of);
            end if;
         when E_Deref =>
            Gen_Expr (E.Pointer);
            Null_Check (E.Pointer);
         when others =>
            --  A value with no home of its own (a function's result): an
            --  aggregate's value is its address anyway.
            Gen_Expr (E);
      end case;
   end Gen_Address;

   --  How many bytes the thing E names takes where it lives: 1 for an
   --  element of an array of bytes, else 8 (or a whole aggregate).
   function Slot_Size (E : Expr) return Natural is
   begin
      if E.Kind = E_Call and then E.Mode = Call_Element then
         return Info (Through (Sym (E.Target).Typ)).Elem_Size;
      elsif E.Kind = E_Index and then not E.Is_Slice and then not E.Of_Text then
         return Info (Through (E.Base_Of.Typ)).Elem_Size;
      end if;
      return 8;
   end Slot_Size;

   --  The value of the part E names, its address being in rax.
   procedure Load_Part (E : Expr) is
   begin
      if Is_Aggregate (E.Typ) then
         null;                                  --  its value is its address
      elsif Slot_Size (E) = 1 then
         Emit ([16#0F#, 16#B6#, 16#00#]);       --  movzx eax, byte [rax]
      else
         Emit ([16#48#, 16#8B#, 16#00#]);       --  mov rax, [rax]
         if E.Typ = Text_T then
            Fix_Empty_Text;
         end if;
      end if;
   end Load_Part;

   --  Push the address of an array's elements, then how many there are.
   procedure Push_Parts (E : Expr) is
      T : constant Type_Id := Through (E.Typ);
   begin
      if Is_Unconstrained (T) then
         Gen_Base (E);                          --  the descriptor
         Emit ([16#FF#, 16#70#, 16#10#]);       --  push qword [rax+16]
         Emit ([16#48#, 16#8B#, 16#48#, 16#08#]);  --  mov rcx, [rax+8]
         Emit ([16#48#, 16#2B#, 16#08#]);       --  sub rcx, [rax]
         Emit ([16#48#, 16#FF#, 16#C1#]);       --  inc rcx
         Emit ([16#48#, 16#89#, 16#C8#]);       --  mov rax, rcx
         declare
            Ok : constant Label := New_Label;
         begin
            Test_Rax;                           --  an empty part: 0
            Jcc (J_NS, Ok);
            Emit ([16#31#, 16#C0#]);            --  xor eax, eax
            Place (Ok);
         end;
         Push_Rax;
      else
         Gen_Base (E);
         Push_Rax;
         Mov_Rax (Info (T).High - Info (T).Low + 1);
         Push_Rax;
      end if;
   end Push_Parts;

   procedure Gen_Element (E : Expr) is
   begin
      Gen_Address (E);
      Load_Part (E);
   end Gen_Element;

   --  The name of the enumeration value in rax, as text, into rax.
   procedure Gen_Enum_Image (T : Type_Id) is
      Done : constant Label := New_Label;
   begin
      for I in Info (T).First_Field .. Info (T).Last_Field loop
         declare
            S    : constant Sym_Info := Sym (Sym_Id (I));
            Next : constant Label := New_Label;
         begin
            Emit ([16#48#, 16#3D#]);            --  cmp rax, value
            Emit32 (S.Value);
            Jcc (J_NE, Next);
            Load_Text (Add_Text (To_String (S.Spelling)));
            Jmp (Done);
            Place (Next);
         end;
      end loop;
      Load_Text (Add_Text ("?"));
      Place (Done);
   end Gen_Enum_Image;

   --  Compare the value kept in Slot with V (of type T), setting the
   --  flags as for  cmp kept, V.
   procedure Compare_Kept (Slot : Integer; V : Expr; T : Type_Id) is
   begin
      if Info (T).Kind = Text_Type then
         Load_Rax (Slot);
         Push_Rax;
         Gen_Expr (V);
         Push_Rax;
         Call_Runtime ("aegis_compare", 2);
         Emit ([16#31#, 16#C9#]);               --  xor ecx, ecx
      else
         Gen_Expr (V);
         Emit ([16#48#, 16#89#, 16#C1#]);       --  mov rcx, rax
         Load_Rax (Slot);
      end if;
      Cmp_Rax_Rcx;
   end Compare_Kept;

   --  Jump to Yes if the value kept in Slot matches choice C.
   procedure Match_Choice (Slot : Integer; C : Expr; T : Type_Id;
                           Yes : Label) is
   begin
      if C.Kind = E_Binary and then C.B_Op = T_DotDot then
         declare
            No : constant Label := New_Label;
         begin
            Compare_Kept (Slot, C.Left, T);
            Jcc (J_L, No);
            Compare_Kept (Slot, C.Right, T);
            Emit ([16#0F#, 16#8E#]);            --  jle yes
            Rel_To (Yes);
            Place (No);
         end;
      else
         Compare_Kept (Slot, C, T);
         Jcc (J_E, Yes);
      end if;
   end Match_Choice;

   procedure Gen_In (E : Expr) is
      Yes  : constant Label := New_Label;
      Done : constant Label := New_Label;
   begin
      Gen_Expr (E.Subject);
      Store_Rax (E.In_Slot);
      for C of E.Choices loop
         Match_Choice (E.In_Slot, C, E.Subject.Typ, Yes);
      end loop;
      Emit ([16#31#, 16#C0#]);                  --  xor eax, eax
      Jmp (Done);
      Place (Yes);
      Emit ([16#B8#, 1, 0, 0, 0]);              --  mov eax, 1
      Place (Done);
      if E.Negated then
         Emit ([16#48#, 16#83#, 16#F0#, 16#01#]);  --  xor rax, 1
      end if;
   end Gen_In;

   --  A character or a part of the text in rax (called Name).
   procedure Text_Part (Arg : Expr; Name : String; One : Boolean) is
   begin
      Push_Rax;
      if One then
         Gen_Expr (Arg);
         Emit ([16#59#]);                            --  pop rcx (the text)
         declare
            Bad : constant Label := Fail_To
              (Where (Arg.Pos) & "   You asked for character number ", True,
               " of " & Name & "," & ASCII.LF & "   but " & Name
               & " isn't that long." & ASCII.LF);
         begin
            Emit ([16#48#, 16#83#, 16#F8#, 16#01#]);  --  cmp rax, 1
            Jcc (J_L, Bad);
            Emit ([16#48#, 16#3B#, 16#01#]);          --  cmp rax, [rcx]
            Jcc (J_G, Bad);
         end;
         Emit ([16#0F#, 16#B6#, 16#44#, 16#01#, 16#07#]);
         --  movzx eax, byte [rcx+rax+7]
      else
         Gen_Expr (Arg.Left);
         Push_Rax;
         Gen_Expr (Arg.Right);
         Emit ([16#5A#, 16#59#]);                    --  pop rdx; pop rcx
         declare
            Bad : constant Label := Fail_To
              (Where (Arg.Pos) & "   The part " & Diag.Slice (Arg.Pos, Arg.Len)
               & " goes outside " & Name & "." & ASCII.LF);
         begin
            Emit ([16#48#, 16#83#, 16#FA#, 16#01#]);  --  cmp rdx, 1
            Jcc (J_L, Bad);
            Emit ([16#48#, 16#3B#, 16#01#]);          --  cmp rax, [rcx]
            Jcc (J_G, Bad);
            Emit ([16#48#, 16#89#, 16#D6#]);          --  mov rsi, rdx
            Emit ([16#48#, 16#FF#, 16#CE#]);          --  dec rsi
            Emit ([16#48#, 16#39#, 16#C6#]);          --  cmp rsi, rax
            Jcc (J_G, Bad);
         end;
         Emit ([16#51#, 16#52#, 16#50#]);  --  push rcx; push rdx; push rax
         Call_Runtime ("aegis_slice", 3);
      end if;
   end Text_Part;

   procedure Gen_Text_Part (E : Expr) is
      S : constant Sym_Info := Sym (E.Target);
   begin
      Load_Sym (S);
      Text_Part (E.Args (1), To_String (S.Spelling), E.Mode = Call_Index);
   end Gen_Text_Part;

   --  A modular type keeps only the bits below its modulus: wrap around.
   procedure Wrap (T : Type_Id) is
   begin
      Emit ([16#48#, 16#B9#]);                  --  mov rcx, modulus - 1
      Emit64 (Info (T).Modulus - 1);
      Emit ([16#48#, 16#21#, 16#C8#]);          --  and rax, rcx
   end Wrap;

   --  After + - *: a modular result wraps around; any other is checked.
   procedure Overflow_Or_Wrap (E : Expr) is
   begin
      if Is_Modular (E.Typ) then
         Wrap (E.Typ);
      else
         Check_Overflow (E.Op_Pos);
      end if;
   end Overflow_Or_Wrap;

   procedure Gen_Binary (E : Expr) is
   begin
      if E.B_Op in K_And | K_Or and then E.Typ = Boolean_T then
         --  Stop as soon as the answer is known.
         declare
            Done : constant Label := New_Label;
         begin
            Gen_Expr (E.Left);
            Test_Rax;
            Jcc ((if E.B_Op = K_And then J_E else J_NE), Done);
            Gen_Expr (E.Right);
            Place (Done);
         end;
         return;
      end if;

      if E.B_Op = T_Amp then
         Push_As_Text (E.Left);
         Push_As_Text (E.Right);
         Call_Runtime ("aegis_concat", 2);
         return;
      end if;

      if E.B_Op in T_Eq | T_Neq and then Is_Array (E.Left.Typ) then
         --  Arrays: equal when they hold the same elements.
         Push_Parts (E.Left);
         Push_Parts (E.Right);
         Mov_Rax (LLI (Info (E.Left.Typ).Elem_Size));
         Push_Rax;
         Call_Runtime ("aegis_equal_arrays", 5);
         if E.B_Op = T_Neq then
            Emit ([16#48#, 16#83#, 16#F0#, 16#01#]);  --  xor rax, 1
         end if;
         return;
      end if;

      if E.Left.Typ = Text_T then
         --  Comparing text: the runtime answers -1, 0 or 1, which is then
         --  compared with 0.
         Gen_Expr (E.Left);
         Push_Rax;
         Gen_Expr (E.Right);
         Push_Rax;
         Call_Runtime ("aegis_compare", 2);
         Emit ([16#31#, 16#C9#]);                    --  xor ecx, ecx
      else
         Gen_Expr (E.Left);
         Push_Rax;
         Gen_Expr (E.Right);
         Emit ([16#48#, 16#89#, 16#C1#]);            --  mov rcx, rax
         Emit ([16#58#]);                            --  pop rax
      end if;

      case E.B_Op is
         when T_Plus =>
            Emit ([16#48#, 16#01#, 16#C8#]);          --  add rax, rcx
            Overflow_Or_Wrap (E);
         when T_Minus =>
            Emit ([16#48#, 16#29#, 16#C8#]);          --  sub rax, rcx
            Overflow_Or_Wrap (E);
         when T_Star =>
            Emit ([16#48#, 16#0F#, 16#AF#, 16#C1#]);  --  imul rax, rcx
            Overflow_Or_Wrap (E);

         when T_Slash | K_Mod | K_Rem =>
            declare
               Ok   : constant Label := New_Label;
               Done : constant Label := New_Label;
            begin
               Emit ([16#48#, 16#85#, 16#C9#]);       --  test rcx, rcx
               Jcc (J_E, Fail_To (Where (E.Op_Pos) & "   You divided by "
                                  & "zero: " & Diag.Slice (E.Right.Pos,
                                                           E.Right.Len)
                                  & " was 0." & ASCII.LF));
               --  Dividing by -1 is done by hand: the processor itself
               --  would fault on the lowest number divided by -1.
               Emit ([16#48#, 16#83#, 16#F9#, 16#FF#]);  --  cmp rcx, -1
               Jcc (J_NE, Ok);
               if E.B_Op = T_Slash then
                  Emit ([16#48#, 16#F7#, 16#D8#]);    --  neg rax
                  Check_Overflow (E.Op_Pos);
               else
                  Emit ([16#31#, 16#C0#]);            --  xor eax, eax
               end if;
               Jmp (Done);
               Place (Ok);
               Emit ([16#48#, 16#99#]);               --  cqo
               Emit ([16#48#, 16#F7#, 16#F9#]);       --  idiv rcx
               if E.B_Op = K_Rem then
                  --  rem takes the sign of the left side, like Ada.
                  Emit ([16#48#, 16#89#, 16#D0#]);    --  mov rax, rdx
               elsif E.B_Op = K_Mod then
                  --  mod takes the sign of the right side, like Ada.
                  declare
                     Same : constant Label := New_Label;
                  begin
                     Emit ([16#48#, 16#85#, 16#D2#]);  --  test rdx, rdx
                     Jcc (J_E, Same);
                     Emit ([16#48#, 16#89#, 16#D6#]);  --  mov rsi, rdx
                     Emit ([16#48#, 16#31#, 16#CE#]);  --  xor rsi, rcx
                     Jcc (J_NS, Same);
                     Emit ([16#48#, 16#01#, 16#CA#]);  --  add rdx, rcx
                     Place (Same);
                     Emit ([16#48#, 16#89#, 16#D0#]);  --  mov rax, rdx
                  end;
               end if;
               Place (Done);
            end;

         when K_And =>
            Emit ([16#48#, 16#21#, 16#C8#]);          --  and rax, rcx
         when K_Or =>
            Emit ([16#48#, 16#09#, 16#C8#]);          --  or rax, rcx
         when K_Xor =>
            Emit ([16#48#, 16#31#, 16#C8#]);          --  xor rax, rcx

         when T_Eq | T_Neq | T_Lt | T_Le | T_Gt | T_Ge =>
            Cmp_Rax_Rcx;
            Emit ([16#0F#,
                   (case E.B_Op is
                       when T_Eq  => 16#94#,    --  sete al
                       when T_Neq => 16#95#,    --  setne al
                       when T_Lt  => 16#9C#,    --  setl al
                       when T_Le  => 16#9E#,    --  setle al
                       when T_Gt  => 16#9F#,    --  setg al
                       when others => 16#9D#),  --  setge al
                   16#C0#]);
            Emit ([16#0F#, 16#B6#, 16#C0#]);    --  movzx eax, al

         when others =>
            raise Program_Error;
      end case;
   end Gen_Binary;

   procedure Gen_Expr (E : Expr) is
   begin
      case E.Kind is
         when E_Int =>
            Mov_Rax (E.Value);
         when E_Char =>
            Mov_Rax (E.Char_Value);
         when E_Bool =>
            Mov_Rax (if E.Truth then 1 else 0);
         when E_String =>
            Load_Text (Add_Text (To_String (E.Text)));
         when E_Name =>
            declare
               S : constant Sym_Info := Sym (E.Sym);
            begin
               if S.Kind = Sub_Sym and then Param_Offset_Extra (S.Sub) > 0 then
                  Emit ([16#48#, 16#8D#, 16#85#]);   --  lea rax, [rbp+temp]
                  Emit32 (LLI (E.Temp));
                  Push_Rax;
                  Call_Sub (S.Sub);
                  Emit ([16#48#, 16#83#, 16#C4#, 16#08#]);  --  add rsp, 8
               elsif S.Kind = Sub_Sym then
                  Call_Sub (S.Sub);  --  a function, nothing passed
               else
                  Load_Sym (S);
               end if;
            end;
         when E_Call =>
            case E.Mode is
               when Call_Sub =>
                  Gen_Call (E);
               when Call_Convert =>
                  Gen_Expr (E.Args (1));
                  Range_Check (E.Typ, "The converted value", E.Pos);
               when Call_Index | Call_Slice =>
                  Gen_Text_Part (E);
               when Call_Element =>
                  Gen_Element (E);
               when Call_Array_Slice =>
                  Gen_Slice (Through (Sym (E.Target).Typ), E.Args (1),
                             To_String (Sym (E.Target).Spelling), E.Target,
                             null, E.Temp);
               when Call_Builtin =>
                  Gen_Builtin (E);
            end case;
         when E_Unary =>
            Gen_Expr (E.Operand);
            if E.U_Op = T_Minus then
               Emit ([16#48#, 16#F7#, 16#D8#]); --  neg rax
               if Is_Modular (E.Typ) then
                  Wrap (E.Typ);
               else
                  Check_Overflow (E.Pos);
               end if;
            elsif E.Typ = Boolean_T then
               Emit ([16#48#, 16#83#, 16#F0#, 16#01#]);  --  xor rax, 1
            elsif Info (E.Typ).Low = 0 and then Info (E.Typ).High < LLI'Last
              and then ((Unsigned_64 (Info (E.Typ).High) + 1) and Unsigned_64 (Info (E.Typ).High)) = 0
            then
               --  An unsigned type (U8, U16, U32): flip only its own bits.
               Emit ([16#48#, 16#B9#]);                  --  mov rcx, high
               Emit64 (Info (E.Typ).High);
               Emit ([16#48#, 16#31#, 16#C8#]);          --  xor rax, rcx
            else
               Emit ([16#48#, 16#F7#, 16#D0#]);          --  not rax
            end if;
         when E_Binary =>
            Gen_Binary (E);
         when E_In =>
            Gen_In (E);
         when E_Select =>
            Gen_Element (E);
         when E_Index =>
            if E.Of_Text then
               Gen_Expr (E.Base_Of);
               Text_Part (E.Position, Diag.Slice (E.Base_Of.Pos,
                                                  E.Base_Of.Len),
                          not (E.Position.Kind = E_Binary
                               and then E.Position.B_Op = T_DotDot));
            elsif E.Is_Slice then
               Gen_Slice (Through (E.Base_Of.Typ), E.Position,
                          Diag.Slice (E.Base_Of.Pos, E.Base_Of.Len), No_Sym,
                          E.Base_Of, E.Temp);
            else
               Gen_Element (E);
            end if;
         when E_Null =>
            Emit ([16#31#, 16#C0#]);              --  xor eax, eax
         when E_New =>
            declare
               D : constant Type_Id := Info (E.Typ).Designated;
            begin
               if Is_Unconstrained (D) then
                  Gen_Expr (E.New_Low);
                  Push_Rax;
                  Gen_Expr (E.New_High);
                  Push_Rax;
                  Mov_Rax (LLI (Info (D).Elem_Size));
                  Push_Rax;
                  Call_Runtime ("aegis_new_array", 3);
               else
                  Mov_Rax (LLI (Natural'Max (8, Info (D).Size)));
                  Push_Rax;
                  Call_Runtime ("aegis_new", 1);
               end if;
            end;
         when E_Deref =>
            Gen_Address (E);
            Load_Part (E);
      end case;
   end Gen_Expr;

   --  The value of a variable with no starting value.
   procedure Gen_Default (T : Type_Id) is
   begin
      if T = Text_T then
         Load_Text (Empty_Text);
      else
         Emit ([16#31#, 16#C0#]);               --  xor eax, eax
      end if;
   end Gen_Default;

   --  Statements ---------------------------------------------------------

   procedure Gen_Stmts (L : Stmt_Vectors.Vector);

   --  Whether copying Src into a place of type Dst needs the runtime: an
   --  array of any size on either side (the lengths are checked then).
   function Needs_Runtime_Copy (Dst : Type_Id; Src : Expr) return Boolean is
     (Is_Array (Dst) and then Is_Array (Src.Typ)
      and then (Is_Unconstrained (Dst) or else Is_Unconstrained (Src.Typ)));

   --  Copy the array Src into the array Dst (an expression naming where).
   procedure Copy_Array (Dst, Src : Expr) is
   begin
      Push_Parts (Src);
      Push_Parts (Dst);
      --  The lengths must match: on the stack now are Src's address and
      --  length, then Dst's.
      Emit ([16#48#, 16#8B#, 16#44#, 16#24#, 16#10#]);  --  mov rax, [rsp+16]
      Emit ([16#48#, 16#3B#, 16#04#, 16#24#]);          --  cmp rax, [rsp]
      Jcc (J_NE, Fail_To (Where (Src.Pos) & "   This puts ", True,
                          " elements where a different number fit: "
                          & Diag.Slice (Dst.Pos, Dst.Len) & " holds "
                          & (if Is_Unconstrained (Through (Dst.Typ))
                             then "another number."
                             else Diag.Image (Info (Dst.Typ).High
                                              - Info (Dst.Typ).Low + 1) & ".")
                          & ASCII.LF));
      Mov_Rax (LLI (Info (Through (Dst.Typ)).Elem_Size));
      Push_Rax;
      Call_Runtime ("aegis_copy_array", 5);
   end Copy_Array;

   --  An expression naming the variable S (for Copy_Array).
   function Name_Of (Id : Sym_Id) return Expr is
      E : constant Expr := new Expr_Node (E_Name);
   begin
      E.Sym := Id;
      E.Typ := Sym (Id).Typ;
      E.Spelling := Sym (Id).Spelling;
      return E;
   end Name_Of;

   procedure Gen_Stmt (S : Stmt) is
   begin
      case S.Kind is
         when S_Assign =>
            if S.Path /= null and then Needs_Runtime_Copy (S.Path.Typ, S.Value)
            then
               Copy_Array (S.Path, S.Value);
            elsif S.Path = null
              and then Needs_Runtime_Copy (Sym (S.Target_Sym).Typ, S.Value)
            then
               Copy_Array (Name_Of (S.Target_Sym), S.Value);
            elsif S.Path /= null then
               --  A part: an element, a field, or a path of those.
               declare
                  P : constant Expr := S.Path;
               begin
                  Gen_Expr (S.Value);
                  Range_Check (P.Typ,
                               (if P.Kind = E_Call
                                then "Each element of "
                                     & To_String (S.Target_Spelling)
                                else Diag.Slice (P.Pos, P.Len)),
                               S.Value.Pos);
                  Push_Rax;
                  Gen_Address (P);
                  Emit ([16#59#]);                      --  pop rcx
                  if Is_Aggregate (P.Typ) then
                     Emit ([16#48#, 16#89#, 16#CE#]);   --  mov rsi, rcx
                     Emit ([16#48#, 16#89#, 16#C7#]);   --  mov rdi, rax
                     Emit ([16#B9#]);                   --  mov ecx, size
                     Emit32 (LLI (Info (P.Typ).Size));
                     Emit ([16#F3#, 16#A4#]);           --  rep movsb
                  elsif Slot_Size (P) = 1 then
                     Emit ([16#88#, 16#08#]);           --  mov [rax], cl
                  else
                     Emit ([16#48#, 16#89#, 16#08#]);   --  mov [rax], rcx
                  end if;
               end;
            else
               Gen_Expr (S.Value);
               Range_Check (Sym (S.Target_Sym).Typ,
                            To_String (S.Target_Spelling), S.Value.Pos);
               Store_Sym (Sym (S.Target_Sym));
            end if;

         when S_Call =>
            if S.Call.Mode = Call_Builtin then
               Gen_Builtin (S.Call);
            else
               Gen_Call (S.Call);
            end if;

         when S_If =>
            declare
               Done : constant Label := New_Label;
            begin
               for I in 1 .. Natural (S.Conds.Length) loop
                  declare
                     Next : constant Label := New_Label;
                  begin
                     Gen_Expr (S.Conds (I));
                     Test_Rax;
                     Jcc (J_E, Next);
                     Gen_Stmts (S.Branches (I));
                     Jmp (Done);
                     Place (Next);
                  end;
               end loop;
               Gen_Stmts (S.Else_Part);
               Place (Done);
            end;

         when S_While =>
            declare
               Top  : constant Label := New_Label;
               Done : constant Label := New_Label;
            begin
               Place (Top);
               if S.While_Cond /= null then
                  Gen_Expr (S.While_Cond);
                  Test_Rax;
                  Jcc (J_E, Done);
               end if;
               Loop_Ends.Append (Done);
               Gen_Stmts (S.While_Body);
               Loop_Ends.Delete_Last;
               Jmp (Top);
               Place (Done);
            end;

         when S_For =>
            declare
               Top     : constant Label := New_Label;
               Done    : constant Label := New_Label;
               Counter : constant Sym_Info := Sym (S.Var_Sym);
               Who     : constant String :=
                 "The loop counter " & To_String (S.Var_Spelling);
               --  Going up: the counter starts at Low and stops at High
               --  (kept in Hi_Slot); in reverse the other way round.
               From : constant Expr := (if S.Backward then S.High else S.Low);
               To   : constant Expr := (if S.Backward then S.Low else S.High);
            begin
               Gen_Expr (S.Low);
               Push_Rax;
               Gen_Expr (S.High);
               Emit ([16#59#]);                          --  pop rcx (low)
               --  An empty range (1 .. 0) runs the body no times, and its
               --  ends needn't fit the counter's type: only check them
               --  when the loop will run.
               Emit ([16#48#, 16#39#, 16#C1#]);          --  cmp rcx, rax
               Jcc (J_G, Done);
               if S.Backward then
                  Store_Rax (Counter.Offset);            --  start at high
                  Emit ([16#48#, 16#89#, 16#C8#]);       --  mov rax, rcx
                  Store_Rax (S.Hi_Slot);                 --  stop at low
               else
                  Store_Rax (S.Hi_Slot);
                  Emit ([16#48#, 16#89#, 16#C8#]);       --  mov rax, rcx
                  Store_Rax (Counter.Offset);
               end if;
               Load_Rax (Counter.Offset);
               Range_Check (Counter.Typ, Who, From.Pos);
               Load_Rax (S.Hi_Slot);
               Range_Check (Counter.Typ, Who, To.Pos);
               Place (Top);
               Loop_Ends.Append (Done);
               Gen_Stmts (S.For_Body);
               Loop_Ends.Delete_Last;
               --  Stop on reaching the end value rather than stepping
               --  past it, so a loop up to the biggest number is safe.
               Load_Rax (Counter.Offset);
               Load_Rcx (S.Hi_Slot);
               Cmp_Rax_Rcx;
               Jcc (J_E, Done);
               if S.Backward then
                  Emit ([16#48#, 16#83#, 16#E8#, 16#01#]);  --  sub rax, 1
               else
                  Emit ([16#48#, 16#83#, 16#C0#, 16#01#]);  --  add rax, 1
               end if;
               Store_Rax (Counter.Offset);
               Jmp (Top);
               Place (Done);
            end;

         when S_Return =>
            if S.Result /= null and then Param_Offset_Extra (Cur_Sub) > 0 then
               --  A record or array: copy it to where the caller wants it
               --  (passed last, at [rbp+16]), and give back that address.
               declare
                  R : constant Type_Id := Return_Type (Cur_Sub);
               begin
                  if Is_Unconstrained (S.Result.Typ) then
                     Push_Parts (S.Result);
                     Load_Rax (16);
                     Push_Rax;
                     Mov_Rax (Info (R).High - Info (R).Low + 1);
                     Push_Rax;
                     Mov_Rax (LLI (Info (R).Elem_Size));
                     Push_Rax;
                     Call_Runtime ("aegis_copy_array", 5);
                  else
                     Gen_Expr (S.Result);
                     Emit ([16#48#, 16#89#, 16#C6#]);   --  mov rsi, rax
                     Load_Rax (16);
                     Emit ([16#48#, 16#89#, 16#C7#]);   --  mov rdi, rax
                     Emit ([16#B9#]);                   --  mov ecx, size
                     Emit32 (LLI (Info (R).Size));
                     Emit ([16#F3#, 16#A4#]);           --  rep movsb
                  end if;
                  Load_Rax (16);
               end;
            elsif S.Result /= null then
               Gen_Expr (S.Result);
               Range_Check (Return_Type (Cur_Sub),
                            "The result of " & To_String (Cur_Name),
                            S.Result.Pos);
            end if;
            Jmp (Epilogue);

         when S_Print =>
            declare
               Fd : constant Natural := (if S.To_Error then 2 else 1);
            begin
               --  Everything goes through the runtime, which keeps output
               --  in a buffer and writes it in large pieces.
               for It of S.Items loop
                  Mov_Rax (LLI (Fd));
                  Push_Rax;
                  if It.Typ = Boolean_T then
                     declare
                        No   : constant Label := New_Label;
                        Done : constant Label := New_Label;
                     begin
                        Gen_Expr (It);
                        Test_Rax;
                        Jcc (J_E, No);
                        Load_Text (Add_Text ("True"));
                        Jmp (Done);
                        Place (No);
                        Load_Text (Add_Text ("False"));
                        Place (Done);
                     end;
                  elsif It.Typ = Text_T or else It.Typ = Character_T then
                     Gen_Expr (It);
                  elsif Info (It.Typ).Kind = Enum_Type then
                     Gen_Expr (It);
                     Gen_Enum_Image (It.Typ);
                  else
                     Gen_Expr (It);
                     Push_Rax;
                     Call_Runtime ("image", 1);
                  end if;
                  Push_Rax;
                  Call_Runtime ((if It.Typ = Character_T then "aegis_write_char"
                                 else "aegis_write_text"), 2);
               end loop;
               if S.Newline then
                  Mov_Rax (LLI (Fd));
                  Push_Rax;
                  Mov_Rax (10);
                  Push_Rax;
                  Call_Runtime ("aegis_write_char", 2);
               end if;
            end;

         when S_Case =>
            declare
               Done   : constant Label := New_Label;
               Rest   : constant Label := New_Label;
               Bodies : Label_Vectors.Vector;
               T      : constant Type_Id := S.Selector.Typ;
            begin
               Gen_Expr (S.Selector);
               Store_Rax (S.Sel_Slot);
               for I in 1 .. Natural (S.Choices.Length) loop
                  Bodies.Append (New_Label);
                  for C of S.Choices (I) loop
                     Match_Choice (S.Sel_Slot, C, T, Bodies (I));
                  end loop;
               end loop;
               Jmp (Rest);
               for I in 1 .. Natural (S.Alts.Length) loop
                  Place (Bodies (I));
                  Gen_Stmts (S.Alts (I));
                  Jmp (Done);
               end loop;
               Place (Rest);
               Gen_Stmts (S.Others_Part);
               Place (Done);
            end;

         when S_Exit =>
            if S.Exit_Cond /= null then
               Gen_Expr (S.Exit_Cond);
               Test_Rax;
               Jcc (J_NE, Loop_Ends.Last_Element);
            else
               Jmp (Loop_Ends.Last_Element);
            end if;

         when S_Null =>
            null;
      end case;
   end Gen_Stmt;

   procedure Gen_Stmts (L : Stmt_Vectors.Vector) is
   begin
      for S of L loop
         Gen_Stmt (S);
      end loop;
   end Gen_Stmts;

   --  A variable's starting value, stored where it lives.
   procedure Gen_Init (D : Var_Decl) is
      S : constant Sym_Info := Sym (D.Sym);
   begin
      if D.Init /= null and then Needs_Runtime_Copy (S.Typ, D.Init) then
         Copy_Array (Name_Of (D.Sym), D.Init);
         return;
      elsif D.Init /= null then
         Gen_Expr (D.Init);
         Range_Check (S.Typ, To_String (D.Spelling), D.Init.Pos);
      elsif Is_Aggregate (S.Typ) then
         --  Every element or field starts at zero (and text at "").
         Address_Of_Sym (S);
         Emit ([16#48#, 16#89#, 16#C7#]);       --  mov rdi, rax
         Emit ([16#31#, 16#C0#]);               --  xor eax, eax
         Emit ([16#B9#]);                       --  mov ecx, size
         Emit32 (LLI (Info (S.Typ).Size));
         Emit ([16#F3#, 16#AA#]);               --  rep stosb
         return;
      else
         Gen_Default (S.Typ);
      end if;
      Store_Sym (S);
   end Gen_Init;

   procedure Gen_Sub (Sub : Subprogram; Index : Positive) is
   begin
      Cur_Sub := Index;
      Cur_Name := Sub.Spelling;
      Epilogue := New_Label;
      Place (Sub_Labels (Index));
      Emit ([16#55#]);                          --  push rbp
      Emit ([16#48#, 16#89#, 16#E5#]);          --  mov rbp, rsp
      if Sub.Frame_Size > 0 then
         Emit ([16#48#, 16#81#, 16#EC#]);       --  sub rsp, frame size
         Emit32 (LLI (Sub.Frame_Size));
      end if;
      for D of Sub.Decls loop
         Gen_Init (D);
      end loop;
      Gen_Stmts (Sub.Code);
      if Sub.Is_Function then
         Jmp (Fail_To (Where (Sub.End_Pos) & "   The function "
                       & To_String (Sub.Spelling) & " reached its end "
                       & "without giving back a value." & ASCII.LF));
      end if;
      Place (Epilogue);
      Emit ([16#48#, 16#89#, 16#EC#]);          --  mov rsp, rbp
      Emit ([16#5D#]);                          --  pop rbp
      Emit ([16#C3#]);                          --  ret
   end Gen_Sub;

   --  Print the number in rax to the file descriptor in edi.
   procedure Gen_Print_Int is
      Negative : constant Label := New_Label;
      Again    : constant Label := New_Label;
      Signed   : constant Label := New_Label;
   begin
      Place (Print_Int);
      Emit ([16#53#]);                          --  push rbx
      Emit ([16#48#, 16#83#, 16#EC#, 16#20#]);  --  sub rsp, 32
      Emit ([16#48#, 16#89#, 16#C3#]);          --  mov rbx, rax
      Emit ([16#48#, 16#8D#, 16#74#, 16#24#, 16#20#]);  --  lea rsi, [rsp+32]
      --  Work with the number made negative: every 64-bit number has a
      --  negative twin, but the lowest one has no positive twin.
      Test_Rax;
      Jcc (J_L, Negative);
      Emit ([16#48#, 16#F7#, 16#D8#]);          --  neg rax
      Place (Negative);
      Emit ([16#B9#, 10, 0, 0, 0]);             --  mov ecx, 10
      Place (Again);
      Emit ([16#48#, 16#99#]);                  --  cqo
      Emit ([16#48#, 16#F7#, 16#F9#]);          --  idiv rcx
      Emit ([16#48#, 16#F7#, 16#DA#]);          --  neg rdx
      Emit ([16#80#, 16#C2#, 16#30#]);          --  add dl, '0'
      Emit ([16#48#, 16#FF#, 16#CE#]);          --  dec rsi
      Emit ([16#88#, 16#16#]);                  --  mov [rsi], dl
      Test_Rax;
      Jcc (J_NE, Again);
      Emit ([16#48#, 16#85#, 16#DB#]);          --  test rbx, rbx
      Jcc (J_NS, Signed);
      Emit ([16#48#, 16#FF#, 16#CE#]);          --  dec rsi
      Emit ([16#C6#, 16#06#, 16#2D#]);          --  mov byte [rsi], '-'
      Place (Signed);
      Emit ([16#48#, 16#8D#, 16#54#, 16#24#, 16#20#]);  --  lea rdx, [rsp+32]
      Emit ([16#48#, 16#29#, 16#F2#]);          --  sub rdx, rsi
      Sys_Write;
      Emit ([16#48#, 16#83#, 16#C4#, 16#20#]);  --  add rsp, 32
      Emit ([16#5B#]);                          --  pop rbx
      Emit ([16#C3#]);                          --  ret
   end Gen_Print_Int;

   procedure Gen_Stubs is
   begin
      for S of Stubs loop
         Place (S.L);
         Emit ([16#48#, 16#89#, 16#C3#]);       --  mov rbx, rax (the value)
         Call_Runtime ("aegis_flush", 0);       --  what was printed first
         Write (2, To_String (S.Pre));
         if S.Has_Value then
            Emit ([16#48#, 16#89#, 16#D8#]);    --  mov rax, rbx
            Emit ([16#BF#, 2, 0, 0, 0]);        --  mov edi, 2
            Call (Print_Int);
         end if;
         Write (2, To_String (S.Post));
         Sys_Exit_1;
      end loop;
   end Gen_Stubs;

   --  Where the global variables start, counted from the first byte of
   --  code. A Linux program has them at Global_Base (a load segment of
   --  their own); a UEFI image has them straight after the code and text.
   function Globals_From_Code return LLI is
     (if For_Uefi then (LLI (Code.Length) + LLI (Data.Length) + 15) / 16 * 16
      elsif For_Library then Library_Globals
      else Global_Base - (16#400000# + 64 + 2 * 56));

   procedure Resolve is
   begin
      for F of Fixups loop
         declare
            Next : constant LLI := LLI (F.At_Pos) + 4;
            Dest : constant LLI :=
              (case F.Kind is
                  when To_Label  => LLI (Labels (F.Target)),
                  when To_Data   => LLI (Code.Length) + LLI (F.Target),
                  when To_Global => Globals_From_Code + LLI (F.Target));
            U    : constant Unsigned_32 :=
              Unsigned_32 ((Dest - Next) mod 2**32);
         begin
            if F.Kind = To_Label and then Labels (F.Target) < 0 then
               raise Program_Error with "label never placed";
            end if;
            for K in 0 .. 3 loop
               Code (F.At_Pos + K) :=
                 Byte (Shift_Right (U, 8 * K) and 16#FF#);
            end loop;
         end;
      end loop;
   end Resolve;

   --  The file: an ELF header, two program headers (the code and text,
   --  read-only; the global variables, zeroed by the kernel), then the
   --  code and the text.
   procedure Write_Elf (Path : String) is
      use Ada.Streams;
      use Ada.Streams.Stream_IO;
      Base    : constant := 16#400000#;
      Headers : constant := 64 + 2 * 56;
      Total   : constant LLI :=
        Headers + LLI (Code.Length) + LLI (Data.Length);
      Vars    : constant LLI :=
        LLI'Max (4096, (LLI (Global_Size) + 4095) / 4096 * 4096);
      Bin     : Byte_Vectors.Vector;
      F       : File_Type;

      procedure Put (B : Bytes) is
      begin
         for X of B loop
            Bin.Append (X);
         end loop;
      end Put;

      procedure Put_N (V : LLI; N : Positive) is
      begin
         for K in 0 .. N - 1 loop
            Bin.Append (Byte ((V / 2**(8 * K)) mod 256));
         end loop;
      end Put_N;
   begin
      Put ([16#7F#, Character'Pos ('E'), Character'Pos ('L'),
            Character'Pos ('F'), 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
      Put_N (2, 2);                 --  an executable
      Put_N (16#3E#, 2);            --  for x86-64
      Put_N (1, 4);                 --  ELF version 1
      Put_N (Base + Headers, 8);    --  start at the first byte of code
      Put_N (64, 8);                --  program headers follow this one
      Put_N (0, 8);                 --  no section headers
      Put_N (0, 4);                 --  flags
      Put_N (64, 2);                --  ELF header size
      Put_N (56, 2);                --  program header size
      Put_N (2, 2);                 --  two program headers
      Put_N (64, 2);
      Put_N (0, 2);
      Put_N (0, 2);

      Put_N (1, 4);                 --  PT_LOAD: code and text
      Put_N (5, 4);                 --  readable and executable
      Put_N (0, 8);                 --  from the start of the file
      Put_N (Base, 8);
      Put_N (Base, 8);
      Put_N (Total, 8);
      Put_N (Total, 8);
      Put_N (16#1000#, 8);

      Put_N (1, 4);                 --  PT_LOAD: global variables
      Put_N (6, 4);                 --  readable and writable
      Put_N (0, 8);                 --  nothing from the file:
      Put_N (Global_Base, 8);
      Put_N (Global_Base, 8);
      Put_N (0, 8);                 --  the kernel fills it with zeroes
      Put_N (Vars, 8);
      Put_N (16#1000#, 8);

      for B of Code loop
         Bin.Append (B);
      end loop;
      for B of Data loop
         Bin.Append (B);
      end loop;

      declare
         Out_Bytes : Stream_Element_Array
           (1 .. Stream_Element_Offset (Bin.Length));
         I : Stream_Element_Offset := 1;
      begin
         for B of Bin loop
            Out_Bytes (I) := Stream_Element (B);
            I := I + 1;
         end loop;
         Create (F, Out_File, Path);
         Write (F, Out_Bytes);
         Close (F);
      end;
      GNAT.OS_Lib.Set_Executable (Path);
   end Write_Elf;

   --  A UEFI application: a PE32+ file with one section holding the code,
   --  the text and (zeroed by the firmware's loader) the global variables,
   --  and a .reloc section with nothing to relocate (the code only uses
   --  addresses relative to itself, so it runs wherever it is loaded).
   procedure Write_Pe (Path : String) is
      use Ada.Streams;
      use Ada.Streams.Stream_IO;
      File_Align : constant := 16#200#;
      Sect_Align : constant := 16#1000#;
      function Up (V, A : LLI) return LLI is ((V + A - 1) / A * A);
      Header_Size : constant LLI := Up (64 + 4 + 20 + 240 + 2 * 40, File_Align);
      Body_Len    : constant LLI := LLI (Code.Length) + LLI (Data.Length);
      Text_Raw    : constant LLI := Up (Body_Len, File_Align);
      Text_Virt   : constant LLI := Globals_From_Code + LLI (Global_Size);
      Text_Rva    : constant LLI := Sect_Align;
      Reloc_Rva   : constant LLI := Text_Rva + Up (Text_Virt, Sect_Align);
      Reloc_Raw   : constant LLI := File_Align;
      Image_Size  : constant LLI := Reloc_Rva + Sect_Align;
      Bin         : Byte_Vectors.Vector;
      F           : File_Type;

      procedure Put_N (V : LLI; N : Positive) is
      begin
         for K in 0 .. N - 1 loop
            Bin.Append (Byte ((V / 2**(8 * K)) mod 256));
         end loop;
      end Put_N;

      procedure Put_Name (S : String) is
      begin
         for K in 1 .. 8 loop
            Bin.Append ((if K <= S'Length then Character'Pos (S (K)) else 0));
         end loop;
      end Put_Name;

      procedure Pad_To (Len : LLI) is
      begin
         while LLI (Bin.Length) < Len loop
            Bin.Append (0);
         end loop;
      end Pad_To;
   begin
      --  The DOS header: only "MZ" and where the PE header is matter.
      Put_N (16#5A4D#, 2);
      Pad_To (16#3C#);
      Put_N (64, 4);
      Pad_To (64);
      Put_N (16#4550#, 4);              --  "PE\0\0"

      --  COFF header
      Put_N (16#8664#, 2);              --  x86-64
      Put_N (2, 2);                     --  two sections
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (240, 2);                   --  optional header size
      Put_N (16#0022#, 2);              --  executable, large addresses

      --  Optional header (PE32+)
      Put_N (16#020B#, 2);
      Put_N (0, 2);                     --  linker version
      Put_N (Text_Raw, 4);              --  size of code
      Put_N (Reloc_Raw, 4);             --  size of initialised data
      Put_N (0, 4);                     --  size of zeroed data
      Put_N (Text_Rva, 4);              --  entry point: the first byte of code
      Put_N (Text_Rva, 4);              --  base of code
      Put_N (16#1000_0000#, 8);         --  preferred load address
      Put_N (Sect_Align, 4);
      Put_N (File_Align, 4);
      Put_N (0, 4);                     --  OS version
      Put_N (0, 4);                     --  image version
      Put_N (0, 4);                     --  subsystem version
      Put_N (0, 4);
      Put_N (Image_Size, 4);
      Put_N (Header_Size, 4);
      Put_N (0, 4);                     --  checksum
      Put_N (10, 2);                    --  subsystem: EFI application
      Put_N (16#0040#, 2);              --  may be loaded anywhere
      Put_N (16#10000#, 8);             --  stack reserve, commit
      Put_N (16#10000#, 8);
      Put_N (16#10000#, 8);             --  heap reserve, commit
      Put_N (16#10000#, 8);
      Put_N (0, 4);
      Put_N (16, 4);                    --  16 data directories
      for D in 0 .. 15 loop
         if D = 5 then                  --  base relocations
            Put_N (Reloc_Rva, 4);
            Put_N (8, 4);
         else
            Put_N (0, 8);
         end if;
      end loop;

      --  Section headers
      Put_Name (".text");
      Put_N (Text_Virt, 4);
      Put_N (Text_Rva, 4);
      Put_N (Text_Raw, 4);
      Put_N (Header_Size, 4);
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (16#E000_0060#, 4);         --  code, data; read, write, execute
      Put_Name (".reloc");
      Put_N (8, 4);
      Put_N (Reloc_Rva, 4);
      Put_N (Reloc_Raw, 4);
      Put_N (Header_Size + Text_Raw, 4);
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (0, 4);
      Put_N (16#4200_0040#, 4);         --  data; read, discardable

      Pad_To (Header_Size);
      for B of Code loop
         Bin.Append (B);
      end loop;
      for B of Data loop
         Bin.Append (B);
      end loop;
      Pad_To (Header_Size + Text_Raw);
      Put_N (Text_Rva, 4);              --  one block with nothing in it
      Put_N (8, 4);
      Pad_To (Header_Size + Text_Raw + Reloc_Raw);

      declare
         Out_Bytes : Stream_Element_Array
           (1 .. Stream_Element_Offset (Bin.Length));
         I : Stream_Element_Offset := 1;
      begin
         for B of Bin loop
            Out_Bytes (I) := Stream_Element (B);
            I := I + 1;
         end loop;
         Create (F, Out_File, Path);
         Write (F, Out_Bytes);
         Close (F);
      end;
   end Write_Pe;


   --  Shared libraries ----------------------------------------------------
   --
   --  A C program calls an exported subprogram the C way (System V AMD64):
   --  the values in rdi, rsi, rdx, rcx, r8, r9, the result in rax, and
   --  rbx, rbp and r12 .. r15 must come back unchanged. Each export gets a
   --  small piece of code that keeps those six, takes the values from the
   --  registers (only the bits their type needs: a C int fills 32), checks
   --  them, pushes them the Aegis way and calls the subprogram.
   --
   --  The runtime keeps its memory in global variables, so only one thread
   --  may be inside the library at a time: the piece takes a lock
   --  (Aegis_Library_Lock) first, waiting (sched_yield) while another
   --  thread has it, and gives it back after.

   type Export_Place is record
      Start, Size : Natural := 0;
      Is_Data     : Boolean := False;   --  Start is then in Data
   end record;
   package Place_Vectors is new Ada.Containers.Vectors (Positive, Export_Place);
   Export_Places : Place_Vectors.Vector;
   Init_Start    : Natural := 0;

   procedure Push_Kept is
   begin
      Emit ([16#53#, 16#55#]);                            --  push rbx, rbp
      Emit ([16#41#, 16#54#, 16#41#, 16#55#, 16#41#, 16#56#, 16#41#, 16#57#]);  --  push r12 .. r15
   end Push_Kept;

   procedure Pop_Kept is
   begin
      Emit ([16#41#, 16#5F#, 16#41#, 16#5E#, 16#41#, 16#5D#, 16#41#, 16#5C#]);  --  pop r15 .. r12
      Emit ([16#5D#, 16#5B#]);                            --  pop rbp, rbx
   end Pop_Kept;

   --  A variadic export keeps, on its stack, what C's va_start would: the
   --  six value registers and the eight xmm ones (the register save area,
   --  176 bytes), then a va_list (gp_offset, fp_offset, the caller's
   --  stack values, the save area), then the previous Aegis_C_Va (a C
   --  function the library calls may call into the library again).
   Va_Frame : constant := 208;

   procedure Gen_Export (E : Export_Decl) is
   begin
      if E.Is_Data then
         --  A number C programs read: 8 bytes in the read-only part.
         while Natural (Data.Length) mod 8 /= 0 loop
            Data.Append (0);
         end loop;
         declare
            Off : constant Natural := Natural (Data.Length);
            U   : constant Unsigned_64 := Unsigned_64'Mod (E.Value);
         begin
            for K in 0 .. 7 loop
               Data.Append (Byte (Shift_Right (U, 8 * K) and 16#FF#));
            end loop;
            Export_Places.Append
              (Export_Place'(Off, (if E.Value in -2**31 .. 2**32 - 1 then 4 else 8), True));
         end;
         return;
      end if;
      declare
      Types : constant Type_Id_Vectors.Vector := Param_Types (E.Sub);
      N     : constant Natural := Natural (Types.Length);
      Spin  : constant Label := New_Label;
      Got   : constant Label := New_Label;
      Kept  : constant Label := New_Label;
      Lock  : constant Integer := Sym (Find ("aegis_library_lock")).Offset;
      Depth : constant Integer := Sym (Find ("aegis_library_depth")).Offset;
      Va    : constant Integer := Sym (Find ("aegis_c_va")).Offset;
      type Three is array (1 .. 6) of Bytes (1 .. 3);
      --  The C registers into ones that survive the checks and the lock
      --  (rbx, r12, r13, r14, r15, rbp), then each from there into rax.
      Keep : constant Three :=
        [[16#48#, 16#89#, 16#FB#], [16#49#, 16#89#, 16#F4#],
         [16#49#, 16#89#, 16#D5#], [16#49#, 16#89#, 16#CE#],
         [16#4D#, 16#89#, 16#C7#], [16#4C#, 16#89#, 16#CD#]];
      Take : constant Three :=
        [[16#48#, 16#89#, 16#D8#], [16#4C#, 16#89#, 16#E0#],
         [16#4C#, 16#89#, 16#E8#], [16#4C#, 16#89#, 16#F0#],
         [16#4C#, 16#89#, 16#F8#], [16#48#, 16#89#, 16#E8#]];
      --  mov [rsp+8*K], reg for rdi .. r9
      Save : constant Three :=
        [[16#48#, 16#89#, 16#BC#], [16#48#, 16#89#, 16#B4#],
         [16#48#, 16#89#, 16#94#], [16#48#, 16#89#, 16#8C#],
         [16#4C#, 16#89#, 16#84#], [16#4C#, 16#89#, 16#8C#]];
      Start : constant Natural := Natural (Code.Length);
      Pushed : constant LLI := LLI (8 * N);
   begin
      Push_Kept;
      if E.Variadic then
         Emit ([16#48#, 16#81#, 16#EC#]);                 --  sub rsp, frame
         Emit32 (Va_Frame);
         for K in 1 .. 6 loop
            Emit (Save (K));                              --  mov [rsp+..], reg
            Emit ([16#24#]);
            Emit32 (LLI (8 * (K - 1)));
         end loop;
         for K in 0 .. 7 loop
            Emit ([16#0F#, 16#11#, Byte (16#84# + 8 * K), 16#24#]);  --  movups [rsp+..], xmmK
            Emit32 (LLI (48 + 16 * K));
         end loop;
         Emit ([16#C7#, 16#84#, 16#24#]);                 --  gp_offset: past the fixed
         Emit32 (176);
         Emit32 (LLI (8 * N));
         Emit ([16#C7#, 16#84#, 16#24#]);                 --  fp_offset: none used
         Emit32 (180);
         Emit32 (48);
         Emit ([16#48#, 16#8D#, 16#84#, 16#24#]);         --  lea rax, the caller's stack values
         Emit32 (Va_Frame + 48 + 8);
         Emit ([16#48#, 16#89#, 16#84#, 16#24#]);         --  overflow_arg_area
         Emit32 (184);
         Emit ([16#48#, 16#89#, 16#E0#]);                 --  mov rax, rsp
         Emit ([16#48#, 16#89#, 16#84#, 16#24#]);         --  reg_save_area
         Emit32 (192);
      end if;
      for J in 1 .. N loop
         Emit (Keep (J));
      end loop;
      for J in 1 .. N loop
         Emit (Take (J));
         case C_Bits (Types (J)) is
            when 1 =>
               Emit ([16#85#, 16#C0#]);                   --  test eax, eax
               Emit ([16#0F#, 16#95#, 16#C0#]);           --  setne al
               Emit ([16#0F#, 16#B6#, 16#C0#]);           --  movzx eax, al
            when 32 =>
               if Info (Types (J)).Low < 0 then
                  Emit ([16#48#, 16#63#, 16#C0#]);        --  movsxd rax, eax
               else
                  Emit ([16#89#, 16#C0#]);                --  mov eax, eax
               end if;
            when others =>
               null;
         end case;
         Range_Check (Types (J), "The value " & Param_Name (E.Sub, J)
                      & " a C program passed to " & To_String (E.C_Name),
                      E.Pos);
         Push_Rax;
      end loop;
      if not E.Unlocked then
         --  The lock holds the thread that is in (its thread pointer, fs:0),
         --  and how deep: a C function the library calls (Unchecked_C_Call)
         --  may call into it again on the same thread.
         Emit ([16#64#, 16#48#, 16#8B#, 16#14#, 16#25#, 0, 0, 0, 0]);  --  mov rdx, fs:[0]
         Emit ([16#48#, 16#39#, 16#15#]);                    --  cmp [rip+lock], rdx
         Rel_Global (Lock);
         Jcc (J_E, Got);
         Place (Spin);
         Emit ([16#31#, 16#C0#]);                            --  xor eax, eax
         Emit ([16#F0#, 16#48#, 16#0F#, 16#B1#, 16#15#]);    --  lock cmpxchg [rip+lock], rdx
         Rel_Global (Lock);
         Jcc (J_E, Got);
         Emit ([16#B8#, 24, 0, 0, 0]);                       --  mov eax, 24 (sched_yield)
         Emit ([16#0F#, 16#05#]);                            --  syscall
         Jmp (Spin);
         Place (Got);
         Emit ([16#48#, 16#FF#, 16#05#]);                 --  inc qword [rip+depth]
         Rel_Global (Depth);
      end if;
      if E.Variadic then
         Emit ([16#4C#, 16#8B#, 16#1D#]);                 --  mov r11, [rip+va]
         Rel_Global (Va);
         Emit ([16#4C#, 16#89#, 16#9C#, 16#24#]);         --  keep it in the frame
         Emit32 (Pushed + 200);
         Emit ([16#4C#, 16#8D#, 16#9C#, 16#24#]);         --  lea r11, the va_list
         Emit32 (Pushed + 176);
         Emit ([16#4C#, 16#89#, 16#1D#]);                 --  mov [rip+va], r11
         Rel_Global (Va);
      end if;
      Call_Sub (E.Sub);
      if N > 0 then
         Emit ([16#48#, 16#81#, 16#C4#]);                 --  add rsp, 8 * N
         Emit32 (Pushed);
      end if;
      if E.Variadic then
         Emit ([16#48#, 16#8B#, 16#8C#, 16#24#]);         --  mov rcx, the previous va
         Emit32 (200);
         Emit ([16#48#, 16#89#, 16#0D#]);                 --  mov [rip+va], rcx
         Rel_Global (Va);
      end if;
      if not E.Unlocked then
         Emit ([16#48#, 16#FF#, 16#0D#]);                 --  dec qword [rip+depth]
         Rel_Global (Depth);
         Jcc (J_NE, Kept);
         Emit ([16#31#, 16#C9#]);                         --  xor ecx, ecx
         Emit ([16#48#, 16#89#, 16#0D#]);                 --  mov [rip+lock], rcx
         Rel_Global (Lock);
         Place (Kept);
      end if;
      if E.Variadic then
         Emit ([16#48#, 16#81#, 16#C4#]);                 --  add rsp, frame
         Emit32 (Va_Frame);
      end if;
      Pop_Kept;
      Emit ([16#C3#]);                                    --  ret
      Export_Places.Append (Export_Place'(Start, Natural (Code.Length) - Start, False));
      end;
   end Gen_Export;

   --  The shared object's layout: ELF header, program headers, then (all
   --  read-only, one load segment) the code and text, the symbol hash
   --  table, the symbols, their names, their versions, the dynamic
   --  section; then the global variables (zeroed) in a second segment.
   --  Section headers go at the end, for tools (readelf, the linker).

   So_Phnum   : constant := 4;
   So_Headers : constant := 64 + So_Phnum * 56;

   Dyn_Str  : Byte_Vectors.Vector;     --  the names (.dynstr)

   function Add_Str (S : String) return Natural is
      Off : constant Natural := Natural (Dyn_Str.Length);
   begin
      for C of S loop
         Dyn_Str.Append (Byte (Character'Pos (C)));
      end loop;
      Dyn_Str.Append (0);
      return Off;
   end Add_Str;

   function Elf_Hash (S : String) return Unsigned_32 is
      H, G : Unsigned_32 := 0;
   begin
      for C of S loop
         H := Shift_Left (H, 4) + Character'Pos (C);
         G := H and 16#F000_0000#;
         if G /= 0 then
            H := H xor Shift_Right (G, 24);
         end if;
         H := H and not G;
      end loop;
      return H;
   end Elf_Hash;

   function Up (V, To : LLI) return LLI is ((V + To - 1) / To * To);

   --  Everything about the file but the code, worked out before the code's
   --  references to the globals are filled in (they depend on where the
   --  globals go).
   Soname_Off                 : Natural := 0;
   Hash_At, Sym_At, Str_At    : LLI := 0;
   Ver_At, Verdef_At, Dyn_At  : LLI := 0;
   Load_End, Globals_At       : LLI := 0;
   Vars_Size                  : LLI := 0;
   package String_Vectors is new Ada.Containers.Vectors
     (Positive, Unbounded_String);
   Versions  : String_Vectors.Vector;   --  distinct version names, in order
   package Count_Vectors is new Ada.Containers.Vectors (Positive, Integer);
   Ver_Names : Count_Vectors.Vector;    --  their offsets in Dyn_Str
   Sym_Names : Count_Vectors.Vector;    --  each export's name's offset
   N_Dyn     : Natural := 0;

   procedure Plan_Library (P : Program; Soname : String) is
      N_Sym : constant LLI := LLI (P.Exports.Length) + 1;
   begin
      Dyn_Str.Clear;
      Versions.Clear;
      Ver_Names.Clear;
      Sym_Names.Clear;
      Dyn_Str.Append (0);
      Soname_Off := Add_Str (Soname);
      for E of P.Exports loop
         Sym_Names.Append (Add_Str (To_String (E.C_Name)));
         if E.Version /= Null_Unbounded_String
           and then not Versions.Contains (E.Version)
         then
            Versions.Append (E.Version);
            Ver_Names.Append (Add_Str (To_String (E.Version)));
         end if;
      end loop;
      Hash_At := Up (So_Headers + LLI (Code.Length) + LLI (Data.Length), 8);
      Sym_At := Up (Hash_At + 4 * (2 + N_Sym + N_Sym), 8);
      Str_At := Sym_At + 24 * N_Sym;
      Ver_At := Up (Str_At + LLI (Dyn_Str.Length), 2);
      Verdef_At := Up (Ver_At + 2 * N_Sym, 4);
      Dyn_At := Up (Verdef_At + 28 * (LLI (Versions.Length) + (if Versions.Is_Empty then 0 else 1)), 8);
      N_Dyn := 8 + (if Versions.Is_Empty then 0 else 3);
      Load_End := Dyn_At + 16 * LLI (N_Dyn);
      Globals_At := Up (Load_End, 4096);
      Vars_Size := LLI'Max (4096, Up (LLI (Global_Size), 4096));
      Library_Globals := Globals_At - So_Headers;
   end Plan_Library;

   procedure Write_So (P : Program; Path : String; Soname : String) is
      use Ada.Streams;
      use Ada.Streams.Stream_IO;
      Bin   : Byte_Vectors.Vector;
      F     : File_Type;
      N_Sym : constant Natural := Natural (P.Exports.Length) + 1;
      N_Ver : constant Natural :=
        (if Versions.Is_Empty then 0 else Natural (Versions.Length) + 1);
      Sh_Names : Byte_Vectors.Vector;

      procedure Put_N (V : LLI; N : Positive) is
         U : constant Unsigned_64 := Unsigned_64'Mod (V);
      begin
         for K in 0 .. N - 1 loop
            Bin.Append (Byte (Shift_Right (U, 8 * K) and 16#FF#));
         end loop;
      end Put_N;

      procedure Pad_To (Off : LLI) is
      begin
         while LLI (Bin.Length) < Off loop
            Bin.Append (0);
         end loop;
      end Pad_To;

      function Sh_Name (S : String) return LLI is
         Off : constant LLI := LLI (Sh_Names.Length);
      begin
         for C of S loop
            Sh_Names.Append (Byte (Character'Pos (C)));
         end loop;
         Sh_Names.Append (0);
         return Off;
      end Sh_Name;

      procedure Program_Header (Kind, Flags : LLI; Off, Addr, File_Size,
                                Mem_Size, Align : LLI) is
      begin
         Put_N (Kind, 4);
         Put_N (Flags, 4);
         Put_N (Off, 8);
         Put_N (Addr, 8);
         Put_N (Addr, 8);
         Put_N (File_Size, 8);
         Put_N (Mem_Size, 8);
         Put_N (Align, 8);
      end Program_Header;

      procedure Dyn (Tag, Value : LLI) is
      begin
         Put_N (Tag, 8);
         Put_N (Value, 8);
      end Dyn;

      Version_Of : Count_Vectors.Vector;   --  each symbol's version index
      Sh_At      : LLI;
      N_Sec      : constant := 10;
   begin
      Version_Of.Append (0);                       --  the null symbol
      for E of P.Exports loop
         if E.Version = Null_Unbounded_String then
            Version_Of.Append (1);                 --  the library's own
         else
            Version_Of.Append (Versions.Find_Index (E.Version) + 1);
         end if;
      end loop;

      --  ELF header
      for B of Bytes'([16#7F#, Character'Pos ('E'), Character'Pos ('L'),
                       Character'Pos ('F'), 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0])
      loop
         Bin.Append (B);
      end loop;
      Put_N (3, 2);                    --  a shared object
      Put_N (16#3E#, 2);               --  for x86-64
      Put_N (1, 4);
      Put_N (0, 8);                    --  no entry point
      Put_N (64, 8);                   --  program headers
      Put_N (0, 8);                    --  section headers: filled in below
      Put_N (0, 4);
      Put_N (64, 2);
      Put_N (56, 2);
      Put_N (So_Phnum, 2);
      Put_N (64, 2);
      Put_N (N_Sec, 2);
      Put_N (N_Sec - 1, 2);            --  the section names: the last one

      --  Program headers
      Program_Header (1, 5, 0, 0, Load_End, Load_End, 16#1000#);
      Program_Header (1, 6, 0, Globals_At, 0, Vars_Size, 16#1000#);
      Program_Header (2, 4, Dyn_At, Dyn_At, 16 * LLI (N_Dyn),
                      16 * LLI (N_Dyn), 8);                 --  PT_DYNAMIC
      Program_Header (16#6474E551#, 6, 0, 0, 0, 0, 16);    --  PT_GNU_STACK: not executable

      --  Code and text
      for B of Code loop
         Bin.Append (B);
      end loop;
      for B of Data loop
         Bin.Append (B);
      end loop;

      --  The hash table (SysV): one bucket per symbol
      Pad_To (Hash_At);
      declare
         Buckets : array (0 .. N_Sym - 1) of LLI := [others => 0];
         Chains  : array (0 .. N_Sym - 1) of LLI := [others => 0];
         B       : Natural;
      begin
         for I in 1 .. N_Sym - 1 loop
            B := Natural (Elf_Hash (To_String (P.Exports (I).C_Name))
                          mod Unsigned_32 (N_Sym));
            Chains (I) := Buckets (B);
            Buckets (B) := LLI (I);
         end loop;
         Put_N (LLI (N_Sym), 4);
         Put_N (LLI (N_Sym), 4);
         for X of Buckets loop
            Put_N (X, 4);
         end loop;
         for X of Chains loop
            Put_N (X, 4);
         end loop;
      end;

      --  The symbols: the null one, then the exports (global functions)
      Pad_To (Sym_At);
      Put_N (0, 8);
      Put_N (0, 8);
      Put_N (0, 8);
      for I in 1 .. N_Sym - 1 loop
         Put_N (LLI (Sym_Names (I)), 4);
         if Export_Places (I).Is_Data then
            Put_N (16#11#, 1);                    --  global, data
         else
            Put_N (16#12#, 1);                    --  global, function
         end if;
         Put_N (0, 1);                            --  default visibility
         Put_N (1, 2);                            --  in section 1 (.text)
         Put_N (So_Headers + LLI (Export_Places (I).Start)
                + (if Export_Places (I).Is_Data then LLI (Code.Length) else 0), 8);
         Put_N (LLI (Export_Places (I).Size), 8);
      end loop;

      Pad_To (Str_At);
      Bin.Append_Vector (Dyn_Str);

      --  Each symbol's version
      Pad_To (Ver_At);
      for V of Version_Of loop
         Put_N (LLI (V), 2);
      end loop;

      --  The versions defined: the library itself (index 1), then each
      Pad_To (Verdef_At);
      for I in 1 .. N_Ver loop
         declare
            Name : constant String :=
              (if I = 1 then Soname else To_String (Versions (I - 1)));
            Off  : constant Natural :=
              (if I = 1 then Soname_Off else Ver_Names (I - 1));
         begin
            Put_N (1, 2);                            --  vd_version
            Put_N ((if I = 1 then 1 else 0), 2);     --  VER_FLG_BASE
            Put_N (LLI (I), 2);                      --  vd_ndx
            Put_N (1, 2);                            --  one name
            Put_N (LLI (Elf_Hash (Name)), 4);
            Put_N (20, 4);                           --  its name follows
            Put_N ((if I = N_Ver then 0 else 28), 4);
            Put_N (LLI (Off), 4);                    --  vda_name
            Put_N (0, 4);                            --  vda_next
         end;
      end loop;

      --  The dynamic section
      Pad_To (Dyn_At);
      Dyn (14, LLI (Soname_Off));                    --  DT_SONAME
      Dyn (4, Hash_At);                              --  DT_HASH
      Dyn (5, Str_At);                               --  DT_STRTAB
      Dyn (6, Sym_At);                               --  DT_SYMTAB
      Dyn (10, LLI (Dyn_Str.Length));                --  DT_STRSZ
      Dyn (11, 24);                                  --  DT_SYMENT
      Dyn (12, So_Headers + LLI (Init_Start));       --  DT_INIT
      if N_Ver > 0 then
         Dyn (16#6FFF_FFF0#, Ver_At);                --  DT_VERSYM
         Dyn (16#6FFF_FFFC#, Verdef_At);             --  DT_VERDEF
         Dyn (16#6FFF_FFFD#, LLI (N_Ver));           --  DT_VERDEFNUM
      end if;
      Dyn (0, 0);                                    --  DT_NULL
      pragma Assert (LLI (Bin.Length) = Load_End);

      --  Section headers (for readelf and the linker; the loader doesn't
      --  read them)
      declare
         Name_Text, Name_Hash, Name_Sym, Name_Str, Name_Ver, Name_Verdef,
         Name_Dyn, Name_Bss, Name_Shstr : LLI;
         Shstr_At : LLI;

         procedure Section (Name, Kind, Flags, Addr, Off, Size, Link, Info,
                            Align, Ent : LLI) is
         begin
            Put_N (Name, 4);
            Put_N (Kind, 4);
            Put_N (Flags, 8);
            Put_N (Addr, 8);
            Put_N (Off, 8);
            Put_N (Size, 8);
            Put_N (Link, 4);
            Put_N (Info, 4);
            Put_N (Align, 8);
            Put_N (Ent, 8);
         end Section;
      begin
         Sh_Names.Append (0);
         Name_Text := Sh_Name (".text");
         Name_Hash := Sh_Name (".hash");
         Name_Sym := Sh_Name (".dynsym");
         Name_Str := Sh_Name (".dynstr");
         Name_Ver := Sh_Name (".gnu.version");
         Name_Verdef := Sh_Name (".gnu.version_d");
         Name_Dyn := Sh_Name (".dynamic");
         Name_Bss := Sh_Name (".bss");
         Name_Shstr := Sh_Name (".shstrtab");
         Shstr_At := LLI (Bin.Length);
         Bin.Append_Vector (Sh_Names);
         Pad_To (Up (LLI (Bin.Length), 8));
         Sh_At := LLI (Bin.Length);
         Section (0, 0, 0, 0, 0, 0, 0, 0, 0, 0);
         Section (Name_Text, 1, 6, So_Headers, So_Headers,
                  LLI (Code.Length) + LLI (Data.Length), 0, 0, 16, 0);
         Section (Name_Hash, 5, 2, Hash_At, Hash_At, Sym_At - Hash_At, 3, 0, 8, 4);
         Section (Name_Sym, 11, 2, Sym_At, Sym_At, 24 * LLI (N_Sym), 4, 1, 8, 24);
         Section (Name_Str, 3, 2, Str_At, Str_At, LLI (Dyn_Str.Length), 0, 0, 1, 0);
         Section (Name_Ver, 16#6FFF_FFFF#, 2, Ver_At, Ver_At,
                  (if N_Ver = 0 then 0 else 2 * LLI (N_Sym)), 3, 0, 2, 2);
         Section (Name_Verdef, 16#6FFF_FFFD#, 2, Verdef_At, Verdef_At,
                  28 * LLI (N_Ver), 4, LLI (N_Ver), 4, 0);
         Section (Name_Dyn, 6, 2, Dyn_At, Dyn_At, 16 * LLI (N_Dyn), 4, 0, 8, 16);
         Section (Name_Bss, 8, 3, Globals_At, Load_End, Vars_Size, 0, 0, 4096, 0);
         Section (Name_Shstr, 3, 0, 0, Shstr_At, LLI (Sh_Names.Length), 0, 0, 1, 0);
      end;
      --  where the section headers are, in the ELF header
      declare
         U : constant Unsigned_64 := Unsigned_64 (Sh_At);
      begin
         for K in 0 .. 7 loop
            Bin (40 + K) := Byte (Shift_Right (U, 8 * K) and 16#FF#);
         end loop;
      end;

      declare
         Out_Bytes : Stream_Element_Array
           (1 .. Stream_Element_Offset (Bin.Length));
         I : Stream_Element_Offset := 1;
      begin
         for B of Bin loop
            Out_Bytes (I) := Stream_Element (B);
            I := I + 1;
         end loop;
         Create (F, Out_File, Path);
         Write (F, Out_Bytes);
         Close (F);
      end;
   end Write_So;

   procedure Generate (P : Program; Output : String; Uefi : Boolean := False;
                       Library : String := "") is
      Main_Index : Positive := 1;
   begin
      For_Uefi := Uefi;
      For_Library := Library /= "";
      Export_Places.Clear;
      Code.Clear;
      Data.Clear;
      Labels.Clear;
      Fixups.Clear;
      Stubs.Clear;
      Sub_Labels.Clear;
      Loop_Ends.Clear;
      Empty_Text := Add_Text ("");

      Needed.Clear;
      for I in 1 .. Natural (P.Subs.Length) loop
         Sub_Labels.Append (New_Label);
         Needed.Append (False);
         if To_String (P.Subs (I).Name) = "main" then
            Main_Index := I;
         end if;
      end loop;
      Print_Int := New_Label;

      if For_Uefi then
         --  The firmware calls the program like a function, the Microsoft
         --  way: the image handle in rcx, the system table in rdx, and
         --  rbx, rbp, rdi, rsi and r12 .. r15 must come back unchanged.
         Emit ([16#53#, 16#55#, 16#57#, 16#56#]);           --  push rbx, rbp, rdi, rsi
         Emit ([16#41#, 16#54#, 16#41#, 16#55#, 16#41#, 16#56#, 16#41#, 16#57#]);  --  push r12 .. r15
         Emit ([16#48#, 16#83#, 16#EC#, 16#08#]);           --  sub rsp, 8 (keep it even)
         Emit ([16#48#, 16#89#, 16#C8#]);                   --  mov rax, rcx
         Store_Global (Sym (Find ("aegis_firmware_image")).Offset);
         Emit ([16#48#, 16#89#, 16#D0#]);                   --  mov rax, rdx
         Store_Global (Sym (Find ("aegis_firmware_table")).Offset);
      elsif For_Library then
         --  A library starts with the code the loader runs when it loads
         --  it (DT_INIT): the global variables' starting values. It is
         --  called the C way, so it keeps what C expects kept.
         Init_Start := Natural (Code.Length);
         Push_Kept;
         --  The loader passes the program's argc, argv and environment
         --  (as to main): keep them, so Argument and Environment work.
         Emit ([16#48#, 16#89#, 16#F8#]);                   --  mov rax, rdi
         Store_Global (Sym (Find ("aegis_arg_count")).Offset);
         Emit ([16#48#, 16#89#, 16#F0#]);                   --  mov rax, rsi
         Store_Global (Sym (Find ("aegis_arg_vector")).Offset);
      else
         --  The program starts here. The kernel leaves the argument count
         --  at [rsp] and the argument addresses after it.
         Emit ([16#48#, 16#8B#, 16#04#, 16#24#]);  --  mov rax, [rsp]
         Store_Global (Sym (Find ("aegis_arg_count")).Offset);
         Emit ([16#48#, 16#8D#, 16#44#, 16#24#, 16#08#]);  --  lea rax, [rsp+8]
         Store_Global (Sym (Find ("aegis_arg_vector")).Offset);
      end if;
      --  Global variables start at zero (the kernel sees to that), so
      --  only those with a starting value, or holding text, need setting.
      for D of P.Globals loop
         if D.Init /= null then
            Gen_Init (D);
         end if;
      end loop;
      if For_Library then
         Pop_Kept;
         Emit ([16#C3#]);                       --  ret
         for E of P.Exports loop
            Gen_Export (E);
         end loop;
      else
         Call_Sub (Main_Index);
         Call_Runtime ("aegis_flush", 0);
         Load_Global (Sym (Find ("aegis_exit_code")).Offset);
      end if;
      if For_Library then
         null;
      elsif For_Uefi then
         --  Back to the firmware, the exit code as the status.
         Emit ([16#48#, 16#83#, 16#C4#, 16#08#]);           --  add rsp, 8
         Emit ([16#41#, 16#5F#, 16#41#, 16#5E#, 16#41#, 16#5D#, 16#41#, 16#5C#]);  --  pop r15 .. r12
         Emit ([16#5E#, 16#5F#, 16#5D#, 16#5B#]);           --  pop rsi, rdi, rbp, rbx
         Emit ([16#C3#]);                                   --  ret
      else
         Emit ([16#48#, 16#89#, 16#C7#]);       --  mov rdi, rax
         Emit ([16#B8#, 60, 0, 0, 0]);          --  mov eax, 60 (exit)
         Emit ([16#0F#, 16#05#]);               --  syscall
      end if;

      --  The error stubs flush output through the runtime.
      Needed (Sym (Find ("aegis_flush")).Sub) := True;
      declare
         Done : Flag_Vectors.Vector;
         More : Boolean := True;
      begin
         Done.Append (False, P.Subs.Length);
         while More loop
            More := False;
            for I in 1 .. Natural (P.Subs.Length) loop
               if Needed (I) and then not Done (I) then
                  Done (I) := True;
                  Gen_Sub (P.Subs (I), I);
                  More := True;
               end if;
            end loop;
         end loop;
      end;
      Gen_Print_Int;
      Gen_Stubs;
      if For_Library then
         --  (the code ends on an 8-byte boundary, so exported numbers,
         --  which follow it, are aligned)
         while Natural (Code.Length) mod 8 /= 0 loop
            Emit ([16#CC#]);                    --  int3
         end loop;
         Plan_Library (P, Library);
      end if;
      Resolve;
      if For_Library then
         Write_So (P, Output, Library);
      elsif For_Uefi then
         Write_Pe (Output);
      else
         Write_Elf (Output);
      end if;
   end Generate;

end Aegis.Gen;
