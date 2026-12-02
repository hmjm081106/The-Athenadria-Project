/*
 * lineedit.h -- Athenadria's own line editor, replacing GNU readline in ash.
 *
 * What it does at the prompt: insert and delete anywhere in the line, cursor
 * and word movement, history (Up/Down, PageUp/PageDown, Ctrl-R search),
 * kill and yank (Ctrl-K/U/W/Y), filename completion on Tab, and long lines
 * that wrap onto the next row rather than scrolling sideways. UTF-8 text is
 * edited a whole character at a time.
 *
 * Key map, matching what readline + /etc/inputrc gave ash before:
 *
 *   Left/Right, Ctrl-B/F        one character
 *   Ctrl-Left/Right, Alt-B/F    one word
 *   Home/End, Ctrl-A/E          start / end of line
 *   Up/Down, Ctrl-P/N           previous / next history entry
 *   PageUp/PageDown             oldest / newest history entry
 *   Backspace, Delete, Ctrl-D   delete (Ctrl-D on an empty line = end of input)
 *   Ctrl-K / Ctrl-U / Ctrl-W    cut to end / to start / previous word
 *   Ctrl-Y                      paste what was cut
 *   Ctrl-R                      search history backwards as you type
 *   Ctrl-L                      clear the screen
 *   Ctrl-C                      abandon the line, fresh prompt
 *   Tab                         complete a file name (twice: list choices)
 *
 * While a line is being edited the terminal is in raw mode with signals off,
 * so Ctrl-C, Ctrl-\, Ctrl-Z and Ctrl-S arrive as keys and cannot kill,
 * suspend or freeze the shell. The terminal is put back exactly as it was
 * before the line is returned, so the command that runs sees a normal
 * terminal.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_LINEEDIT_H
#define ASH_LINEEDIT_H

#include <stddef.h>

/* Show prompt and edit one line. Returns the line (no trailing newline) in
 * memory the caller frees, "" if Ctrl-C abandoned it, or NULL at end of
 * input (Ctrl-D on an empty line, or the terminal went away). */
char *le_readline(const char *prompt);

/* The in-memory history, oldest first. le_history_add skips empty lines and
 * a line identical to the one before it; it returns 1 if it added the line.
 * Beyond the maximum, the oldest entries are dropped. */
void le_history_set_max(size_t max);
int le_history_add(const char *line);

/* The history file: plain text, one command per line (the same format the
 * readline-based ash wrote, so existing history carries over).
 *   le_history_load    read it into memory; if it holds more than the
 *                      maximum, rewrite it with just the newest entries.
 *   le_history_append  add one line at the end, creating the file 0600.
 * Both return 0 on success, -1 on error (errno set). */
int le_history_load(const char *path);
int le_history_append(const char *path, const char *line);

#endif
