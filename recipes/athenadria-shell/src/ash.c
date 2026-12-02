/*
 * ash -- the Athenadria Shell.
 *
 * Version 0.12, grown from the original Project.c foundation (read -> tokenize
 * -> fork/exec). Highlights:
 *
 *   - 0.12, roadmap stage 9: shell options and traps. set -e (with bash's
 *     exemptions: conditions, all but the last of && ||, `!`, and what
 *     they call), -u, -x, -f, -n, -o pipefail, as `set` arguments or on
 *     the command line; trap for EXIT and signals, run at the next safe
 *     point with $? preserved, reset in subshells (ignored ones stay
 *     ignored). The roadmap's nine stages are all in.
 *   - 0.11, roadmap stage 8: here-documents. << and <<- (tabs stripped),
 *     quoted delimiters for a literal body, several per line, in loops,
 *     functions and $( ); the body is fed from an in-memory file, so any
 *     size works. Typing one at the prompt continues with "> " until the
 *     delimiter line.
 *   - 0.10, roadmap stage 7: globbing and full field splitting. Unquoted
 *     words with * ? [ ] expand to the sorted matching paths (none: left
 *     as written; never . or ..), and $IFS splitting follows POSIX for
 *     non-blank characters too (IFS=: turns "a::b" into a, "", b).
 *   - 0.9, roadmap stage 6: functions and the built-ins scripts lean on.
 *     f() { ...; } and bash's `function f`, with $1..., return and
 *     dynamically scoped `local`; export, unset, readonly; set -- and
 *     shift; . / source and eval; exec (a command, or redirections that
 *     stay); command, builtin; read; wait; echo, :, true, false. A
 *     function wins over a built-in of the same name, as in bash.
 *     `ash script.sh args` runs a script file.
 *   - 0.8, roadmap stage 5: control flow. if/elif/else, while, until, for,
 *     case, { groups } and ( subshells ), with redirections on any of them
 *     (`while ...; done < f`), plus break and continue. The parser
 *     (parse.c) builds a command tree that a tree walker runs. At the prompt
 *     an unfinished command (`if true` <Enter>) asks for more with "> ",
 *     and Ctrl-C now stops a loop even when the shell itself is busy.
 *   - 0.7, roadmap stage 4: command substitution and arithmetic.
 *         echo "built on $(uname -r)"; n=$((n + 1)); v=`cat VERSION`
 *     $( ) and ` ` run in a forked copy of the shell and their output,
 *     less trailing newlines, is the value; $? and the status of a
 *     command left with no words (x=$(false)) are its exit status.
 *     $(( )) is 64-bit C arithmetic with assignments (arith.c).
 *   - 0.6, roadmap stage 3: pipelines and redirections.
 *         ls /x 2>&1 | grep -c denied; ! true; sort < in > out; cmd >&2
 *     Every member of a pipeline is forked and the status is the last
 *     one's; `!` inverts it. Redirections (< > >> <> >| <& >& with fd
 *     numbers, and >&- to close) are applied to the shell's own fds around
 *     a command and undone afterwards, so built-ins redirect too.
 *   - 0.5, roadmap stage 2: variables and expansion (vars.c, expand.c).
 *     x=1, $x, ${x}, $? $# $@ $* $$ $! $0-$9, the whole ${x:-w} / ${x#p} /
 *     ${x%p} family plus bash's ${x//p/r}, ~ and ~user, prefix assignments
 *     (LANG=C sort), and `ash -c 'cmd' name arg...` setting $0 $1 ....
 *     Words are expanded when their command runs, not when it is parsed.
 *     Unquoted expansions split on the blanks of $IFS; the rest of IFS and
 *     globbing are stage 7.
 *   - 0.4, roadmap stage 1: a real lexer (lex.c). Quotes ('...', "...",
 *     backslash), comments, and command lists all work:
 *         echo 'a b' && ls -l; false || echo "it failed"; sleep 9 &
 *     ( ) and here-documents are recognised but refused with a clear
 *     "not supported yet" instead of being mangled.
 *   - Line editing + history through Athenadria's own line editor
 *     (lineedit.c, replacing GNU readline): arrow keys, Ctrl-R, Tab
 *     completion and a persistent ~/.ash_history. This is what lets ash be a
 *     real login shell.
 *   - A native command family that surfaces Minerva's own dependency
 *     intelligence -- why / deps / rdeps / owns / inspect -- so the shell can
 *     explain the system, not just run programs. These are thin fronts over
 *     the queries Minerva already measures from real ELF linkage; the shell
 *     does not reimplement any of that.
 *   - 0.3, so ash can be Athenadria's DEFAULT login shell:
 *       * `ash -c "command"` runs a command string and exits. A login shell is
 *         invoked this way by ssh, scp, rsync and some launchers; without it
 *         those break.
 *       * ~/.local/bin is put on PATH at startup, the job .bashrc used to do
 *         for bash. ash reads no rc file, so it does this itself; without it a
 *         login in ash would lose ~/.local/bin (where user tools live).
 *       * login/interactive flags (-l, --login, -i, a leading '-') are
 *         tolerated and ignored rather than mistaken for a command.
 *
 * Signal model: at the prompt the shell ignores SIGINT, SIGQUIT and SIGTERM
 * so no stray Ctrl-C or Ctrl-\ can drop your session; each command gets
 * them back before exec. Ctrl-C that kills a command abandons the rest of
 * the line, as in bash. Background (&) commands keep ignoring Ctrl-C and
 * read from /dev/null. While a line is being typed the line editor turns
 * the terminal's own signal keys off, so at the prompt Ctrl-C, Ctrl-\ and
 * Ctrl-Z are plain keys and cannot touch the shell at all.
 *
 * 0.4 audit fixes (2026-11-11): -lc/-ic and other combined flags; unknown
 * options and script files are refused instead of opening a prompt; piped
 * input runs without prompts; Ctrl-C abandons the line; Ctrl-\ no longer
 * kills the shell; cd keeps PWD/OLDPWD and supports `cd -`; exit codes
 * 126/127 as in bash; stdout is flushed before every fork; history is
 * saved line by line (survives a dropped ssh session); a long PATH is no
 * longer cut short; the prompt no longer reads an unset buffer when the
 * current directory has been deleted.
 *
 * The nine stages of the roadmap are done. bash remains /bin/sh and the
 * system's script engine until ash has proven itself on real scripts (a
 * corpus run under both shells, then a flip on a VM first). Not done:
 * job control (fg/bg/^Z), arrays (recipes use them), aliases, getopts,
 * printf and test as built-ins (the programs are used), and an rc file.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */

#define _GNU_SOURCE                     /* pipe2 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>
#include <limits.h>
#include <stdint.h>
#include <pwd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <fcntl.h>
#include <fnmatch.h>


#include "expand.h"
#include "lex.h"
#include "lineedit.h"
#include "parse.h"
#include "vars.h"

#define MAX_ARGS 64
#define HISTORY_MAX 2000
#define ASH_VERSION "0.12"

/* Set to 0 by the exit built-in to end the main loop cleanly. */
static int shell_running = 1;
/* Exit status of the last command: $?, and the return value of main(). */
int last_status = 0;
/* $$ and $! (see vars.h). */
pid_t shell_pid;
pid_t last_bg_pid;
/* 1 at the prompt, 0 under -c, on piped input, or in a background child. */
static int interactive = 0;
/* 1 inside a background (&) child: its commands keep ignoring SIGINT and
 * SIGQUIT, so Ctrl-C at the prompt does not kill background work. */
static int in_background = 0;

int shell_interactive(void) {
    return interactive;
}
/* Set when a foreground command was killed by Ctrl-C. At the prompt that
 * abandons the rest of the line, as bash does: Ctrl-C during
 * `sleep 100; rm x` must not go on to run the rm. An expansion error at
 * the prompt (`${x:?}`) abandons the line the same way. */
static int interrupted = 0;

/* 1 inside a forked pipeline member: there is no shell left to return to,
 * so an external command replaces the process instead of forking again. */
static int no_fork = 0;
/* Exit status of the latest $( ) in the command being expanded, or -1 if
 * it had none. A command with no words left (`x=$(false)`) takes it. */
static int subst_status = -1;

/* Loops being run, and how many of them a break / continue still has to
 * unwind (`break 2` leaves two). Set by the built-ins, consumed by the
 * loops in the tree walker. */
static int loop_depth = 0;
static int breaking = 0;
static int continuing = 0;

/* Functions being run and `.` files being read (where `return` is allowed),
 * and a `return` on its way out: like break, it stops every list and loop
 * until the function or file that it leaves. */
static int func_depth = 0;
static int source_depth = 0;
static int returning = 0;
static int return_status = 0;

/* Set by `exec` with only redirections (`exec 3>log`): they stay for the
 * rest of the shell instead of being undone after the command. */
static int keep_redirs = 0;

/* Shell options (see vars.h). */
int opt_errexit = 0;
int opt_nounset = 0;
int opt_xtrace = 0;
int opt_noglob = 0;
int opt_noexec = 0;
int opt_pipefail = 0;

/* set -e does not apply while this is above 0: in the condition of an
 * if / while / until, in any part of an && || list but the last, under a
 * `!`, and in everything those run -- functions included. */
static int errexit_ignored = 0;

/* Traps. trap_action[0] is EXIT; the others are signal numbers. NULL is the
 * default, "" ignores the signal. A trapped signal only raises a flag; the
 * action runs at the next safe point, after the current command (bash
 * waits for a foreground command to finish, too). */
#define NTRAP 65
static char *trap_action[NTRAP];
static volatile sig_atomic_t trap_pending[NTRAP];
static volatile sig_atomic_t any_trap_pending = 0;

static void on_trapped(int sig) {
    if (sig > 0 && sig < NTRAP) {
        trap_pending[sig] = 1;
        any_trap_pending = 1;
    }
}

/* Ctrl-C while the interactive shell was itself busy (`while true; do
 * true; done` between two commands): nothing dies of it, so this flag is
 * how the loop learns to stop. A Ctrl-C that arrives while the shell is
 * waiting for a command belongs to that command -- if it dies of it,
 * wait_for stops the line; if it handled it (an editor, a REPL), the shell
 * carries on, as bash does. */
static volatile sig_atomic_t pending_sigint = 0;
static volatile sig_atomic_t waiting_for_child = 0;

static void on_sigint(int sig) {
    if (trap_action[SIGINT] != NULL && trap_action[SIGINT][0] != '\0') {
        on_trapped(sig);                /* `trap ... INT` takes it over */
        return;
    }
    if (!waiting_for_child)
        pending_sigint = 1;
}

static char history_path[PATH_MAX];

/* ---- running external programs ------------------------------------------ */

/* Fork/exec argv and wait for it, returning its exit status. Shared by plain
 * external commands and by the Minerva-native built-ins (which are just
 * `minerva <sub> ...` under the hood). */
/* Before any fork: write out anything a built-in left in stdio's buffers.
 * Otherwise, when stdout is a pipe, `help; ls` prints ls first and help at
 * exit, and a forked child could print the buffered text a second time. */
static void flush_all(void) {
    fflush(stdout);
    fflush(stderr);
}

/* In a freshly forked child, put back the signals the interactive shell
 * ignores for itself, so the command behaves normally. Background commands
 * keep ignoring SIGINT/SIGQUIT (what POSIX asks of a shell without job
 * control) and read from /dev/null instead of fighting the prompt for the
 * keyboard. */
static void child_signals(void) {
    /* `trap '' SIG` is inherited: an ignored signal stays ignored. */
    if (trap_action[SIGTERM] == NULL || trap_action[SIGTERM][0] != '\0')
        signal(SIGTERM, SIG_DFL);
    if (in_background)
        return;
    if (trap_action[SIGINT] == NULL || trap_action[SIGINT][0] != '\0')
        signal(SIGINT, SIG_DFL);
    if (trap_action[SIGQUIT] == NULL || trap_action[SIGQUIT][0] != '\0')
        signal(SIGQUIT, SIG_DFL);
}

