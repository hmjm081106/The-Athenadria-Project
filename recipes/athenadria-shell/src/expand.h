/*
 * expand.h -- word expansion (roadmap stage 2).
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
 *   field splitting        of unquoted expansion results only
 *   quote removal
 *
 * Field splitting here honours only the whitespace characters of $IFS
 * (space, tab, newline by default; IFS= turns splitting off). Non-blank IFS
 * characters and globbing are stage 7. $( ), $(( )) and ` ` are stage 4 and
 * pass through literally, as they did before.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). All Rights Reserved.
 * No licence is granted; see LICENSE at the repository root.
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

void fields_free(char **fields);

#endif
