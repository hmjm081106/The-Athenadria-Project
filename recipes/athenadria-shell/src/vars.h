/*
 * vars.h -- shell variables and parameters (roadmap stage 2).
 *
 * Two layers, so exporting stays simple:
 *   - exported variables live in the process environment (getenv/setenv),
 *     which is exactly what execvp hands to every program ash starts;
 *   - the shell's own unexported variables (`x=1`) live in a private table
 *     and never reach a child.
 * Assigning to a name that is already in the environment updates the
 * environment, as in bash: `PATH=/x` changes what children see. The
 * `export` built-in (stage 6) moves a name from the table to the
 * environment.
 *
 * Also here: the positional parameters ($0, $1 ... $#) and the shell
 * state the expander reads ($?, $$, $!).
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). All Rights Reserved.
 * No licence is granted; see LICENSE at the repository root.
 */
#ifndef ASH_VARS_H
#define ASH_VARS_H

#include <stddef.h>
#include <sys/types.h>

/* Shell state, defined in ash.c. */
extern int last_status;         /* $? */
extern pid_t shell_pid;         /* $$: the shell's own pid, even in a background child */
extern pid_t last_bg_pid;       /* $!: 0 until the first background command */

/* Length of the variable name at the start of s, or 0 if s does not start
 * with one. A name is [A-Za-z_][A-Za-z0-9_]*. */
size_t name_len(const char *s, size_t max);
int is_name_start(char c);

/* Value of a variable, or NULL if it is unset. */
const char *var_get(const char *name);
void var_set(const char *name, const char *value);

/* Positional parameters. $0 is `zero`; $1..$n are params[0..n-1]. Both are
 * copied. */
void pos_set(const char *zero, size_t n, char *const *params);
size_t pos_count(void);
/* $i, or NULL if i > pos_count(). pos_get(0) is $0. */
const char *pos_get(size_t i);

#endif