/* exec argv in this process; only returns by exiting. */
static void exec_command(char **argv) {
    execvp(argv[0], argv);
    /* Same exit codes as bash: 127 = not found, 126 = found but cannot be
     * run (a directory, no execute permission). */
    int code = errno == ENOENT ? 127 : 126;
    if (errno == ENOENT && strchr(argv[0], '/') == NULL)
        fprintf(stderr, "ash: %s: command not found\n", argv[0]);
    else
        fprintf(stderr, "ash: %s: %s\n", argv[0], strerror(errno));
    _exit(code);
}

/* Wait for one child and turn how it ended into a shell status. A child
 * killed by Ctrl-C at the prompt abandons the rest of the line. */
static int wait_for(pid_t pid) {
    int status;
    waiting_for_child = 1;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) {
            waiting_for_child = 0;
            perror("ash: waitpid");
            return 1;
        }
    }
    waiting_for_child = 0;
    if (WIFSIGNALED(status)) {
        /* With `trap ... INT` the trap runs and the line goes on. */
        int int_trapped = trap_action[SIGINT] != NULL && trap_action[SIGINT][0] != '\0';
        if (WTERMSIG(status) == SIGINT && interactive && !interrupted && !int_trapped) {
            interrupted = 1;
            putchar('\n');             /* the prompt starts on a fresh line */
        }
        return 128 + WTERMSIG(status);
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}

static int spawn(char **argv) {
    flush_all();
    if (no_fork)
        exec_command(argv);
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        return 1;
    }
    if (pid == 0) {
        child_signals();
        exec_command(argv);
    }
    return wait_for(pid);
}

/* ---- built-ins ---------------------------------------------------------- */

typedef int (*builtin_func)(char **args);

typedef struct {
    const char *name;
    builtin_func fn;
    const char *help;
} builtin;

/* cd [dir | -]. Keeps PWD and OLDPWD in the environment up to date, as
 * every POSIX shell does: programs started afterwards read $PWD to learn
 * where they are, and a stale one points them at the wrong directory. */
static int builtin_cd(char **args) {
    if (args[1] != NULL && args[2] != NULL) {
        fprintf(stderr, "ash: cd: too many arguments\n");
        return 2;                       /* bash's usage-error status */
    }
    const char *dir = args[1];
    int dash = 0;
    if (dir == NULL) {
        dir = getenv("HOME");
        if (dir == NULL) {
            fprintf(stderr, "ash: cd: HOME not set\n");
            return 1;
        }
    } else if (strcmp(dir, "-") == 0) {
        dir = getenv("OLDPWD");
        if (dir == NULL) {
            fprintf(stderr, "ash: cd: OLDPWD not set\n");
            return 1;
        }
        dash = 1;
    }

    char old[PATH_MAX];
    int have_old = getcwd(old, sizeof old) != NULL;
    if (chdir(dir) != 0) {
        fprintf(stderr, "ash: cd: %s: %s\n", dir, strerror(errno));
        return 1;
    }
    if (have_old)
        setenv("OLDPWD", old, 1);
    char now[PATH_MAX];
    if (getcwd(now, sizeof now) != NULL) {
        setenv("PWD", now, 1);
        if (dash)
            puts(now);                  /* `cd -` says where it went */
    }
    return 0;
}

static int builtin_clear(char **args) {
    (void)args;
    /* Same three sequences the real clear(1) sends: cursor home, erase the
     * screen, erase the scrollback. Without the last one the old output is
     * still there when you scroll up. */
    fputs("\033[H\033[2J\033[3J", stdout);
    fflush(stdout);
    return 0;
}

/* exit [n]: leave with status n, or with the last command's status. The
 * farewell is for people at the prompt only -- under -c it would land in
 * the caller's captured output. */
static int builtin_exit(char **args) {
    int status = last_status;
    if (args[1] != NULL) {
        char *end;
        long v = strtol(args[1], &end, 10);
        if (*args[1] == '\0' || *end != '\0') {
            fprintf(stderr, "ash: exit: %s: numeric argument required\n", args[1]);
            status = 2;
        } else {
            status = (int)(v & 0xff);
        }
    }
    if (interactive)
        printf("Leaving the Athenadria shell.\n");
    shell_running = 0;
    return status;
}

/* The native family: front Minerva's existing dependency intelligence.
 * `why libc.so.6` simply runs `minerva why libc.so.6` and shows its output,
 * so the shell gains the analysis without duplicating the ELF engine. */
static int minerva_front(const char *sub, char **args) {
    char *argv[MAX_ARGS + 2];
    int n = 0;
    argv[n++] = "minerva";
    argv[n++] = (char *)sub;
    for (int i = 1; args[i] != NULL && n < MAX_ARGS + 1; i++)
        argv[n++] = args[i];
    argv[n] = NULL;
    return spawn(argv);
}

static int builtin_why(char **a)     { return minerva_front("why",  a); }
static int builtin_deps(char **a)    { return minerva_front("deps", a); }
static int builtin_rdeps(char **a)   { return minerva_front("rdeps", a); }
static int builtin_owns(char **a)    { return minerva_front("owns", a); }
static int builtin_inspect(char **a) { return minerva_front("info", a); }

/* break [n] / continue [n]: hand the loops a count to unwind. As in bash,
 * outside a loop they complain and do nothing (status 0), and a count
 * below 1 is an error that still leaves one loop. */
static int loop_control(char **args, int *counter) {
    long n = 1;
    int status = 0;
    if (args[1] != NULL) {
        char *end;
        n = strtol(args[1], &end, 10);
        if (*args[1] == '\0' || *end != '\0') {
            fprintf(stderr, "ash: %s: %s: numeric argument required\n", args[0], args[1]);
            n = 1;
            status = 1;
        } else if (n < 1) {
            fprintf(stderr, "ash: %s: %s: loop count out of range\n", args[0], args[1]);
            n = 1;
            status = 1;
        }
    }
    if (loop_depth == 0) {
        fprintf(stderr, "ash: %s: only meaningful in a `for', `while', or `until' loop\n",
                args[0]);
        return 0;
    }
    *counter = n > loop_depth ? loop_depth : (int)n;
    return status;
}

static int builtin_break(char **a)    { return loop_control(a, &breaking); }
static int builtin_continue(char **a) { return loop_control(a, &continuing); }

/* The built-ins that need the tree walker are defined after it. */
static int builtin_colon(char **args);
static int builtin_false(char **args);
static int builtin_echo(char **args);
static int builtin_return(char **args);
static int builtin_local(char **args);
static int builtin_export(char **args);
static int builtin_readonly(char **args);
static int builtin_unset(char **args);
static int builtin_set(char **args);
static int builtin_shift(char **args);
static int builtin_dot(char **args);
static int builtin_eval(char **args);
static int builtin_exec(char **args);
static int builtin_command(char **args);
static int builtin_builtin(char **args);
static int builtin_read(char **args);
static int builtin_wait(char **args);
static int builtin_trap(char **args);

/* help lists the table, so forward-declare it. */
static const builtin builtins[];
static size_t builtins_count(void);

static int builtin_help(char **args) {
    (void)args;
    puts("");
    puts("  Athenadria Shell (ash) " ASH_VERSION);
    puts("  the native command environment of Athenadria");
    puts("");
    puts("  built-in commands:");
    for (size_t i = 0; i < builtins_count(); i++)
        printf("    %s\n", builtins[i].help);
    puts("");
    puts("  anything else is run as an external program.");
    puts("");
    return 0;
}

static const builtin builtins[] = {
    { "cd",      builtin_cd,      "cd [dir]        change directory (no argument -> $HOME)" },
    { "clear",   builtin_clear,   "clear           clear the screen" },
    { "help",    builtin_help,    "help            show this menu" },
    { "exit",    builtin_exit,    "exit            leave the shell" },
    { "break",   builtin_break,   "break [n]       leave the innermost n loops" },
    { "continue", builtin_continue, "continue [n]    next round of the nth enclosing loop" },
    { "return",  builtin_return,  "return [n]      leave a function or . file with status n" },
    { ":",       builtin_colon,   ":               do nothing, successfully" },
    { "true",    builtin_colon,   "true            do nothing, successfully" },
    { "false",   builtin_false,   "false           do nothing, unsuccessfully" },
    { "echo",    builtin_echo,    "echo [-neE] ... print the arguments" },
    { "local",   builtin_local,   "local x[=v]     a variable that lives until the function returns" },
    { "export",  builtin_export,  "export x[=v]    give a variable to every command run from here" },
    { "readonly", builtin_readonly, "readonly x[=v]  a variable that cannot change" },
    { "unset",   builtin_unset,   "unset [-fv] x   remove a variable or function" },
    { "set",     builtin_set,     "set [--] args   set $1 $2 ... (no args: list variables)" },
    { "shift",   builtin_shift,   "shift [n]       drop $1 .. $n" },
    { ".",       builtin_dot,     ". file [args]   run a file's commands in this shell" },
    { "source",  builtin_dot,     "source file     the same as ." },
    { "eval",    builtin_eval,    "eval args       run the arguments as a command" },
    { "exec",    builtin_exec,    "exec cmd        replace the shell (no cmd: keep redirections)" },
    { "command", builtin_command, "command [-v] c  run c skipping functions; -v: say what c is" },
    { "builtin", builtin_builtin, "builtin b ...   run the built-in b, even if a function hides it" },
    { "read",    builtin_read,    "read [-r] x ... read a line into variables" },
    { "wait",    builtin_wait,    "wait [pid]      wait for background commands" },
    { "trap",    builtin_trap,    "trap cmd SIG    run cmd on a signal, or on EXIT" },
    /* Athenadria-native: Minerva's dependency intelligence as shell verbs. */
    { "why",     builtin_why,     "why <soname>    what loads this library, and from where" },
    { "deps",    builtin_deps,    "deps <pkg>      packages this one links against" },
    { "rdeps",   builtin_rdeps,   "rdeps <pkg>     packages that link against this one" },
    { "owns",    builtin_owns,    "owns <path>     which package owns a file" },
    { "inspect", builtin_inspect, "inspect <pkg>   full package details" },
};

static size_t builtins_count(void) {
    return sizeof(builtins) / sizeof(builtins[0]);
}

/* ---- prompt ------------------------------------------------------------- */

/* Build the "user@host:cwd$ " prompt into buf. The line editor needs the
 * prompt as a string (it measures it to place the cursor), not printf'd
 * separately. */
static void build_prompt(char *buf, size_t n) {
    const char *user = getenv("USER");
    if (user == NULL) {
        struct passwd *pw = getpwuid(getuid());
        user = pw ? pw->pw_name : "user";
    }

    char host[256];
    if (gethostname(host, sizeof host) != 0)
        strcpy(host, "athenadria");

    char cwd[PATH_MAX];
    const char *shown = cwd;
    int have_cwd = getcwd(cwd, sizeof cwd) != NULL;
    if (!have_cwd)
        shown = "?";                    /* e.g. the directory was deleted */

    /* Collapse a leading $HOME to ~, the way an interactive shell does. */
    char tilde[PATH_MAX + 1];
    const char *home = getenv("HOME");
    if (have_cwd && home && *home && strncmp(cwd, home, strlen(home)) == 0 &&
        (cwd[strlen(home)] == '/' || cwd[strlen(home)] == '\0')) {
        snprintf(tilde, sizeof tilde, "~%s", cwd + strlen(home));
        shown = tilde;
    }

    snprintf(buf, n, "%s@%s:%s$ ", user, host, shown);
}

/* ---- history ------------------------------------------------------------ */

/* History is written one line at a time, as each line is entered, rather
 * than all at once on a clean exit. A closed terminal or a dropped ssh
 * connection (SIGHUP) never reaches a clean exit, and used to lose the
 * whole session's history. Appending also stops two open terminals from
 * overwriting each other's lines. The file is trimmed to HISTORY_MAX at
 * startup. Same plain one-line-per-command format as before, so history
 * from the readline-based ash carries over. */
