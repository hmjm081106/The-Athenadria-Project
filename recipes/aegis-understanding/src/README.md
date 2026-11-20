# Aegis Understanding

The IDE for Aegis, Athenadria's programming language. GTK 4, with
GtkSourceView for the editor and VTE for the terminal.

```
aegis-understand                 a new, empty program
aegis-understand hello.aeg       open (or start) hello.aeg
aegis-understand --run hello.aeg open it, build it and run it
```

- **Aegis colours** (`data/aegis.lang`): reserved words, types, the
  runtime's names, text, characters, numbers (`16#FF#` too), comments, and
  every `Unchecked_` operation in red so it stands out. Lapis on parchment
  by day, gold on lapis by night (the moon button).
- **Checked as you type**: half a second after typing stops, the text goes
  to the compiler - `aegis check --brief --stdin FILE.aeg` - saved or not.
  The problem is underlined, and the compiler's message, explanation and
  hint show under the editor; click them (or Ctrl+E) to go there.
- **Build (F7) and Run (F5)** in the terminal under the editor, through
  `aegis build`; a program that asks for input is answered there. A file
  with `export` lines is built as a library, `libNAME.so.1`.
- Aegis's three-space indentation, line numbers, the current line marked,
  matching brackets.

Keys: Ctrl+N new, Ctrl+O open, Ctrl+S save, Ctrl+Shift+S save as, F8 check
now, Ctrl+E go to the problem, F7 / Ctrl+B build, F5 / Ctrl+R run,
Ctrl+W close.

It needs the `aegis` compiler (0.6-3 or later: `aegis check`), found on
PATH or in /usr/local/bin; `AEGIS=/path/to/aegis` chooses another.

Build: `make`; install: `make install PREFIX=/usr/local`.
