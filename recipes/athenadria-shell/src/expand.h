/*
 * expand.h -- word expansion (roadmap stages 2, 4 and 7).
 *
 * Takes a word exactly as the lexer kept it (quotes and all) and produces
 * what the command actually receives:
 *
 *   tilde expansion        ~  ~/x  ~user
 *   parameter expansion    $x ${x} $? $# $@ $* $$ $! $0-$9 ${10}
 *                          ${#x} ${x-w} ${x:-w} ${x=w} ${x:=w} ${x+w}
 *                          ${x:+w} ${x?w} ${x:?w} ${x#p} ${x##p} ${x%p}
 *                          ${x%%p}, and bash's ${x/p/r} ${x//p/r}
 *                          ${x/#p/r} ${x/%p/r} (recipes use ${version//./_})
 *   command substitution   $(cmd) `cmd`  (trailing newlines removed)
 *   arithmetic expansion   $((expr))     (arith.c)
 *   field splitting        of unquoted expansion results only
 *   pathname expansion     * ? [ ] in unquoted text (stage 7)
 *   quote removal
 *
 * Field splitting follows POSIX for all of $IFS (space, tab, newline by
 * default; IFS= turns splitting off).
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_EXPAND_H
#define ASH_EXPAND_H

#include <stddef.h>

/* Expand one raw word into zero or more fields (NULL-terminated, count in
 * *n). `$empty` gives zero fields, `""` gives one empty field, `"$@"` gives
 * one per positional parameter. On an expansion error (`${x:?}`, a bad
 * substitution) the message has been printed, *status is set to the exit
 * status and NULL is returned. Free the result with fields_free. */
char **expand_word(const char *raw, size_t *n, int *status);

/* Expand the value of an assignment (the text after `NAME=`) into a single
 * string: no field splitting, and a tilde is expanded after the = and after
 * each ':' (PATH=~/bin:~/.local/bin). NULL on error, as above. */
char *expand_assign_value(const char *raw, int *status);

/* The word after `case` (one string, no splitting), and a case pattern
 * (one string for fnmatch(3), with quoted characters escaped so they match
 * literally: "*" matches only a star). NULL on error, as above. */
char *expand_case_word(const char *raw, int *status);
char *expand_pattern(const char *raw, int *status);

/* The body of an unquoted here-document: $x ${x} $( ) ` ` $(( )) expand,
 * backslash quotes only $ ` \ and newline, and quotes are ordinary
 * characters. One string, never split or globbed. NULL on error. */
char *expand_heredoc(const char *body, int *status);

void fields_free(char **fields);

/* Provided by the shell (ash.c): run src as a command list in a forked
 * subshell and return everything it wrote to standard output (malloc'd).
 * Records its exit status as the status of the latest command
 * substitution. NULL if the subshell could not be started. */
char *shell_capture(const char *src);

#endif