static void history_init(void) {
    const char *home = getenv("HOME");
    if (home == NULL)
        return;
    snprintf(history_path, sizeof history_path, "%s/.ash_history", home);
    le_history_set_max(HISTORY_MAX);
    le_history_load(history_path);
}

static void history_record(const char *line) {
    if (le_history_add(line) && history_path[0] != '\0')
        le_history_append(history_path, line);
}

/* ---- environment -------------------------------------------------------- */

/* Put ~/.local/bin on PATH if the directory exists and is not already there.
 * bash does this from the user's .bashrc; ash reads no rc file, so it does the
 * one thing that line actually did -- otherwise a login in ash loses
 * ~/.local/bin, where the user's own tools live. */
static void ensure_local_bin_on_path(void) {
    const char *home = getenv("HOME");
    if (home == NULL || *home == '\0')
        return;

    char dir[PATH_MAX];
    snprintf(dir, sizeof dir, "%s/.local/bin", home);

    struct stat st;
    if (stat(dir, &st) != 0 || !S_ISDIR(st.st_mode))
        return;

    const char *path = getenv("PATH");
    if (path == NULL)
        path = "";

    /* Already present as a whole segment? Then leave PATH alone. */
    size_t dl = strlen(dir);
    for (const char *p = path; *p; ) {
        const char *colon = strchr(p, ':');
        size_t seg = colon ? (size_t)(colon - p) : strlen(p);
        if (seg == dl && strncmp(p, dir, dl) == 0)
            return;
        if (colon == NULL)
            break;
        p = colon + 1;
    }

    /* Sized to fit: a fixed buffer would cut a long PATH short and lose
     * whatever was at the end of it (often /usr/bin). */
    size_t len = strlen(dir) + 1 + strlen(path) + 1;
    char *newpath = malloc(len);
    if (newpath == NULL)
        return;
    snprintf(newpath, len, "%s:%s", dir, path);
    setenv("PATH", newpath, 1);
    free(newpath);
}

/* ---- running a command tree --------------------------------------------- */

