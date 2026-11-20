# Aegis

The programming language of Athenadria, named after Athena's shield.

It reads like Ada, reaches as low as C, stays as plain as Python, and
explains every problem in ordinary words. `aegis` turns a `.aeg` file
straight into a static x86-64 program: no C library, no assembler, no
linker.

```
aegis build hello.aeg     makes the program ./hello
aegis run hello.aeg       makes it and runs it
aegis build --uefi boot.aeg   makes boot.efi, a UEFI application
```

## A program

```
-- Add up the squares of 1 to 10.
procedure Main is
   Total : Integer := 0;
begin
   for I in 1 .. 10 loop
      Total := Total + I * I;
   end loop;
   Print ("Sum of squares: ", Total);
end Main;
```

Every program starts at `procedure Main`. Comments start with `--`.
Upper and lower case don't matter in names: `total` and `Total` are the
same.

## The language (version 0.6)

**Types**

| Type | Holds |
|---|---|
| `Integer`, `I64` | any 64-bit whole number |
| `Natural` | 0 and up (an Integer that can't go below 0) |
| `Positive` | 1 and up |
| `I8`, `I16`, `I32` | signed numbers of that many bits |
| `U8`, `U16`, `U32` | unsigned numbers of that many bits |
| `Boolean` | `True` or `False` |
| `Character` | one character, written `'A'` (a byte, 0 to 255) |
| `Text` | any amount of text, written `"Athena"` |
| `Address` | a place in memory, for the `Unchecked_` operations |

Your own number types:

```
type Percent is range 0 .. 100;
```

Number types never mix on their own: an `Integer` plus a `U8` is an
error until you convert one on purpose, `Integer (Small)`. `Natural` and
`Positive` mix freely with `Integer`, because they are Integers with a
smaller range. Plain numbers like `5` fit any number type.

Numbers can be written `1_000_000`, `16#FF#`, `8#755#` or `2#1010#`.

**Enumerations**: a type with named values.

```
type Light is (Red, Amber, Green);

L : Light := Amber;              -- starts at the first value if not given
if L = Green then ...
Print (L);                       -- prints Amber;  Image (L) is "Amber"
Integer (L)                      -- 1: its position, from 0
Light (2)                        -- Green
```

A `case` on an enumeration must handle every value. Enumerations never
mix with numbers, or with each other.

**Modular types** wrap around instead of overflowing (for hashes and
checksums):

```
type Word is mod 2**32;
H := (H xor Word (C)) * 16_777_619;     -- never stops the program
```

**Records**: several values kept together.

```
type Entry is record
   Name : Text;                  -- text in a record starts as ""
   Size : Natural;
   Sort : Light;
end record;

E : Entry;
E.Name := "notes.txt";
Copy := E;                       -- copies every field
```

**Arrays**: a fixed number of elements of any type: numbers, characters,
True/False, text, records, or other arrays.

```
type Buffer is array (1 .. 4096) of U8;
type Counts is array (0 .. 9) of Natural;

Data : Buffer;           -- every element starts at 0
Data (1) := 65;
Total := C (3) + C (4);
Length (Data)            -- 4096
Copy := Data;            -- copies every element (same type only)
```

Paths reach as deep as needed: `Listing (3).Name`, `Info.Parts (2)`,
`Listing (1).Name (1 .. 3)`. Asking for an element that isn't there
stops the program with a message naming the line. Two array types never mix, even with the same shape.
An array inside a procedure can be up to a megabyte; bigger ones go
outside every procedure.

**Declarations** go between `is` and `begin`, or outside every
procedure for a global variable:

```
Total : Integer := 0;
Limit : constant Integer := 100;
A, B  : U8;                      -- start at 0
```

**Statements**

```
X := X + 1;
if X > 10 then ... elsif X > 5 then ... else ... end if;
while X < 10 loop ... end loop;
loop ... exit when X = 0; ... end loop;
for I in 1 .. 10 loop ... end loop;     -- I can't be changed inside
case C is
   when 'a' | 'e' | 'i' => ...
   when '0' .. '9'      => ...
   when others          => null;
end case;
Print ("X is ", X, " and big is ", X > 100);  -- then a new line
Put ("no new line");                          -- Put_Error, Print_Error:
null;                                         -- the same, to errors
```

**Text**

```
Name : Text := "Athena";
Full : Text := "Hello, " & Name & '!';   -- & joins text and characters
Length (Full)          -- 14
Full (1)               -- 'H', a Character
Full (8 .. 13)         -- "Athena", a part
Image (42)             -- "42": a number as text
Integer ('A')          -- 65;  Character (97) is 'a'
"abc" < "abd"          -- text compares in alphabetical (byte) order
```

Positions start at 1. Asking for a character or a part outside the text
stops the program with a message naming the line.

A `case` must handle every value its subject can have, each exactly
once: Aegis checks that when the program is built, and says which
values are missing. Its choices are written out (`5`, `'a'`,
`1 .. 9`); `when others` catches the rest.

**in** checks a value against choices, the same way:

```
if C in 'a' .. 'z' | '_' then ...
if Option in "-n" | "-e" then ...
if N not in 1 .. 10 then ...
```

**The program itself**

```
Argument_Count         -- how many arguments it was given
Argument (1)           -- the first, as Text; Argument (0) is its name
Command_Name           -- the same as Argument (0)
Set_Exit_Code (1);     -- what it ends with when Main finishes
Stop (2);              -- end straight away
```

**Unchecked operations**: the escape hatches, for work right down at
the level of memory and the kernel. Nothing checks them, so they always
say so in their names.

```
Unchecked_Peek_8 (A)  Unchecked_Peek_64 (A)    -- read memory
Unchecked_Poke_8 (A, V);  Unchecked_Poke_64 (A, V);
Unchecked_Copy (From, To, Count);
Unchecked_Syscall (N, ...)     -- Linux system call N, up to 6 values
Unchecked_Firmware_Call (F, ...)  -- call firmware function F (UEFI's
                               --   calling convention), up to 6 values
Unchecked_Jump (To, Rdi, Rsi); -- interrupts off, set rdi and rsi, jump
                               --   to To: never comes back
Unchecked_Address (T)          -- where a Text's block, or an array, is
Unchecked_Text (A)             -- the Text whose block is at A
```

An `Address` plus or minus a whole number is an `Address`; two
`Address`es subtracted are an `Integer`.

**Operators**: `+ - * /`, `mod` and `rem` (as in Ada: `mod` takes the
sign of the right side, `rem` of the left), `= /= < <= > >=`, and
`and`, `or`, `xor`, `not`. On True/False, `and` and `or` stop as soon as
the answer is known. On numbers they work bit by bit:
`Mode and not 8#022#`; `not` on a `U8`, `U16` or `U32` flips only its
own bits. `Shift_Left (X, N)` and `Shift_Right (X, N)` move bits.
Mixing `and` with `or` needs brackets. A negative number straight after
an operator needs brackets: `X * (-1)`.

**Procedures and functions**

```
function Square (N : Integer) return Integer is
begin
   return N * N;
end Square;

procedure Greet (Times : Positive) is
begin
   for I in 1 .. Times loop
      Print ("Hello");
   end loop;
end Greet;
```

Values passed in can't be changed inside, unless they are `in out`:
then the procedure works on the caller's own variable.

```
procedure Swap (A, B : in out Integer) is
   T : constant Integer := A;
begin
   A := B;
   B := T;
end Swap;
```

An `in out` value must be a variable of exactly the same type. Arrays
are always passed without being copied; they can only be changed
inside when they are `in out`. Procedures and functions can call each
other (and themselves) in any order.

## Safety

Checked when the program is built: every name exists, every value has
the right type, plain numbers fit where they are put.

Checked while it runs, stopping with a message naming the line:

* a calculation too big for 64 bits
* dividing by zero
* a value outside its type (`Percent`, `U8`, `Positive`, ...), including
  values passed in, results given back and conversions
* a function reaching its end without giving back a value

```
range.aeg stopped at line 7:
   P is a Percent, which holds 0 to 100,
   but the value was 110.
```

**Arrays of any size**: the positions are set when one is made, and
travel with it.

```
type Bytes is array (Natural range <>) of U8;
subtype Block is Bytes (0 .. 4095);      -- a sized one, for variables

function Sum (B : Bytes) return Natural  -- takes any Bytes, of any size
...
   for I in First (B) .. Last (B) loop
Sum (Buf (12 .. 14))                     -- a part of an array
Buf (10 .. 13) := D;                     -- copy into a part (same length)
A = B                                    -- same elements?
```

**Access types**: values made while the program runs, and given back.

```
type Bytes_Ptr is access Bytes;
type Point_Ptr is access Point;

Buf : Bytes_Ptr := new Bytes (0 .. N - 1);   -- every element 0
P   : Point_Ptr := new Point;
P.X := 5;               -- reaches through P (so does Buf (3))
Q := P.all;             -- the whole record P points at
if P = null then ...
Free (P);               -- memory given back; P becomes null
```

Using a null access value stops the program with a message naming the
line. Freeing the same memory twice is caught too.

**Functions can give back records and sized arrays**, and loops can count
down: `for I in reverse 1 .. 10 loop`.

## Programs in several files

```
with Athena;          -- at the top: brings in athena.aeg
```

Aegis looks for `athena.aeg` next to the file that names it, then in each
directory of `AEGIS_PATH` (separated by `:`). Everything in it can be
used straight away; each file is brought in once, however many files
name it. Messages always name the file a problem is in.

## Files, the environment and errors

From the runtime, for every program. Operations that can fail give back
a negative error number; `Error_Message` turns it into words.

```
Open_File (Path)              -- a file number, or an error
Create_File (Path, 8#644#)    -- make it (or empty it) to write
Read_Bytes (Fd, Buffer)       -- bytes read into an array of U8:
                              -- how many, 0 at the end, or an error
Write_Bytes (Fd, Buffer, N);  -- the first N bytes of an array
Write_All (Fd, Buffer, N)     -- the same straight away: 0, or an error
Close_File (Fd);
Make_Directory (Path, 8#755#)    Remove_File (Path)
Remove_Directory (Path)          Change_Mode (Path, 8#644#)
Exists (Path)   Is_Directory (Path)   Is_Regular_File (Path)
Is_Link (Path)  Same_File (A, B)      File_Size (Path)
Open_File_Is_Regular (Fd)            Open_File_Size (Fd)
Current_Directory             -- "" if it can't be found
Directory_Names (Path)        -- each name followed by Character (0)
Last_Error                    -- why the last of those two gave ""
Umask                         -- like 8#022#
Get_File_Info (Path, Follow, Info)  -- fill a File_Info: 0, or an error
Get_Open_File_Info (Fd, Info)
Read_Link (Path)              -- where a link points; "" if it can't
Set_File_Times (Path, Accessed, Modified)
Can_Access (Path, 4)          -- read 4, write 2, run 1
Rename_File (From, To)        Make_Link (Target, Path)
Is_Terminal (Fd)              Terminal_Columns
Effective_User                Effective_Group
Current_Time                  -- seconds since 1970-01-01 00:00 UTC
Environment ("HOME")          -- "" if there's no such variable
Environment_Exists ("HOME")
Error_Message (-2)            -- "No such file or directory"
```

`File_Info` is a record: `Kind` (a `File_Kind`: `Regular_File`,
`Directory_File`, `Link_File`, `Pipe_File`, `Character_Device`,
`Block_Device`, `Socket_File`, `Other_File`), `Mode`, `Links`, `Owner`,
`Group`, `Size`, `Blocks`, `Device`, `Inode`, `Special`, and `Accessed`,
`Modified`, `Changed` (seconds) with their `_Nanos`.

Standard output is kept and written in large pieces: when it fills up,
before anything goes to another file, before reading standard input,
and when the program ends. `Flush;` writes it out straight away.

## The runtime

`lib/prelude.aeg` is Aegis's runtime, written in Aegis: memory, joining
and comparing text, `Image`, `Argument`, writing output. It is built
into the compiler and compiled into every program. Names starting with
`Aegis_` belong to it and can't be declared by programs.

Memory made with `new` is given back with `Free`; text is given back
when the program ends. Only the parts of the runtime a program uses are
built into it.

## UEFI applications

`aegis build --uefi boot.aeg` makes `boot.efi`, a program the computer's
firmware starts before any operating system (a bootloader, like
Victoria). There is no kernel then, so the runtime talks to the
firmware instead: `Print` and `Put` write on the firmware's console,
memory comes from the firmware, and `Stop` (or a failed check) waits
for ever, as there is nothing to go back to. `Firmware_Image` and
`Firmware_Table` are the image handle and system table the firmware
started the program with; `Main` returning gives the firmware the exit
code as its status. Reading files, arguments and the other Linux
operations don't work there.

## Shared libraries

`aegis build --library libcount.so.1 count.aeg` makes `libcount.so.1`, a
shared library: C programs (and anything else that loads libraries) can
call the procedures and functions it exports. There is no `Main`; the
global variables get their starting values when the library is loaded,
and `Argument` and `Environment` see the program that loaded it.

```
Count : Integer := 0;
type C_Int is range -2_147_483_648 .. 2_147_483_647;

function Bump (By : C_Int) return C_Int is
begin
   Count := Count + Integer (By);
   return C_Int (Count);
end Bump;

export Bump as "count_bump";                    -- C calls it count_bump
export Bump as "count_add" version "COUNT_2";   -- in symbol version COUNT_2
```

An exported subprogram takes at most six values, each a number, a
Boolean, a Character, an enumeration value or an `Address`, and gives
back one of those (or nothing). A value's type says how much of what C
passed counts: a type that fits in 32 bits takes a C `int` (or
`unsigned`), a Boolean takes any `int` (not 0 is True), anything else
takes all 64 bits (a `long`, a pointer).

C strings come in and go out as addresses:

```
From_C_String (A)      -- the bytes at A up to the 0, as Text ("" if A is null)
C_String (T)           -- T's bytes followed by a 0: its address for C
```

A library can call C functions it is given (a callback, a function
pointer) with `Unchecked_C_Call`: the function's address and up to eight
numbers or addresses, the C way. It gives back the 64 bits C left in
`rax`; for a C `int`, `From_C_Int (V)` takes the low 32 as signed.

```
function Each (Fn : Address; Data : Address) return Integer is
begin
   return From_C_Int (Unchecked_C_Call (Fn, Integer (Data), 7));
end Each;
```

An export marked `variadic` takes more values after its own, as `printf`
does. They are read in order, as many as the fixed values say:

```
C_Next_Argument        -- the next int, long or pointer (all 64 bits)
C_Next_Float           -- the next double, as its 64 bits
C_Va_List              -- the caller's va_list, for a C function taking one

export Sum as "count_sum" variadic;
```

A number can be exported too, for C programs that read a constant from
the library: `export 242 as "count_format";` (4 bytes if it fits a C
`int` or `unsigned`, else 8).

Only one thread is inside the library at a time: each exported
subprogram waits for any other thread's call to finish first. The same
thread may come in again (a C function the library called calls it).
An export marked `unlocked` doesn't wait, and doesn't keep others out:
it is for a function that only reads and then waits a long time (for a
socket, say), so other threads can use the library meanwhile. It must
not change anything or make text. A check that fails
inside the library ends the program using it, as it would end an Aegis
program. `tests/library/run.sh` builds a library and calls it from C.

## Editors

`aegis check FILE.aeg` looks for problems and builds nothing - for an
editor that checks as you type (Aegis Understanding does).

```
aegis check hello.aeg                     -- "hello.aeg: no problems found."
aegis check --brief hello.aeg             -- each problem as one line
editor-text | aegis check --stdin hello.aeg   -- check text not yet saved
```

With `--brief` a problem is one line, its parts separated by tabs:
`problem`, the file, the line, the column, how many characters, the
message, the explanation and the hint (any of the last two may be empty).
A good file prints nothing. With `--stdin` the text comes on standard
input; the file name still says where `with` files are found. A file with
`export` lines is checked as a library.

## Not yet

`U64`, types that point at each other (linked lists), functions giving
back arrays of any size, and exceptions.

## Building Aegis

```
make          builds ./aegis (needs GNAT: gcc-ada on Athenadria)
make test     runs every program in tests/ and checks what it prints
```

`tests/run.sh --record` rewrites the expected results; check them by
eye before keeping them.
