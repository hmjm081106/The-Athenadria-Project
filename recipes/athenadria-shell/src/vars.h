/*
 * vars.h -- shell variables and parameters (roadmap stages 2 and 6).
 *
 * Two layers, so exporting stays simple:
 *   - exported variables live in the process environment (getenv/setenv),
 *     which is exactly what execvp hands to every program ash starts;
 *   - the shell's own unexported variables (`x=1`) live in a private table
 *     and never reach a child.
 * Assigning to a name that is already in the environment updates the
 * environment, as in bash: `PATH=/x` changes what children see. `export`
 * moves a name from the table to the environment, `export -n` back.
 *
 * Functions get dynamically scoped `local` variables, as in bash: a
 * function called from f sees f's locals, and every local is put back the
 * way it was (value, exported or not, set or not) when f returns.
 *
 * Also here: the positional parameters ($0, $1 ... $#) and the shell
 * state the expander reads ($?, $$, $!).
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_VARS_H
#define ASH_VARS_H

#include <stddef.h>
#include <sys/types.h>

/* Shell state, defined in ash.c. */
extern int last_status;         /* $? */
extern pid_t shell_pid;         /* $$: the shell's own pid, even in a background child */
extern pid_t last_bg_pid;       /* $!: 0 until the first background command */

/* Shell options (stage 9), set with `set -e` / `set -o pipefail` or on the
 * command line. Defined in ash.c. */
extern int opt_errexit;         /* -e: stop at the first failing command */
extern int opt_nounset;         /* -u: expanding an unset variable is an error */
extern int opt_xtrace;          /* -x: print each command before running it */
extern int opt_noglob;          /* -f: no pathname expansion */
extern int opt_noexec;          /* -n: read commands, run nothing */
extern int opt_pipefail;        /* -o pipefail: a pipeline fails if any member does */
int shell_interactive(void);    /* for $-: an `i` when at a prompt */

/* Length of the variable name at the start of s, or 0 if s does not start
 * with one. A name is [A-Za-z_][A-Za-z0-9_]*. */
size_t name_len(const char *s, size_t max);
int is_name_start(char c);
int is_valid_name(const char *s);

/* Value of a variable, or NULL if it is unset. */
const char *var_get(const char *name);

/* Set a variable. Returns 0, or -1 (after printing why) if it is
 * readonly. */
int var_set(const char *name, const char *value);

/* Unset a variable. -1 (after printing why) if it is readonly. */
int var_unset(const char *name);

/* export NAME: from now on NAME is in the environment of every command,
 * including a value it is given later. export -n NAME: no longer. */
void var_export(const char *name);
void var_unexport(const char *name);

void var_set_readonly(const char *name);
int var_is_readonly(const char *name);

/* Print every variable as NAME='value' lines (`set` with no arguments),
 * or only the exported ones as `export NAME='value'` (`export -p`). */
void var_print_all(void);
void var_print_exported(void);

/* Function scopes. local NAME saves NAME's current state in the innermost
 * frame (once per frame) and leaves NAME unset; popping the frame puts
 * every saved variable back. var_make_local returns -1 outside a
 * function. */
void var_push_frame(void);
void var_pop_frame(void);
int var_make_local(const char *name);

/* Positional parameters. $0 is `zero`; $1..$n are params[0..n-1]. Both are
 * copied. */
void pos_set(const char *zero, size_t n, char *const *params);
/* Replace $1..$n only, keeping $0 (`set -- a b`, a function call). */
void pos_set_params(size_t n, char *const *params);
size_t pos_count(void);
/* $i, or NULL if i > pos_count(). pos_get(0) is $0. */
const char *pos_get(size_t i);
/* Drop $1..$n (shift n). -1 if there are fewer than n. */
int pos_shift(size_t n);

/* Save the parameters around a function call or `. file args`, and put them
 * back afterwards. */
struct pos_saved;
struct pos_saved *pos_save(void);
void pos_restore(struct pos_saved *saved);

#endif