static void *xrealloc(void *p, size_t n) {
    void *q = realloc(p, n);
    if (q == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    return q;
}

static char *xstrdup(const char *s) {
    char *d = strdup(s);
    if (d == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    return d;
}

static const builtin *find_builtin(const char *name) {
    for (size_t b = 0; b < builtins_count(); b++)
        if (strcmp(name, builtins[b].name) == 0)
            return &builtins[b];
    return NULL;
}

/* ---- functions ---------------------------------------------------------- */

/* A function's body is a copy of its definition, reference-counted: a
 * function that redefines itself while it runs must not free the tree it
 * is running. */
struct funcdef {
    char *name;
    struct node *body;
    int refs;
};

static struct funcdef **funcs;
static size_t nfuncs;

/* Recursion without end (f() { f; }) gets an error, not a stack overflow. */
#define MAX_FUNC_DEPTH 1000

static struct funcdef *find_func(const char *name) {
    for (size_t k = 0; k < nfuncs; k++)
        if (strcmp(funcs[k]->name, name) == 0)
            return funcs[k];
    return NULL;
}

static void func_release(struct funcdef *f) {
    if (--f->refs > 0)
        return;
    node_free(f->body);
    free(f->name);
    free(f);
}

static int unset_function(const char *name) {
    for (size_t k = 0; k < nfuncs; k++) {
        if (strcmp(funcs[k]->name, name) == 0) {
            func_release(funcs[k]);
            funcs[k] = funcs[--nfuncs];
            return 0;
        }
    }
    return -1;
}

static void define_function(const char *name, const struct node *body) {
    unset_function(name);
    struct funcdef *f = malloc(sizeof *f);
    if (f == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    f->name = strdup(name);
    f->body = node_copy(body);
    f->refs = 1;
    if (f->name == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    funcs = realloc(funcs, (nfuncs + 1) * sizeof *funcs);
    if (funcs == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    funcs[nfuncs++] = f;
}

static int exec_node(const struct node *n);
static void expansion_failed(void);

/* Run a function: its arguments become $1 $2 ... ($0 stays), it gets a
 * scope for `local`, and `return` ends it. */
static int call_function(struct funcdef *f, char **argv) {
    if (func_depth >= MAX_FUNC_DEPTH) {
        fprintf(stderr, "ash: %s: maximum function nesting level exceeded (%d)\n",
                argv[0], MAX_FUNC_DEPTH);
        expansion_failed();
        return 1;
    }
    size_t argc = 0;
    while (argv[argc] != NULL)
        argc++;
    f->refs++;
    struct pos_saved *saved = pos_save();
    pos_set_params(argc - 1, argv + 1);
    var_push_frame();
    func_depth++;
    int status = exec_node(f->body);
    if (returning) {
        status = return_status;
        returning = 0;
    }
    func_depth--;
    var_pop_frame();
    pos_restore(saved);
    func_release(f);
    return status;
}

/* Built-ins, then programs on PATH: what `command` runs. */
static int dispatch_no_functions(char **argv) {
    const builtin *b = find_builtin(argv[0]);
    if (b != NULL)
        return b->fn(argv);
    return spawn(argv);
}

/* Functions first, as in bash, so a function can wrap a command of the
 * same name (and reach the real one with `command`). */
static int dispatch(char **argv) {
    struct funcdef *f = find_func(argv[0]);
    if (f != NULL)
        return call_function(f, argv);
    return dispatch_no_functions(argv);
}

/* NAME=value, with NAME unquoted. `'x'=1` is a command, not an assignment. */
static int is_assignment(const char *word) {
    size_t k = name_len(word, strlen(word));
    return k > 0 && word[k] == '=';
}

/* An expansion error stops the shell from going on as if nothing happened:
 * at the prompt the rest of the line is abandoned, and a script or -c
 * string ends, as in bash. */
static void expansion_failed(void) {
    if (interactive)
        interrupted = 1;
    else
        shell_running = 0;
}

/* Should the command now running stop early? Set by exit, Ctrl-C, an
 * expansion error, and break/continue (which unwind to their loop). */
static int stopping(void) {
    if (pending_sigint && !interrupted) {
        /* Ctrl-C while the shell itself was busy (a loop of built-ins):
         * no child died of it, so nothing else would notice. */
        interrupted = 1;
        if (interactive)
            putchar('\n');
    }
    return !shell_running || interrupted || breaking || continuing || returning;
}

/* ---- redirections ------------------------------------------------------- */

/* Redirections are applied to the shell's own file descriptors around the
 * command and then undone, so one path serves built-ins (`help > f`, which
 * run inside the shell), compound commands (`while ...; done < f`) and
 * external commands (which inherit the fds when they are forked). The
 * original fds are parked above 10 with close-on-exec set, so no command
 * ever sees the parked copies. */
struct saved_fd {
    int fd;
    int copy;                           /* parked original, or -1 if fd was closed */
};

struct redir_undo {
    struct saved_fd *v;
    size_t n;
};

static void park(struct redir_undo *u, int fd) {
    for (size_t k = 0; k < u->n; k++)
        if (u->v[k].fd == fd)
            return;                     /* already saved: keep the first original */
    u->v = xrealloc(u->v, (u->n + 1) * sizeof *u->v);
    u->v[u->n].fd = fd;
    u->v[u->n].copy = fcntl(fd, F_DUPFD_CLOEXEC, 10);
    u->n++;
}

static void undo_redirs(struct redir_undo *u) {
    flush_all();                        /* a built-in's output goes where it was meant to */
    for (size_t k = u->n; k-- > 0; ) {
        if (u->v[k].copy >= 0) {
            dup2(u->v[k].copy, u->v[k].fd);
            close(u->v[k].copy);
        } else {
            close(u->v[k].fd);
        }
    }
    free(u->v);
    u->v = NULL;
    u->n = 0;
}

/* `exec 3>f`: keep the new fds, drop the parked originals. */
static void keep_redirs_now(struct redir_undo *u) {
    for (size_t k = 0; k < u->n; k++)
        if (u->v[k].copy >= 0)
            close(u->v[k].copy);
    free(u->v);
    u->v = NULL;
    u->n = 0;
}

/* Is the whole string a non-negative decimal fd number? */
static int parse_fd(const char *s, int *fd) {
    if (*s == '\0')
        return 0;
    long v = 0;
    for (const char *c = s; *c; c++) {
        if (*c < '0' || *c > '9' || v > INT_MAX / 10)
            return 0;
        v = v * 10 + (*c - '0');
    }
    if (v > INT_MAX)
        return 0;
    *fd = (int)v;
    return 1;
}

/* A here-document: the (expanded) body goes into an anonymous in-memory
 * file, rewound, and that becomes the fd. A file rather than a pipe, so a
 * body bigger than a pipe buffer cannot deadlock the shell writing it. */
static int apply_heredoc(const struct redir *r, struct redir_undo *u) {
    int status = 0;
    char *text = r->body_quoted ? strdup(r->body) : expand_heredoc(r->body, &status);
    if (text == NULL) {
        if (status == 0) {
            perror("ash: strdup");
            exit(2);
        }
        /* bash treats an error in a body (${x:?}, $((1/0))) like a failed
         * redirection: this command fails with 1, the script goes on. */
        return 1;
    }
    int fd = memfd_create("ash-heredoc", MFD_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "ash: here-document: %s\n", strerror(errno));
        free(text);
        return 1;
    }
    size_t len = strlen(text), off = 0;
    while (off < len) {
        ssize_t w = write(fd, text + off, len - off);
        if (w < 0 && errno == EINTR)
            continue;
        if (w < 0) {
            fprintf(stderr, "ash: here-document: %s\n", strerror(errno));
            close(fd);
            free(text);
            return 1;
        }
        off += (size_t)w;
    }
    free(text);
    lseek(fd, 0, SEEK_SET);
    park(u, r->fd);
    if (fd != r->fd) {
        dup2(fd, r->fd);
        close(fd);
    } else {
        fcntl(fd, F_SETFD, 0);
    }
    return 0;
}

/* Apply one redirection. Returns 0, or prints the error and returns the
 * status (1, as in bash). */
static int apply_redir(const struct redir *r, struct redir_undo *u) {
    if (r->op == T_DLESS || r->op == T_DLESSDASH)
        return apply_heredoc(r, u);
    int status = 0;
    size_t nf;
    char **f = expand_word(r->target, &nf, &status);
    if (f == NULL) {
        expansion_failed();
        return status;
    }
    if (nf != 1) {
        fprintf(stderr, "ash: %s: ambiguous redirect\n", r->target);
        fields_free(f);
        return 1;
    }
    const char *target = f[0];

    flush_all();
    if (r->op == T_LESSAND || r->op == T_GREATAND) {
        int from;
        if (strcmp(target, "-") == 0) {
            park(u, r->fd);
            close(r->fd);
        } else if (!parse_fd(target, &from)) {
            fprintf(stderr, "ash: %s: ambiguous redirect\n", target);
            status = 1;
        } else if (fcntl(from, F_GETFD) < 0) {
            fprintf(stderr, "ash: %s: Bad file descriptor\n", target);
            status = 1;
        } else if (from != r->fd) {
            park(u, r->fd);
            dup2(from, r->fd);
        }
        fields_free(f);
        return status;
    }

    int flags;
    switch (r->op) {
    case T_LESS:      flags = O_RDONLY; break;
    case T_DGREAT:    flags = O_WRONLY | O_CREAT | O_APPEND; break;
    case T_LESSGREAT: flags = O_RDWR | O_CREAT; break;
    default:          flags = O_WRONLY | O_CREAT | O_TRUNC; break;   /* > and >| */
    }
    int fd = open(target, flags | O_CLOEXEC, 0666);
    if (fd < 0) {
        fprintf(stderr, "ash: %s: %s\n", target, strerror(errno));
        fields_free(f);
        return 1;
    }
    if (fd != r->fd) {
        park(u, r->fd);
        dup2(fd, r->fd);                /* dup2 clears close-on-exec on the copy */
        close(fd);
    } else {
        /* open() landed exactly on the fd asked for (it was closed): keep it
         * open across exec, and close it again afterwards. */
        fcntl(fd, F_SETFD, 0);
        u->v = xrealloc(u->v, (u->n + 1) * sizeof *u->v);
        u->v[u->n++] = (struct saved_fd){ fd, -1 };
    }
    fields_free(f);
    return 0;
}

static int apply_redirs(const struct node *n, struct redir_undo *u) {
    for (size_t r = 0; r < n->nredir; r++) {
        int st = apply_redir(&n->redirs[r], u);
        if (st != 0)
            return st;
    }
    return 0;
}

/* ---- simple commands ---------------------------------------------------- */

/* set -x: print the command, after expansion, to stderr. PS4 ("+ ") first;
 * words that would not survive being typed back in are single-quoted. */
static void xtrace_word(FILE *f, const char *w) {
    int plain = *w != '\0';
    for (const char *c = w; *c; c++)
        if (strchr("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./=:@%+,-", *c) == NULL)
            plain = 0;
    if (plain) {
        fputs(w, f);
        return;
    }
    fputc('\'', f);
    for (const char *c = w; *c; c++) {
        if (*c == '\'')
            fputs("'\\''", f);
        else
            fputc(*c, f);
    }
    fputc('\'', f);
}

static void xtrace(const struct node *sc, size_t na, char **argv) {
    const char *ps4 = var_get("PS4");
    fputs(ps4 ? ps4 : "+ ", stderr);
    int first = 1;
    for (size_t a = 0; a < na; a++) {
        const char *eq = strchr(sc->words[a], '=');
        const char *v = NULL;
        char *name = strndup(sc->words[a], (size_t)(eq - sc->words[a]));
        if (name != NULL)
            v = var_get(name);
        fprintf(stderr, "%s%s=", first ? "" : " ", name ? name : "");
        xtrace_word(stderr, v ? v : "");
        free(name);
        first = 0;
    }
    for (char **w = argv; w != NULL && *w != NULL; w++) {
        if (!first)
            fputc(' ', stderr);
        xtrace_word(stderr, *w);
        first = 0;
    }
    fputc('\n', stderr);
}

/* Expand and run one simple command, in this order (POSIX 2.9.1): expand
 * the command words, perform the redirections, then the assignments.
 *
 * Leading NAME=value words are assignments. With no command left they set
 * shell variables; in front of a command (`LANG=C sort`) they are put in
 * the environment for that command alone and taken back afterwards. The
 * command words are expanded before any assignment takes effect, so
 * `x=1 echo $x` prints the old x. */
static int run_simple(const struct node *sc) {
    subst_status = -1;
    size_t na = 0;
    while (na < sc->nwords && is_assignment(sc->words[na]))
        na++;

    int status = 0;
    char **argv = NULL;
    size_t argc = 0;
    int failed = 0;
    /* export / local / readonly take NAME=value arguments the way an
     * assignment does -- no field splitting -- so `local d=$x` keeps a
     * value with spaces in one piece, as in bash. */
    int declaration = 0;
    for (size_t w = na; w < sc->nwords && !failed; w++) {
        size_t nf;
        char **f;
        if (declaration && is_assignment(sc->words[w])) {
            const char *raw = sc->words[w];
            const char *eq = strchr(raw, '=');
            char *val = expand_assign_value(eq + 1, &status);
            if (val == NULL) {
                failed = 1;
                break;
            }
            size_t nl = (size_t)(eq - raw) + 1;
            char *field = malloc(nl + strlen(val) + 1);
            if (field == NULL) {
                perror("ash: malloc");
                exit(2);
            }
            memcpy(field, raw, nl);
            strcpy(field + nl, val);
            free(val);
            f = malloc(2 * sizeof *f);
            if (f == NULL) {
                perror("ash: malloc");
                exit(2);
            }
            f[0] = field;
            f[1] = NULL;
            nf = 1;
        } else {
            f = expand_word(sc->words[w], &nf, &status);
        }
        if (f == NULL) {
            failed = 1;
            break;
        }
        argv = xrealloc(argv, (argc + nf + 1) * sizeof *argv);
        memcpy(argv + argc, f, nf * sizeof *f);
        argc += nf;
        argv[argc] = NULL;
        free(f);                        /* the strings now belong to argv */
        if (argc > 0 && argc == nf && !find_func(argv[0]) &&
            (strcmp(argv[0], "export") == 0 || strcmp(argv[0], "local") == 0 ||
             strcmp(argv[0], "readonly") == 0))
            declaration = 1;
    }
    if (failed) {
        expansion_failed();
        for (size_t k = 0; k < argc; k++)
            free(argv[k]);
        free(argv);
        return status;
    }

    struct redir_undo undo = { 0 };
    status = apply_redirs(sc, &undo);
    if (status != 0)
        failed = 1;

    /* Assignments take effect left to right, each expanded just before it
     * is made, so `a=1 b=$a` gives b=1. In front of a command they go into
     * the environment and the old values are remembered for afterwards. */
    struct { char *name, *old; } *saved = calloc(na + 1, sizeof *saved);
    if (saved == NULL) {
        perror("ash: calloc");
        exit(2);
    }
    size_t made = 0;
    for (; made < na && !failed; made++) {
        const char *word = sc->words[made];
        char *val = expand_assign_value(strchr(word, '=') + 1, &status);
        if (val == NULL) {
            failed = 1;
            expansion_failed();
            break;
        }
        char *name = strndup(word, name_len(word, SIZE_MAX));
        if (name == NULL) {
            perror("ash: strndup");
            exit(2);
        }
        if (var_is_readonly(name)) {
            fprintf(stderr, "ash: %s: readonly variable\n", name);
            free(name);
            free(val);
            status = 1;
            failed = 1;
            expansion_failed();         /* bash -c stops here too */
            break;
        }
        if (argc == 0) {
            var_set(name, val);
            free(name);
        } else {
            const char *old = getenv(name);
            saved[made].old = old ? xstrdup(old) : NULL;
            saved[made].name = name;
            setenv(name, val, 1);
        }
        free(val);
    }

    if (!failed && opt_xtrace)
        xtrace(sc, na, argv);
    if (!failed && interrupted)
        status = subst_status;          /* Ctrl-C killed a $( ): the command does not run */
    else if (!failed)
        status = argc == 0 ? (subst_status >= 0 ? subst_status : 0) : dispatch(argv);

    for (size_t a = made; a-- > 0; ) {  /* reverse, so `x=1 x=2 cmd` restores right */
        if (saved[a].name == NULL)
            continue;
        if (saved[a].old)
            setenv(saved[a].name, saved[a].old, 1);
        else
            unsetenv(saved[a].name);
        free(saved[a].name);
        free(saved[a].old);
    }
    free(saved);
    if (keep_redirs) {
        keep_redirs = 0;
        keep_redirs_now(&undo);
    } else {
        undo_redirs(&undo);
    }

    for (size_t k = 0; k < argc; k++)
        free(argv[k]);
    free(argv);
    return status;
}

/* ---- the tree walker ---------------------------------------------------- */

static int exec_node(const struct node *n);
static void run_pending_traps(void);
static void reset_traps_in_child(void);
static int pending_trap_signal(void);
static int finish(void);

/* Run n in a forked copy of the shell and exit with its status. Used for
 * pipeline members, ( subshells ) and background jobs; the copy's changes
 * (cd, variables, exit) never reach this shell. */
static void exec_in_child(const struct node *n) {
    reset_traps_in_child();
    interactive = 0;                    /* no farewell banner, no prompt-only behaviour */
    loop_depth = 0;                     /* break in a subshell cannot leave our loop */
    /* A lone simple command has nothing to come back to: exec it in place. */
    no_fork = n->kind == N_SIMPLE ||
              (n->kind == N_PIPELINE && n->nkids == 1 && !n->bang &&
               n->kids[0]->kind == N_SIMPLE);
    exec_node(n);
    int st = finish();                  /* a trap set in the subshell runs on its EXIT */
    flush_all();                        /* _exit skips stdio's flush */
    _exit(st);
}

/* `a | b | c`. Every member is forked, built-ins included (so `cd x | cat`
 * changes nothing in this shell, as in bash), all run at once joined by
 * pipes, and the status is the last member's. A single command is not a
 * pipeline and runs in the shell itself. */
static int run_pipeline(const struct node *pl) {
    int status;
    if (pl->bang)
        errexit_ignored++;
    if (pl->nkids == 0) {               /* a lone `!` */
        status = 0;
    } else if (pl->nkids == 1) {
        status = exec_node(pl->kids[0]);
    } else {
        flush_all();
        pid_t *pids = calloc(pl->nkids, sizeof *pids);
        if (pids == NULL) {
            perror("ash: calloc");
            exit(2);
        }
        size_t started = 0;
        int prev = -1;                  /* read end of the pipe from the last member */
        status = 0;
        for (size_t c = 0; c < pl->nkids; c++) {
            int fds[2] = { -1, -1 };
            if (c + 1 < pl->nkids && pipe2(fds, O_CLOEXEC) < 0) {
                perror("ash: pipe");
                status = 1;
                break;
            }
            pid_t pid = fork();
            if (pid < 0) {
                perror("ash: fork");
                if (fds[0] >= 0) {
                    close(fds[0]);
                    close(fds[1]);
                }
                status = 1;
                break;
            }
            if (pid == 0) {
                child_signals();
                if (prev >= 0) {
                    dup2(prev, STDIN_FILENO);
                    close(prev);
                }
                if (fds[1] >= 0) {
                    dup2(fds[1], STDOUT_FILENO);
                    close(fds[1]);
                    close(fds[0]);
                }
                exec_in_child(pl->kids[c]);
            }
            pids[started++] = pid;
            if (prev >= 0)
                close(prev);
            if (fds[1] >= 0)
                close(fds[1]);
            prev = fds[0];
        }
        if (prev >= 0)
            close(prev);
        for (size_t k = 0; k < started; k++) {
            int st = wait_for(pids[k]);
            if (opt_pipefail) {
                if (st != 0)
                    status = st;        /* the rightmost member that failed */
            } else if (k == pl->nkids - 1) {
                status = st;
            }
        }
        free(pids);
    }
    if (pl->bang)
        errexit_ignored--;
    return pl->bang ? !status : status;
}

/* `a && b || c`: a command after && runs only if the status so far is 0;
 * after || only if it is not. A skipped command leaves the status alone,
 * so `false && a || b` runs b. */
static int run_and_or(const struct node *ao) {
    int more = ao->nkids > 1;
    errexit_ignored += more;
    int status = exec_node(ao->kids[0]);
    errexit_ignored -= more;
    for (size_t c = 1; c < ao->nkids && !stopping(); c++) {
        if ((ao->ops[c] == T_AND_IF && status != 0) || (ao->ops[c] == T_OR_IF && status == 0))
            continue;
        more = c + 1 < ao->nkids;
        errexit_ignored += more;
        status = exec_node(ao->kids[c]);
        errexit_ignored -= more;
    }
    return status;
}

/* `a & `: run a in a forked copy of the shell and carry on at once with
 * status 0. No job control yet -- finished background children are reaped
 * before each prompt (reap_background). */
static int run_background(const struct node *n) {
    flush_all();
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        return 1;
    }
    if (pid == 0) {
        in_background = 1;
        signal(SIGINT, SIG_IGN);
        signal(SIGQUIT, SIG_IGN);
        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            dup2(devnull, STDIN_FILENO);
            if (devnull != STDIN_FILENO)
                close(devnull);
        }
        exec_in_child(n);
    }
    last_bg_pid = pid;
    return 0;
}

static int run_list(const struct node *list) {
    int status = 0;
    for (size_t k = 0; k < list->nkids && !stopping(); k++)
        status = list->ops[k] ? run_background(list->kids[k]) : exec_node(list->kids[k]);
    return status;
}

static int run_subshell(const struct node *n) {
    flush_all();
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        return 1;
    }
    if (pid == 0) {
        child_signals();
        exec_in_child(n->body);
    }
    return wait_for(pid);
}

static int run_if(const struct node *n) {
    errexit_ignored++;
    int c = exec_node(n->cond);
    errexit_ignored--;
    if (stopping())
        return c;
    if (c == 0)
        return exec_node(n->body);
    return n->alt ? exec_node(n->alt) : 0;
}

/* After a break or continue reached a loop: does this loop stop? Consumes
 * one level. `break N` stops N loops; `continue N` stops N-1 loops and the
 * Nth one goes round again. */
static int loop_should_stop(void) {
    if (breaking) {
        breaking--;
        return 1;
    }
    return --continuing > 0;
}

static int run_while(const struct node *n, int until) {
    int status = 0;
    loop_depth++;
    for (;;) {
        errexit_ignored++;
        int c = exec_node(n->cond);
        errexit_ignored--;
        if (breaking || continuing) {
            if (loop_should_stop())
                break;
            continue;
        }
        if (stopping() || (c == 0) == until)
            break;
        status = exec_node(n->body);
        if (breaking || continuing) {
            if (loop_should_stop())
                break;
            continue;
        }
        if (stopping())
            break;
    }
    loop_depth--;
    return status;
}

static int run_for(const struct node *n) {
    char **items = NULL;
    size_t nitems = 0;
    if (n->has_in) {
        for (size_t w = 0; w < n->nwords; w++) {
            size_t nf;
            int st = 0;
            char **f = expand_word(n->words[w], &nf, &st);
            if (f == NULL) {
                expansion_failed();
                for (size_t k = 0; k < nitems; k++)
                    free(items[k]);
                free(items);
                return st;
            }
            items = xrealloc(items, (nitems + nf + 1) * sizeof *items);
            memcpy(items + nitems, f, nf * sizeof *f);
            nitems += nf;
            free(f);
        }
    } else {                            /* for x; do ... -- the positional parameters */
        size_t np = pos_count();
        items = xrealloc(items, (np + 1) * sizeof *items);
        for (size_t k = 1; k <= np; k++)
            items[nitems++] = xstrdup(pos_get(k));
    }

    int status = 0;
    loop_depth++;
    for (size_t k = 0; k < nitems; k++) {
        var_set(n->name, items[k]);
        status = exec_node(n->body);
        if (breaking || continuing) {
            if (loop_should_stop())
                break;
            continue;
        }
        if (stopping())
            break;
    }
    loop_depth--;
    for (size_t k = 0; k < nitems; k++)
        free(items[k]);
    free(items);
    return status;
}

static int run_case(const struct node *n) {
    int st = 0;
    char *subject = expand_case_word(n->words[0], &st);
    if (subject == NULL) {
        expansion_failed();
        return st;
    }
    int status = 0;
    for (size_t i = 0; i < n->nitems; i++) {
        const struct case_item *item = &n->items[i];
        for (size_t p = 0; p < item->npat; p++) {
            char *pat = expand_pattern(item->patterns[p], &st);
            if (pat == NULL) {
                expansion_failed();
                free(subject);
                return st;
            }
            int hit = fnmatch(pat, subject, 0) == 0;
            free(pat);
            if (hit) {
                status = item->body ? exec_node(item->body) : 0;
                free(subject);
                return status;
            }
        }
    }
    free(subject);
    return status;
}

/* Run one node of the tree. Every node that finishes leaves its status in
 * $?, so `if false; then :; else echo $?; fi` sees the condition's 1. */
static int exec_node(const struct node *n) {
    struct redir_undo undo = { 0 };
    int status;
    if (opt_noexec && !interactive)     /* set -n: from here on, nothing runs */
        return last_status;
    if (n->kind != N_SIMPLE && n->nredir > 0) {
        status = apply_redirs(n, &undo);
        if (status != 0) {
            undo_redirs(&undo);
            return last_status = status;
        }
    }
    switch (n->kind) {
    case N_SIMPLE:   status = run_simple(n); break;
    case N_PIPELINE: status = run_pipeline(n); break;
    case N_AND_OR:   status = run_and_or(n); break;
    case N_LIST:     status = run_list(n); break;
    case N_GROUP:    status = exec_node(n->body); break;
    case N_SUBSHELL: status = run_subshell(n); break;
    case N_IF:       status = run_if(n); break;
    case N_WHILE:    status = run_while(n, 0); break;
    case N_UNTIL:    status = run_while(n, 1); break;
    case N_FOR:      status = run_for(n); break;
    case N_CASE:     status = run_case(n); break;
    case N_FUNCDEF:  define_function(n->name, n->body); status = 0; break;
    default:         status = 2; break;
    }
    if (n->kind != N_SIMPLE && n->nredir > 0)
        undo_redirs(&undo);
    last_status = status;
    /* set -e: a pipeline that fails where failure is not being tested
     * ends the shell (or the subshell it runs in). */
    if (n->kind == N_PIPELINE && !n->bang && status != 0 && opt_errexit &&
        errexit_ignored == 0 && shell_running && !returning && !breaking && !continuing)
        shell_running = 0;
    if (any_trap_pending)
        run_pending_traps();
    return last_status;
}

static void reap_background(void) {
    while (waitpid(-1, NULL, WNOHANG) > 0)
        ;
}

/* Lex and run a whole command string. Like bash, it parses and runs one
 * complete command (one line, or a compound command over several lines)
 * at a time, so a syntax error on line 2 does not stop line 1 from running.
 * A syntax error sets status 2 and abandons the rest of the string.
 *
 * nested: the string is an `eval` or a `. file` inside a running command,
 * so a break, continue or return in it must carry on outwards instead of
 * being cleared. Returns how many commands ran (eval of nothing is 0). */
static int run_source(const char *src, int nested) {
    struct token_list tl;
    char err[128];
    if (lex(src, &tl, err, sizeof err) < 0) {
        fprintf(stderr, "ash: %s\n", err);
        last_status = 2;
        tokens_free(&tl);
        return 1;
    }

    if (tl.heredoc_eof)
        fprintf(stderr, "ash: warning: here-document delimited by end-of-file (wanted `%s')\n",
                tl.heredoc_wanted ? tl.heredoc_wanted : "");

    const struct token *t = tl.v;
    size_t pos = 0;
    int ran = 0;
    if (!nested) {
        interrupted = 0;
        pending_sigint = 0;
    }
    while (shell_running && !interrupted && !(nested && stopping())) {
        while (t[pos].kind == T_NEWLINE)
            pos++;
        if (t[pos].kind == T_EOF)
            break;
        struct node *cmd;
        enum parse_status st = parse_complete_command(t, &pos, &cmd, 0);
        if (st == PARSE_INCOMPLETE)
            fprintf(stderr, "ash: syntax error: unexpected end of file\n");
        if (st != PARSE_OK) {
            node_free(cmd);
            last_status = st == PARSE_ERROR ? parse_error_status : 2;
            break;
        }
        exec_node(cmd);
        node_free(cmd);
        ran++;
        if (!nested)
            breaking = continuing = 0;  /* break outside any loop goes no further */
    }
    tokens_free(&tl);
    return ran;
}

static void run_line(const char *src) {
    run_source(src, 0);
}

/* Does src need more lines before it can run? (An open quote, an
 * unfinished if/while/for/case/{ / (, a trailing | && || or backslash.)
 * Parses quietly; a real syntax error is "finished" and gets reported when
 * the line runs. */
static int line_incomplete(const char *src) {
    size_t len = strlen(src), bs = 0;
    while (bs < len && src[len - 1 - bs] == '\\')
        bs++;
    if (bs % 2 == 1)
        return 1;

    struct token_list tl;
    char err[128];
    if (lex(src, &tl, err, sizeof err) < 0) {
        tokens_free(&tl);
        return strncmp(err, "unexpected EOF", 14) == 0;
    }
    if (tl.heredoc_eof) {               /* still inside a here-document */
        tokens_free(&tl);
        return 1;
    }
    size_t pos = 0;
    int more = 0;
    for (;;) {
        while (tl.v[pos].kind == T_NEWLINE)
            pos++;
        if (tl.v[pos].kind == T_EOF)
            break;
        struct node *cmd;
        enum parse_status st = parse_complete_command(tl.v, &pos, &cmd, 1);
        node_free(cmd);
        if (st != PARSE_OK) {
            more = st == PARSE_INCOMPLETE;
            break;
        }
    }
    tokens_free(&tl);
    return more;
}

/* ---- built-ins that run shell code (stage 6) ---------------------------- */

/* Read a whole file into a string. NULL with *err = errno on failure. */
static char *read_file(const char *path, int *err) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        *err = errno;
        return NULL;
    }
    struct stat st;
    if (fstat(fd, &st) == 0 && S_ISDIR(st.st_mode)) {
        close(fd);
        *err = EISDIR;
        return NULL;
    }
    size_t len = 0, cap = 4096;
    char *buf = malloc(cap);
    if (buf == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    for (;;) {
        if (len + 1 >= cap)
            buf = xrealloc(buf, cap *= 2);
        ssize_t got = read(fd, buf + len, cap - len - 1);
        if (got < 0 && errno == EINTR)
            continue;
        if (got < 0) {
            *err = errno;
            close(fd);
            free(buf);
            return NULL;
        }
        if (got == 0)
            break;
        len += (size_t)got;
    }
    close(fd);
    buf[len] = '\0';
    return buf;
}

/* Where PATH finds name, malloc'd, or NULL. want_exec: an executable
 * program (command -v); otherwise a readable file (`. name`). */
static char *path_search(const char *name, int want_exec) {
    const char *path = getenv("PATH");
    if (path == NULL || *name == '\0')
        return NULL;
    size_t nl = strlen(name);
    for (const char *p = path; ; ) {
        const char *colon = strchr(p, ':');
        size_t dl = colon ? (size_t)(colon - p) : strlen(p);
        char *full = malloc(dl + 1 + nl + 1);
        if (full == NULL) {
            perror("ash: malloc");
            exit(2);
        }
        if (dl == 0)
            strcpy(full, name);         /* an empty PATH entry is the current directory */
        else
            snprintf(full, dl + 1 + nl + 1, "%.*s/%s", (int)dl, p, name);
        struct stat st;
        if (stat(full, &st) == 0 && S_ISREG(st.st_mode) &&
            access(full, want_exec ? X_OK : R_OK) == 0)
            return full;
        free(full);
        if (colon == NULL)
            return NULL;
        p = colon + 1;
    }
}

/* Parse a status argument (return, exit-like); -1 if it is not a number. */
static int parse_status_arg(const char *s, int *out) {
    char *end;
    errno = 0;
    long v = strtol(s, &end, 10);
    if (*s == '\0' || *end != '\0' || errno != 0)
        return -1;
    *out = (int)(v & 0xff);
    return 0;
}

static int builtin_colon(char **args) {
    (void)args;
    return 0;
}

static int builtin_false(char **args) {
    (void)args;
    return 1;
}

/* Write all of buf to fd 1, after anything stdio still holds. */
static int write_out(const char *buf, size_t len) {
    flush_all();
    while (len > 0) {
        ssize_t w = write(STDOUT_FILENO, buf, len);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        buf += w;
        len -= (size_t)w;
    }
    return 0;
}

struct sbuf_out {
    char *s;
    size_t len, cap;
};

static void out_putc(struct sbuf_out *o, char c) {
    if (o->len + 1 >= o->cap)
        o->s = xrealloc(o->s, o->cap = o->cap ? o->cap * 2 : 128);
    o->s[o->len++] = c;
}

static void out_puts(struct sbuf_out *o, const char *s) {
    while (*s)
        out_putc(o, *s++);
}

/* echo -e escapes. Returns 1 if \c was seen (stop all output there). */
static int echo_escapes(struct sbuf_out *o, const char *s) {
    for (; *s; s++) {
        if (*s != '\\' || s[1] == '\0') {
            out_putc(o, *s);
            continue;
        }
        s++;
        switch (*s) {
        case 'a': out_putc(o, '\a'); break;
        case 'b': out_putc(o, '\b'); break;
        case 'c': return 1;
        case 'e': case 'E': out_putc(o, '\033'); break;
        case 'f': out_putc(o, '\f'); break;
        case 'n': out_putc(o, '\n'); break;
        case 'r': out_putc(o, '\r'); break;
        case 't': out_putc(o, '\t'); break;
        case 'v': out_putc(o, '\v'); break;
        case '\\': out_putc(o, '\\'); break;
        case '0': {                     /* \0nnn: up to three octal digits */
            int v = 0, k = 0;
            while (k < 3 && s[1] >= '0' && s[1] <= '7') {
                v = v * 8 + (*++s - '0');
                k++;
            }
            out_putc(o, (char)v);
            break;
        }
        case 'x': {                     /* \xHH: one or two hex digits */
            int v = 0, k = 0;
            for (;;) {
                char h = s[1];
                int d = (h >= '0' && h <= '9') ? h - '0'
                      : (h >= 'a' && h <= 'f') ? h - 'a' + 10
                      : (h >= 'A' && h <= 'F') ? h - 'A' + 10 : -1;
                if (d < 0 || k == 2)
                    break;
                v = v * 16 + d;
                s++;
                k++;
            }
            if (k == 0) {
                out_putc(o, '\\');
                out_putc(o, 'x');
            } else {
                out_putc(o, (char)v);
            }
            break;
        }
        default:
            out_putc(o, '\\');
            out_putc(o, *s);
        }
    }
    return 0;
}

/* echo [-neE]... [args]: bash's built-in echo. Options are only words made
 * of n, e and E; anything else is printed. Output goes out in one write, so
 * a write error (`echo x >&-`) is reported and nothing is left buffered to
 * appear later. */
static int builtin_echo(char **args) {
    int newline = 1, escapes = 0;
    size_t i = 1;
    for (; args[i] != NULL && args[i][0] == '-' && args[i][1] != '\0'; i++) {
        const char *f = args[i] + 1;
        if (strspn(f, "neE") != strlen(f))
            break;
        for (; *f; f++) {
            if (*f == 'n')
                newline = 0;
            else
                escapes = *f == 'e';
        }
    }
    struct sbuf_out o = { 0 };
    int stop = 0;
    for (size_t first = i; args[i] != NULL && !stop; i++) {
        if (i > first)
            out_putc(&o, ' ');
        if (escapes)
            stop = echo_escapes(&o, args[i]);
        else
            out_puts(&o, args[i]);
    }
    if (newline && !stop)
        out_putc(&o, '\n');
    int rc = write_out(o.s ? o.s : "", o.len);
    free(o.s);
    if (rc < 0) {
        fprintf(stderr, "ash: echo: write error: %s\n", strerror(errno));
        return 1;
    }
    return 0;
}

static int builtin_return(char **args) {
    int status = last_status;
    if (args[1] != NULL && parse_status_arg(args[1], &status) < 0) {
        fprintf(stderr, "ash: return: %s: numeric argument required\n", args[1]);
        status = 2;
    }
    if (func_depth == 0 && source_depth == 0) {
        fprintf(stderr, "ash: return: can only `return' from a function or sourced script\n");
        return 1;
    }
    returning = 1;
    return_status = status;
    return status;
}

/* Split NAME=value (or NAME) for local / export / readonly. Returns the
 * name (malloc'd) and points *value at the value or NULL; NULL if the name
 * is not valid (after saying so). */
static char *decl_name(const char *cmd, const char *arg, const char **value) {
    const char *eq = strchr(arg, '=');
    size_t nl = eq ? (size_t)(eq - arg) : strlen(arg);
    char *name = strndup(arg, nl);
    if (name == NULL) {
        perror("ash: strndup");
        exit(2);
    }
    if (!is_valid_name(name)) {
        fprintf(stderr, "ash: %s: `%s': not a valid identifier\n", cmd, arg);
        free(name);
        return NULL;
    }
    *value = eq ? eq + 1 : NULL;
    return name;
}

static int builtin_local(char **args) {
    if (func_depth == 0) {
        fprintf(stderr, "ash: local: can only be used in a function\n");
        return 1;
    }
    int status = 0;
    for (size_t i = 1; args[i] != NULL; i++) {
        const char *value;
        char *name = decl_name("local", args[i], &value);
        if (name == NULL) {
            status = 1;
            continue;
        }
        if (var_is_readonly(name)) {
            fprintf(stderr, "ash: local: %s: readonly variable\n", name);
            status = 1;
        } else {
            var_make_local(name);
            if (value != NULL && var_set(name, value) < 0)
                status = 1;
        }
        free(name);
    }
    return status;
}

static int builtin_export(char **args) {
    int unexport = 0;
    size_t i = 1;
    for (; args[i] != NULL && args[i][0] == '-'; i++) {
        if (strcmp(args[i], "--") == 0) {
            i++;
            break;
        }
        if (strcmp(args[i], "-n") == 0) {
            unexport = 1;
        } else if (strcmp(args[i], "-p") != 0) {
            fprintf(stderr, "ash: export: %s: invalid option\n", args[i]);
            return 2;
        }
    }
    if (args[i] == NULL) {
        var_print_exported();
        return 0;
    }
    int status = 0;
    for (; args[i] != NULL; i++) {
        const char *value;
        char *name = decl_name("export", args[i], &value);
        if (name == NULL) {
            status = 1;
            continue;
        }
        if (value != NULL && var_set(name, value) < 0)
            status = 1;
        else if (unexport)
            var_unexport(name);
        else
            var_export(name);
        free(name);
    }
    return status;
}

static int builtin_readonly(char **args) {
    size_t i = 1;
    if (args[i] != NULL && strcmp(args[i], "-p") == 0)
        i++;
    int status = 0;
    for (; args[i] != NULL; i++) {
        const char *value;
        char *name = decl_name("readonly", args[i], &value);
        if (name == NULL) {
            status = 1;
            continue;
        }
        if (value != NULL && var_set(name, value) < 0)
            status = 1;
        else
            var_set_readonly(name);
        free(name);
    }
    return status;
}

static int builtin_unset(char **args) {
    int funcs_only = 0, vars_only = 0;
    size_t i = 1;
    for (; args[i] != NULL && args[i][0] == '-'; i++) {
        if (strcmp(args[i], "-f") == 0) {
            funcs_only = 1;
        } else if (strcmp(args[i], "-v") == 0) {
            vars_only = 1;
        } else if (strcmp(args[i], "--") == 0) {
            i++;
            break;
        } else {
            fprintf(stderr, "ash: unset: %s: invalid option\n", args[i]);
            return 2;
        }
    }
    int status = 0;
    for (; args[i] != NULL; i++) {
        if (funcs_only) {
            unset_function(args[i]);
            continue;
        }
        if (!is_valid_name(args[i])) {
            fprintf(stderr, "ash: unset: `%s': not a valid identifier\n", args[i]);
            status = 1;
            continue;
        }
        /* Plain `unset f` removes a variable f, or else a function f. */
        if (!vars_only && var_get(args[i]) == NULL && find_func(args[i]) != NULL) {
            unset_function(args[i]);
            continue;
        }
        if (var_unset(args[i]) < 0)
            status = 1;
    }
    return status;
}

/* The options set -o knows, and the letter each one also has. */
static const struct {
    const char *name;
    char letter;
    int *flag;
} shell_options[] = {
    { "errexit",  'e', &opt_errexit },
    { "noglob",   'f', &opt_noglob },
    { "noexec",   'n', &opt_noexec },
    { "nounset",  'u', &opt_nounset },
    { "xtrace",   'x', &opt_xtrace },
    { "pipefail", 0,   &opt_pipefail },
};
#define N_SHELL_OPTIONS (sizeof shell_options / sizeof shell_options[0])

/* Turn option `letter` (or long `name`) on or off. -1 if there is no
 * such option. */
static int set_option(char letter, const char *name, int on) {
    for (size_t k = 0; k < N_SHELL_OPTIONS; k++) {
        if ((letter && shell_options[k].letter == letter) ||
            (name && strcmp(shell_options[k].name, name) == 0)) {
            *shell_options[k].flag = on;
            return 0;
        }
    }
    return -1;
}

/* set: with no arguments, list the variables. -e -u -x -f -n (and + to
 * turn off), -o name / +o name, -o alone to show them all; whatever is
 * left (or everything after --) becomes $1 $2 .... */
static int builtin_set(char **args) {
    if (args[1] == NULL) {
        var_print_all();
        return 0;
    }
    size_t i = 1;
    int had_dashdash = 0;
    for (; args[i] != NULL; i++) {
        const char *a = args[i];
        if (strcmp(a, "--") == 0) {
            had_dashdash = 1;
            i++;
            break;
        }
        if ((a[0] != '-' && a[0] != '+') || a[1] == '\0')
            break;
        int on = a[0] == '-';
        if (strcmp(a + 1, "o") == 0) {
            if (args[i + 1] == NULL) {
                for (size_t k = 0; k < N_SHELL_OPTIONS; k++) {
                    if (on)
                        printf("%-15s\t%s\n", shell_options[k].name,
                               *shell_options[k].flag ? "on" : "off");
                    else
                        printf("set %co %s\n", *shell_options[k].flag ? '-' : '+',
                               shell_options[k].name);
                }
                return 0;
            }
            if (set_option(0, args[++i], on) < 0) {
                fprintf(stderr, "ash: set: %s: invalid option name\n", args[i]);
                return 2;
            }
            continue;
        }
        for (const char *f = a + 1; *f; f++) {
            if (set_option(*f, NULL, on) < 0) {
                fprintf(stderr, "ash: set: %c%c: invalid option\n", a[0], *f);
                return 2;
            }
        }
    }
    if (args[i] != NULL || had_dashdash) {
        size_t n = 0;
        while (args[i + n] != NULL)
            n++;
        pos_set_params(n, args + i);
    }
    return 0;
}

static int builtin_shift(char **args) {
    long n = 1;
    if (args[1] != NULL) {
        char *end;
        n = strtol(args[1], &end, 10);
        if (*args[1] == '\0' || *end != '\0' || n < 0) {
            fprintf(stderr, "ash: shift: %s: numeric argument required\n", args[1]);
            return 1;
        }
    }
    return pos_shift((size_t)n) < 0 ? 1 : 0;
}

/* . file [args]: run the file's commands in this shell. A name without a
 * slash is looked for on PATH first and then in the current directory
 * (bash does the same). `return` leaves the file. */
static int builtin_dot(char **args) {
    if (args[1] == NULL) {
        fprintf(stderr, "ash: %s: filename argument required\n", args[0]);
        return 2;
    }
    char *found = strchr(args[1], '/') ? NULL : path_search(args[1], 0);
    const char *path = found ? found : args[1];
    int err;
    char *src = read_file(path, &err);
    if (src == NULL) {
        fprintf(stderr, "ash: %s: %s\n", args[1], strerror(err));
        free(found);
        return 1;
    }
    free(found);

    struct pos_saved *saved = NULL;
    if (args[2] != NULL) {
        size_t n = 0;
        while (args[2 + n] != NULL)
            n++;
        saved = pos_save();
        pos_set_params(n, args + 2);
    }
    source_depth++;
    int ran = run_source(src, 1);
    source_depth--;
    int status = ran ? last_status : 0;
    if (returning) {
        status = return_status;
        returning = 0;
    }
    if (saved != NULL)
        pos_restore(saved);
    free(src);
    return status;
}

/* eval args: join them with spaces and run the result as shell code. */
static int builtin_eval(char **args) {
    size_t len = 0;
    for (size_t i = 1; args[i] != NULL; i++)
        len += strlen(args[i]) + 1;
    if (len == 0)
        return 0;
    char *src = malloc(len);
    if (src == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    src[0] = '\0';
    for (size_t i = 1; args[i] != NULL; i++) {
        if (i > 1)
            strcat(src, " ");
        strcat(src, args[i]);
    }
    int ran = run_source(src, 1);
    free(src);
    return ran ? last_status : 0;
}

/* exec cmd args: become cmd (this never returns; a cmd that cannot run
 * ends the shell with 126/127, as in bash). exec with only redirections:
 * keep them. */
static int builtin_exec(char **args) {
    if (args[1] == NULL) {
        keep_redirs = 1;
        return 0;
    }
    flush_all();
    child_signals();
    signal(SIGQUIT, SIG_DFL);
    exec_command(args + 1);
    return 127;                         /* not reached */
}

static int builtin_command(char **args) {
    int describe = 0;
    size_t i = 1;
    for (; args[i] != NULL && args[i][0] == '-' && args[i][1] != '\0'; i++) {
        if (strcmp(args[i], "--") == 0) {
            i++;
            break;
        }
        if (strcmp(args[i], "-v") == 0)
            describe = 1;
        else if (strcmp(args[i], "-p") != 0)
            break;
    }
    if (args[i] == NULL)
        return 0;
    if (!describe)
        return dispatch_no_functions(args + i);

    /* command -v: a name for built-ins and functions, a path for programs,
     * nothing (status 1) for what cannot be found. */
    int status = 0;
    for (; args[i] != NULL; i++) {
        if (find_func(args[i]) != NULL || find_builtin(args[i]) != NULL) {
            puts(args[i]);
            continue;
        }
        if (strchr(args[i], '/') != NULL) {
            if (access(args[i], X_OK) == 0)
                puts(args[i]);
            else
                status = 1;
            continue;
        }
        char *found = path_search(args[i], 1);
        if (found != NULL) {
            puts(found);
            free(found);
        } else {
            status = 1;
        }
    }
    return status;
}

static int builtin_builtin(char **args) {
    if (args[1] == NULL)
        return 0;
    const builtin *b = find_builtin(args[1]);
    if (b == NULL) {
        fprintf(stderr, "ash: builtin: %s: not a shell builtin\n", args[1]);
        return 1;
    }
    return b->fn(args + 1);
}

/* read [-r] [-p prompt] [name ...]: read one line from standard input and
 * split it with IFS into the names; the last name gets the rest of the
 * line. Without -r a backslash quotes the next character (which then never
 * splits) and backslash-newline continues the line. One byte at a time, so
 * nothing after the line is taken from a pipe that something else will
 * read. Status 1 at end of input, even if part of a line was read. */
static int builtin_read(char **args) {
    int raw = 0;
    const char *prompt = NULL;
    size_t i = 1;
    for (; args[i] != NULL && args[i][0] == '-' && args[i][1] != '\0'; i++) {
        if (strcmp(args[i], "--") == 0) {
            i++;
            break;
        }
        if (strcmp(args[i], "-r") == 0) {
            raw = 1;
        } else if (strcmp(args[i], "-p") == 0 && args[i + 1] != NULL) {
            prompt = args[++i];
        } else {
            fprintf(stderr, "ash: read: %s: invalid option\n", args[i]);
            return 2;
        }
    }
    char **names = args + i;
    for (char **n = names; *n != NULL; n++) {
        if (!is_valid_name(*n)) {
            fprintf(stderr, "ash: read: `%s': not a valid identifier\n", *n);
            return 1;
        }
    }
    if (prompt != NULL && isatty(STDIN_FILENO)) {
        fputs(prompt, stderr);
        fflush(stderr);
    }

    /* The line, and which of its bytes were escaped by a backslash. */
    struct sbuf_out line = { 0 }, esc = { 0 };
    int eof = 0;
    for (;;) {
        char c;
        ssize_t r = read(STDIN_FILENO, &c, 1);
        if (r < 0 && errno == EINTR) {
            if (pending_sigint) {
                free(line.s);
                free(esc.s);
                stopping();             /* turns the Ctrl-C into `interrupted` */
                return 130;
            }
            if (any_trap_pending) {
                free(line.s);
                free(esc.s);
                return 128 + pending_trap_signal();
            }
            continue;
        }
        if (r <= 0) {
            eof = 1;
            break;
        }
        if (c == '\n')
            break;
        if (c == '\\' && !raw) {
            char n;
            ssize_t r2;
            do
                r2 = read(STDIN_FILENO, &n, 1);
            while (r2 < 0 && errno == EINTR && !pending_sigint);
            if (r2 <= 0) {
                eof = 1;
                break;
            }
            if (n == '\n')
                continue;               /* line continuation */
            out_putc(&line, n);
            out_putc(&esc, 1);
            continue;
        }
        out_putc(&line, c);
        out_putc(&esc, 0);
    }
    out_putc(&line, '\0');
    size_t len = line.len - 1;

    if (*names == NULL) {
        var_set("REPLY", line.s);
    } else {
        const char *ifs = var_get("IFS");
        if (ifs == NULL)
            ifs = " \t\n";
        #define IS_DELIM(k) (!esc.s[k] && line.s[k] != '\0' && strchr(ifs, line.s[k]) != NULL)
        #define IS_WS(k)    (IS_DELIM(k) && strchr(" \t\n", line.s[k]) != NULL)
        size_t pos = 0;
        while (pos < len && IS_WS(pos))
            pos++;
        for (char **n = names; *n != NULL; n++) {
            struct sbuf_out field = { 0 };
            if (n[1] == NULL) {
                /* The last name: everything left, minus trailing IFS
                 * blanks. */
                size_t end = len;
                while (end > pos && IS_WS(end - 1))
                    end--;
                /* One trailing non-blank delimiter (with the blanks around
                 * it, which make one delimiter together) goes too, if it is
                 * the only delimiter left: "a:b:" with IFS=: gives b, while
                 * "a:b:c:" keeps "b:c:" (bash's rule). */
                if (end > pos && IS_DELIM(end - 1) && !IS_WS(end - 1)) {
                    size_t start = end - 1;
                    while (start > pos && IS_WS(start - 1))
                        start--;
                    int alone = 1;
                    for (size_t k = pos; k < start; k++)
                        if (IS_DELIM(k))
                            alone = 0;
                    if (alone)
                        end = start;
                }
                for (size_t k = pos; k < end; k++)
                    out_putc(&field, line.s[k]);
                pos = len;
            } else {
                while (pos < len && !IS_DELIM(pos))
                    out_putc(&field, line.s[pos++]);
                /* One delimiter: blanks, optionally one non-blank IFS
                 * character, more blanks. */
                while (pos < len && IS_WS(pos))
                    pos++;
                if (pos < len && IS_DELIM(pos) && !IS_WS(pos)) {
                    pos++;
                    while (pos < len && IS_WS(pos))
                        pos++;
                }
            }
            out_putc(&field, '\0');
            if (var_set(*n, field.s) < 0) {
                free(field.s);
                free(line.s);
                free(esc.s);
                return 1;
            }
            free(field.s);
        }
        #undef IS_DELIM
        #undef IS_WS
    }
    free(line.s);
    free(esc.s);
    return eof ? 1 : 0;
}

/* wait [pid ...]: wait for background commands; with no pid, for all of
 * them. The status is the last pid's (127 if it is not our child). */
static int builtin_wait(char **args) {
    flush_all();
    if (args[1] == NULL) {
        for (;;) {
            pid_t r = waitpid(-1, NULL, 0);
            if (r > 0)
                continue;
            if (errno == EINTR && any_trap_pending)
                return 128 + pending_trap_signal();
            if (errno == EINTR && !pending_sigint)
                continue;
            break;
        }
        if (pending_sigint) {
            stopping();
            return 130;
        }
        return 0;
    }
    int status = 0;
    for (size_t i = 1; args[i] != NULL; i++) {
        char *end;
        long pid = strtol(args[i], &end, 10);
        if (*args[i] == '\0' || *end != '\0' || pid <= 0) {
            fprintf(stderr, "ash: wait: `%s': not a pid\n", args[i]);
            status = 1;
            continue;
        }
        int st;
        pid_t r;
        while ((r = waitpid((pid_t)pid, &st, 0)) < 0 && errno == EINTR && !pending_sigint)
            ;
        if (r < 0) {
            if (pending_sigint) {
                stopping();
                return 130;
            }
            status = 127;
        } else {
            status = WIFSIGNALED(st) ? 128 + WTERMSIG(st) : WEXITSTATUS(st);
        }
    }
    return status;
}

/* ---- traps (stage 9) ---------------------------------------------------- */

static const struct {
    const char *name;
    int sig;
} signal_names[] = {
    { "EXIT", 0 },        { "HUP", SIGHUP },     { "INT", SIGINT },
    { "QUIT", SIGQUIT },  { "ILL", SIGILL },     { "TRAP", SIGTRAP },
    { "ABRT", SIGABRT },  { "BUS", SIGBUS },     { "FPE", SIGFPE },
    { "KILL", SIGKILL },  { "USR1", SIGUSR1 },   { "SEGV", SIGSEGV },
    { "USR2", SIGUSR2 },  { "PIPE", SIGPIPE },   { "ALRM", SIGALRM },
    { "TERM", SIGTERM },  { "CHLD", SIGCHLD },   { "CONT", SIGCONT },
    { "STOP", SIGSTOP },  { "TSTP", SIGTSTP },   { "TTIN", SIGTTIN },
    { "TTOU", SIGTTOU },  { "URG", SIGURG },     { "XCPU", SIGXCPU },
    { "XFSZ", SIGXFSZ },  { "VTALRM", SIGVTALRM }, { "PROF", SIGPROF },
    { "WINCH", SIGWINCH }, { "IO", SIGIO },      { "SYS", SIGSYS },
};
#define N_SIGNAL_NAMES (sizeof signal_names / sizeof signal_names[0])

/* EXIT, INT, SIGINT, int, 2 -> the number; -1 if it is none of those. */
static int parse_signal(const char *s) {
    if (*s >= '0' && *s <= '9') {
        char *end;
        long v = strtol(s, &end, 10);
        return (*end == '\0' && v >= 0 && v < NTRAP) ? (int)v : -1;
    }
    if (strncasecmp(s, "SIG", 3) == 0)
        s += 3;
    for (size_t k = 0; k < N_SIGNAL_NAMES; k++)
        if (strcasecmp(s, signal_names[k].name) == 0)
            return signal_names[k].sig;
    return -1;
}

static const char *signal_name(int sig, char *buf, size_t n) {
    for (size_t k = 0; k < N_SIGNAL_NAMES; k++) {
        if (signal_names[k].sig == sig) {
            snprintf(buf, n, "%s%s", sig == 0 ? "" : "SIG", signal_names[k].name);
            return buf;
        }
    }
    snprintf(buf, n, "%d", sig);
    return buf;
}

/* Put a signal back to what the shell does without a trap. */
static void default_disposition(int sig) {
    if (interactive && sig == SIGINT) {
        struct sigaction sa;
        memset(&sa, 0, sizeof sa);
        sa.sa_handler = on_sigint;
        sigemptyset(&sa.sa_mask);
        sigaction(SIGINT, &sa, NULL);
    } else if (interactive && (sig == SIGQUIT || sig == SIGTERM)) {
        signal(sig, SIG_IGN);
    } else {
        signal(sig, SIG_DFL);
    }
}

static void set_trap(int sig, const char *action) {
    free(trap_action[sig]);
    trap_action[sig] = NULL;
    if (action != NULL) {
        trap_action[sig] = strdup(action);
        if (trap_action[sig] == NULL) {
            perror("ash: strdup");
            exit(2);
        }
    }
    if (sig == 0)
        return;
    if (action == NULL) {
        default_disposition(sig);
    } else if (*action == '\0') {
        signal(sig, SIG_IGN);
    } else if (sig == SIGINT && interactive) {
        default_disposition(sig);       /* on_sigint hands it to the trap */
    } else {
        struct sigaction sa;
        memset(&sa, 0, sizeof sa);
        sa.sa_handler = on_trapped;
        sigemptyset(&sa.sa_mask);
        sigaction(sig, &sa, NULL);      /* no SA_RESTART: wait and read return */
    }
}

/* A subshell starts with the traps reset, except that ignored signals stay
 * ignored (POSIX). */
static void reset_traps_in_child(void) {
    for (int sig = 0; sig < NTRAP; sig++) {
        trap_pending[sig] = 0;
        if (trap_action[sig] != NULL && trap_action[sig][0] != '\0') {
            free(trap_action[sig]);
            trap_action[sig] = NULL;
            if (sig != 0)
                signal(sig, SIG_DFL);
        }
    }
    any_trap_pending = 0;
}

static int pending_trap_signal(void) {
    for (int sig = 1; sig < NTRAP; sig++)
        if (trap_pending[sig])
            return sig;
    return 0;
}

/* Run a trap's action. $? inside it is the status from before, and is put
 * back after it -- unless the action ends the shell with exit. */
static void run_trap_action(const char *action) {
    char *copy = strdup(action);        /* the action may replace its own trap */
    if (copy == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    int saved = last_status;
    int saved_ignored = errexit_ignored;
    run_source(copy, 1);
    errexit_ignored = saved_ignored;
    if (shell_running)
        last_status = saved;
    free(copy);
}

static void run_pending_traps(void) {
    static int running = 0;
    if (running)
        return;                         /* a signal during a trap waits its turn */
    running = 1;
    while (any_trap_pending) {
        any_trap_pending = 0;
        for (int sig = 1; sig < NTRAP; sig++) {
            if (!trap_pending[sig])
                continue;
            trap_pending[sig] = 0;
            if (trap_action[sig] != NULL && trap_action[sig][0] != '\0')
                run_trap_action(trap_action[sig]);
        }
    }
    running = 0;
}

/* The shell is about to end: run the EXIT trap once and return the status
 * to exit with -- the one it was leaving with, or the trap's own `exit n`. */
static int finish(void) {
    if (trap_action[0] == NULL || trap_action[0][0] == '\0')
        return last_status;
    char *action = trap_action[0];
    trap_action[0] = NULL;              /* runs once, even if it calls exit */
    int status = last_status;
    shell_running = 1;
    interrupted = returning = breaking = continuing = 0;
    errexit_ignored = 0;
    run_source(action, 1);
    if (!shell_running)
        status = last_status;           /* the trap said `exit n` */
    shell_running = 0;
    free(action);
    flush_all();
    return status;
}

/* trap [-p] | trap action sig... | trap - sig... | trap '' sig... */
static int builtin_trap(char **args) {
    size_t i = 1;
    if (args[i] != NULL && strcmp(args[i], "--") == 0)
        i++;
    if (args[i] == NULL || strcmp(args[i], "-p") == 0) {
        for (int sig = 0; sig < NTRAP; sig++) {
            if (trap_action[sig] == NULL)
                continue;
            char name[32];
            fputs("trap -- '", stdout);
            for (const char *c = trap_action[sig]; *c; c++) {
                if (*c == '\'')
                    fputs("'\\''", stdout);
                else
                    putchar(*c);
            }
            printf("' %s\n", signal_name(sig, name, sizeof name));
        }
        return 0;
    }
    const char *action = args[i++];
    int reset = strcmp(action, "-") == 0;
    /* POSIX: a first operand that is a signal number means "reset". */
    if (args[i] == NULL) {
        int sig = (*action >= '0' && *action <= '9') ? parse_signal(action) : -1;
        if (sig < 0) {
            fprintf(stderr, "ash: trap: usage: trap [-p] [action signal ...]\n");
            return 2;
        }
        set_trap(sig, NULL);
        return 0;
    }
    int status = 0;
    for (; args[i] != NULL; i++) {
        int sig = parse_signal(args[i]);
        if (sig < 0) {
            fprintf(stderr, "ash: trap: %s: invalid signal specification\n", args[i]);
            status = 1;
            continue;
        }
        set_trap(sig, reset ? NULL : action);
    }
    return status;
}

/* ---- command substitution ----------------------------------------------- */

/* $(cmd): run cmd in a forked copy of the shell with its stdout on a pipe,
 * and collect everything it writes. The copy has the same variables and
 * parameters, but nothing it changes (cd, x=1, exit) reaches this shell. */
char *shell_capture(const char *src) {
    int fds[2];
    if (pipe2(fds, O_CLOEXEC) < 0) {
        perror("ash: pipe");
        return NULL;
    }
    flush_all();
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        close(fds[0]);
        close(fds[1]);
        return NULL;
    }
    if (pid == 0) {
        reset_traps_in_child();
        child_signals();
        dup2(fds[1], STDOUT_FILENO);
        close(fds[1]);
        close(fds[0]);
        interactive = 0;
        no_fork = 0;
        opt_errexit = 0;                /* bash clears -e inside $( ) */
        run_line(src);
        int st = finish();
        flush_all();
        _exit(st);
    }
    close(fds[1]);

    size_t len = 0, cap = 256;
    char *buf = malloc(cap);
    if (buf == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    for (;;) {
        if (len + 1 >= cap)
            buf = xrealloc(buf, cap *= 2);
        ssize_t got = read(fds[0], buf + len, cap - len - 1);
        if (got < 0 && errno == EINTR)
            continue;
        if (got <= 0)
            break;
        /* A NUL cannot be part of a shell string; drop it, as bash does. */
        size_t kept = len;
        for (size_t k = len; k < len + (size_t)got; k++)
            if (buf[k] != '\0')
                buf[kept++] = buf[k];
        len = kept;
    }
    close(fds[0]);
    buf[len] = '\0';
    subst_status = wait_for(pid);
    last_status = subst_status;         /* $? right after it, as in x=$(false); echo $? */
    return buf;
}

/* ---- main --------------------------------------------------------------- */

/* Read all of stdin into one string, for commands piped in rather than
 * typed: `ssh host < script.sh`, `echo cmd | ash`. Returns NULL on a read
 * error. */
static char *read_all_stdin(void) {
    size_t len = 0, cap = 4096;
    char *buf = malloc(cap);
    if (buf == NULL)
        return NULL;
    for (;;) {
        if (len + 1 >= cap) {
            char *grown = realloc(buf, cap *= 2);
            if (grown == NULL) {
                free(buf);
                return NULL;
            }
            buf = grown;
        }
        size_t got = fread(buf + len, 1, cap - len - 1, stdin);
        len += got;
        if (got == 0) {
            if (ferror(stdin)) {
                free(buf);
                return NULL;
            }
            break;
        }
    }
    buf[len] = '\0';
    return buf;
}

int main(int argc, char **argv) {
    /* PATH continuity first, so even `ash -c "some-tool ..."` finds ~/.local/bin. */
    ensure_local_bin_on_path();
    shell_pid = getpid();
    pos_set(argv[0], 0, NULL);

    /* Options, the way login programs and tools actually call a shell:
     *   ash -c 'cmd'   ssh, scp, rsync, launchers
     *   ash -lc 'cmd'  tools that want a login environment (flags combine)
     *   ash -l / -i / -s / -   login, interactive, read stdin: accepted
     *   ash --version / --help print and exit (fastfetch asks `ash --help`)
     * Anything else is refused with status 2 rather than ignored: an ignored
     * option used to drop the caller into an interactive shell, which sat
     * waiting for input that would never come. */
    int have_c = 0;
    const char *command = NULL;
    int command_at = 0;
    const char *script = NULL;
    int script_at = 0;
    for (int a = 1; a < argc; a++) {
        const char *arg = argv[a];
        if (strcmp(arg, "--version") == 0) {
            puts("ash " ASH_VERSION);
            return 0;
        }
        if (strcmp(arg, "--help") == 0) {
            builtin_help(NULL);
            return 0;
        }
        if (strcmp(arg, "--login") == 0 || strcmp(arg, "-") == 0)
            continue;
        if (strcmp(arg, "--") == 0) {       /* end of options */
            if (a + 1 >= argc)
                break;
            arg = argv[++a];
        } else if (arg[0] == '-' && arg[1] == '-') {
            fprintf(stderr, "ash: %s: invalid option\n", arg);
            return 2;
        } else if (arg[0] == '-') {
            for (const char *f = arg + 1; *f != '\0'; f++) {
                if (*f == 'c') {
                    have_c = 1;
                } else if (*f == 'o') {
                    /* -o name, as in set -o */
                    if (a + 1 >= argc || set_option(0, argv[a + 1], 1) < 0) {
                        fprintf(stderr, "ash: -o: %s: invalid option name\n",
                                a + 1 < argc ? argv[a + 1] : "");
                        return 2;
                    }
                    a++;
                } else if (*f != 'l' && *f != 'i' && *f != 's' &&
                           set_option(*f, NULL, 1) < 0) {
                    fprintf(stderr, "ash: -%c: invalid option\n", *f);
                    return 2;
                }
            }
            continue;
        }
        if (have_c) {
            /* The command string. As in every sh, the words after it are
             * $0 $1 $2 ...:  ash -c 'echo $1' name arg  */
            command = arg;
            command_at = a;
            break;
        }
        /* ash script [args]: run a file, with $0 the file and $1 ... the
         * rest. */
        script = arg;
        script_at = a;
        break;
    }

    if (have_c) {
        if (command == NULL) {
            fprintf(stderr, "ash: -c: option requires an argument\n");
            return 2;
        }
        if (command_at + 1 < argc)
            pos_set(argv[command_at + 1], (size_t)(argc - command_at - 2),
                    argv + command_at + 2);
        run_line(command);
        return finish();
    }

    if (script != NULL) {
        int err;
        char *src = read_file(script, &err);
        if (src == NULL) {
            fprintf(stderr, "ash: %s: %s\n", script, strerror(err));
            return err == ENOENT ? 127 : 126;
        }
        pos_set(script, (size_t)(argc - script_at - 1), argv + script_at + 1);
        run_line(src);
        free(src);
        return finish();
    }

    /* Commands piped in, not typed: no prompt, no line editing, no history,
     * and the normal (non-interactive) signal handling. */
    if (!isatty(STDIN_FILENO)) {
        char *src = read_all_stdin();
        if (src == NULL) {
            perror("ash: reading standard input");
            return 2;
        }
        run_line(src);
        free(src);
        return finish();
    }

    /* Interactive. A login shell must survive the keyboard: it ignores
     * SIGINT (Ctrl-C), SIGQUIT (Ctrl-\, which used to kill the session) and
     * SIGTERM, as bash does; each command gets them back before it runs
     * (child_signals). */
    /* Ctrl-C is caught rather than ignored, so a loop of built-ins can be
     * interrupted too; the handler only raises a flag (pending_sigint). At
     * the prompt the line editor turns the terminal's signal keys off, so
     * no Ctrl-C reaches the shell there at all. */
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_sigint;
    sa.sa_flags = 0;                    /* no SA_RESTART: Ctrl-C interrupts `read` and `wait` */
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    signal(SIGQUIT, SIG_IGN);
    signal(SIGTERM, SIG_IGN);

    interactive = 1;
    history_init();

    /* A command can span lines (`if true` <Enter> `then ...`): while what has
     * been typed is unfinished, ask for more with "> ", then run it whole.
     * Each physical line goes into the history as typed. */
    char prompt[PATH_MAX + 64];
    char *pending = NULL;
    while (shell_running) {
        if (pending == NULL) {
            reap_background();
            build_prompt(prompt, sizeof prompt);
        } else {
            strcpy(prompt, "> ");
        }

        char *line = le_readline(prompt);
        if (line == NULL) {             /* Ctrl-D / EOF */
            putchar('\n');
            if (pending != NULL) {
                fprintf(stderr, "ash: syntax error: unexpected end of file\n");
                free(pending);
                pending = NULL;
                last_status = 2;
                continue;
            }
            break;
        }
        history_record(line);

        if (pending != NULL) {
            size_t len = strlen(pending) + 1 + strlen(line) + 1;
            char *joined = malloc(len);
            if (joined == NULL) {
                perror("ash: malloc");
                exit(2);
            }
            snprintf(joined, len, "%s\n%s", pending, line);
            free(pending);
            free(line);
            line = joined;
        }
        if (line_incomplete(line)) {
            pending = line;
            continue;
        }
        pending = NULL;
        run_line(line);
        free(line);
    }

    return finish();
}
