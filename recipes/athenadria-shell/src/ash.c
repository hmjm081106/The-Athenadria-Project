/*
 * ash -- the Athenadria Shell.
 *
 * Version 0.7, grown from the original Project.c foundation (read -> tokenize
 * -> fork/exec). Highlights:
 *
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
 * Not yet (the roadmap to /bin/sh, in order): if/for/while/case -- stage 5;
 * functions, `.`, more built-ins -- 6; globbing and the rest of field
 * splitting -- 7; here-documents -- 8; set -e and traps -- 9. bash remains
 * /bin/sh and the system's script engine until ash passes the bash-oracle
 * harness (tests/ash/) for that stage.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). All Rights Reserved.
 * No licence is granted; see LICENSE at the repository root.
 */

#define _GNU_SOURCE                     /* pipe2 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>
#include <limits.h>
#include <stdint.h>
#include <pwd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <fcntl.h>


#include "expand.h"
#include "lex.h"
#include "lineedit.h"
#include "vars.h"

#define MAX_ARGS 64
#define HISTORY_MAX 2000
#define ASH_VERSION "0.7"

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
    signal(SIGTERM, SIG_DFL);
    if (in_background)
        return;
    signal(SIGINT, SIG_DFL);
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
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) {
            perror("ash: waitpid");
            return 1;
        }
    }
    if (WIFSIGNALED(status)) {
        if (WTERMSIG(status) == SIGINT && interactive && !interrupted) {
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

/* ---- running a command line --------------------------------------------- */

/* The grammar ash runs so far (POSIX names):
 *
 *   list      := and_or ( (';' | '&') and_or )* [';' | '&']
 *   and_or    := pipeline ( ('&&' | '||') newline* pipeline )*
 *   pipeline  := ['!'] command ( '|' newline* command )*
 *   command   := ( word | redirect )+
 *   redirect  := [IO_NUMBER] ('<' | '>' | '>>' | '<>' | '>|' | '<&' | '>&') word
 */

/* One redirection: `2>err` is { fd 2, T_GREAT, "err" }. */
struct redir {
    int fd;                             /* the fd being redirected */
    enum tok_kind op;
    char *target;                       /* raw word, expanded when it runs */
};

/* One simple command. The words stay raw (quotes and all) until the command
 * is about to run. Expanding while parsing would be wrong: in
 * `x=1 && echo $x` the whole chain is parsed before x=1 has run. */
struct simple_cmd {
    char **words;
    size_t n;
    struct redir *redirs;
    size_t nredir;
};

/* `a | b | c`, or `! a | b`, and how it connects to the next pipeline in
 * its and-or chain: T_AND_IF (&&), T_OR_IF (||), or T_EOF for the last. */
struct pipeline {
    struct simple_cmd *cmds;
    size_t n;
    int bang;                           /* leading `!`: invert the status */
    enum tok_kind next_op;
};

/* An and-or chain: `a && b || c`, run in the foreground or, with a
 * trailing '&', in the background. */
struct and_or {
    struct pipeline *pipes;
    size_t n;
    int background;
};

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

static void simple_free(struct simple_cmd *sc) {
    for (size_t w = 0; w < sc->n; w++)
        free(sc->words[w]);
    free(sc->words);
    for (size_t r = 0; r < sc->nredir; r++)
        free(sc->redirs[r].target);
    free(sc->redirs);
}

static void pipeline_free(struct pipeline *pl) {
    for (size_t c = 0; c < pl->n; c++)
        simple_free(&pl->cmds[c]);
    free(pl->cmds);
    pl->cmds = NULL;
    pl->n = 0;
}

static void and_or_free(struct and_or *ao) {
    for (size_t p = 0; p < ao->n; p++)
        pipeline_free(&ao->pipes[p]);
    free(ao->pipes);
    ao->pipes = NULL;
    ao->n = 0;
}

static void syntax_error(const struct token *t) {
    if (t->kind == T_EOF)
        fprintf(stderr, "ash: syntax error: unexpected end of file\n");
    else
        fprintf(stderr, "ash: syntax error near unexpected token `%s'\n",
                t->kind == T_WORD || t->kind == T_IO_NUMBER
                    ? t->text : tok_spelling(t->kind));
}

/* Operators the lexer knows but ash cannot run yet. Saying so plainly beats
 * silently doing the wrong thing. Returns 1 if t is one of them. */
static int not_yet(const struct token *t) {
    const char *what;
    switch (t->kind) {
    case T_LPAREN:
        what = "subshells ( ) arrive in stage 5";
        break;
    case T_DLESS: case T_DLESSDASH:
        what = "here-documents (<<) arrive in stage 8";
        break;
    default:
        return 0;
    }
    fprintf(stderr, "ash: not supported yet: %s\n", what);
    return 1;
}

static int is_redir_op(enum tok_kind k) {
    switch (k) {
    case T_LESS: case T_GREAT: case T_DGREAT: case T_LESSGREAT:
    case T_CLOBBER: case T_LESSAND: case T_GREATAND:
        return 1;
    default:
        return 0;
    }
}

/* Parse one simple command at *pos: words and redirections in any order
 * (`>f echo hi` is fine). Returns 0, or -1 after printing why not. */
static int parse_command(const struct token *t, size_t *pos, struct simple_cmd *out) {
    memset(out, 0, sizeof *out);
    for (;;) {
        const struct token *tk = &t[*pos];
        if (tk->kind == T_WORD) {
            out->words = xrealloc(out->words, (out->n + 1) * sizeof *out->words);
            out->words[out->n++] = xstrdup(tk->text);
            (*pos)++;
            continue;
        }
        int fd = -1;
        if (tk->kind == T_IO_NUMBER) {
            errno = 0;
            long v = strtol(tk->text, NULL, 10);
            if (errno != 0 || v > INT_MAX) {
                fprintf(stderr, "ash: %s: bad file descriptor\n", tk->text);
                return -1;
            }
            fd = (int)v;
            tk = &t[++(*pos)];          /* the lexer only makes IO_NUMBER before < or > */
        }
        if (is_redir_op(tk->kind)) {
            const struct token *target = &t[*pos + 1];
            if (target->kind != T_WORD) {
                if (!not_yet(target))
                    syntax_error(target);
                return -1;
            }
            enum tok_kind op = tk->kind;
            if (fd < 0)
                fd = (op == T_LESS || op == T_LESSGREAT || op == T_LESSAND) ? 0 : 1;
            out->redirs = xrealloc(out->redirs, (out->nredir + 1) * sizeof *out->redirs);
            out->redirs[out->nredir++] = (struct redir){ fd, op, xstrdup(target->text) };
            *pos += 2;
            continue;
        }
        if (not_yet(tk))                /* a here-document, `2<<EOF` too */
            return -1;
        break;
    }
    if (out->n == 0 && out->nredir == 0) {
        syntax_error(&t[*pos]);
        return -1;
    }
    return 0;
}

/* Parse a pipeline at *pos:  ['!'] command ( '|' newline* command )*  */
static int parse_pipeline(const struct token *t, size_t *pos, struct pipeline *pl) {
    memset(pl, 0, sizeof *pl);
    pl->next_op = T_EOF;
    /* `!` is a reserved word only as the first word of a pipeline. */
    while (t[*pos].kind == T_WORD && strcmp(t[*pos].text, "!") == 0) {
        pl->bang = !pl->bang;
        (*pos)++;
    }
    for (;;) {
        struct simple_cmd sc;
        if (parse_command(t, pos, &sc) < 0) {
            simple_free(&sc);
            return -1;
        }
        pl->cmds = xrealloc(pl->cmds, (pl->n + 1) * sizeof *pl->cmds);
        pl->cmds[pl->n++] = sc;
        if (t[*pos].kind != T_PIPE)
            return 0;
        (*pos)++;
        while (t[*pos].kind == T_NEWLINE)   /* `a |<newline> b` continues */
            (*pos)++;
    }
}

/* Parse an and-or chain at *pos:  pipeline ( (&& | ||) newline* pipeline )*  */
static int parse_and_or(const struct token *t, size_t *pos, struct and_or *ao) {
    ao->pipes = NULL;
    ao->n = 0;
    ao->background = 0;
    for (;;) {
        struct pipeline pl;
        if (parse_pipeline(t, pos, &pl) < 0) {
            pipeline_free(&pl);
            return -1;
        }
        ao->pipes = xrealloc(ao->pipes, (ao->n + 1) * sizeof *ao->pipes);
        ao->pipes[ao->n++] = pl;

        enum tok_kind k = t[*pos].kind;
        if (k != T_AND_IF && k != T_OR_IF)
            return 0;
        ao->pipes[ao->n - 1].next_op = k;
        (*pos)++;
        while (t[*pos].kind == T_NEWLINE)   /* `a &&<newline> b` continues */
            (*pos)++;
    }
}

static int dispatch(char **argv) {
    for (size_t b = 0; b < builtins_count(); b++)
        if (strcmp(argv[0], builtins[b].name) == 0)
            return builtins[b].fn(argv);
    return spawn(argv);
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

/* ---- redirections ------------------------------------------------------- */

/* Redirections are applied to the shell's own file descriptors around the
 * command and then undone, so one path serves built-ins (`help > f`, which
 * run inside the shell) and external commands (which inherit the fds when
 * they are forked). The original fds are parked above 10 with close-on-exec
 * set, so no command ever sees the parked copies. */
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

/* Apply one redirection. Returns 0, or prints the error and returns the
 * status (1, as in bash). */
static int apply_redir(const struct redir *r, struct redir_undo *u) {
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

/* ---- running ------------------------------------------------------------ */

/* Expand and run one simple command, in this order (POSIX 2.9.1): expand
 * the command words, perform the redirections, then the assignments.
 *
 * Leading NAME=value words are assignments. With no command left they set
 * shell variables; in front of a command (`LANG=C sort`) they are put in
 * the environment for that command alone and taken back afterwards. The
 * command words are expanded before any assignment takes effect, so
 * `x=1 echo $x` prints the old x. */
static int run_simple(const struct simple_cmd *sc) {
    subst_status = -1;
    size_t na = 0;
    while (na < sc->n && is_assignment(sc->words[na]))
        na++;

    int status = 0;
    char **argv = NULL;
    size_t argc = 0;
    int failed = 0;
    for (size_t w = na; w < sc->n && !failed; w++) {
        size_t nf;
        char **f = expand_word(sc->words[w], &nf, &status);
        if (f == NULL) {
            failed = 1;
            break;
        }
        argv = xrealloc(argv, (argc + nf + 1) * sizeof *argv);
        memcpy(argv + argc, f, nf * sizeof *f);
        argc += nf;
        argv[argc] = NULL;
        free(f);                        /* the strings now belong to argv */
    }
    if (failed) {
        expansion_failed();
        for (size_t k = 0; k < argc; k++)
            free(argv[k]);
        free(argv);
        return status;
    }

    struct redir_undo undo = { 0 };
    for (size_t r = 0; r < sc->nredir && !failed; r++) {
        status = apply_redir(&sc->redirs[r], &undo);
        if (status != 0)
            failed = 1;
    }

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
    undo_redirs(&undo);

    for (size_t k = 0; k < argc; k++)
        free(argv[k]);
    free(argv);
    return status;
}

/* Run `a | b | c`. Every member is forked, built-ins included (so `cd x | cat`
 * changes nothing in this shell, as in bash), all run at once joined by
 * pipes, and the status is the last member's. A single command is not a
 * pipeline and runs in the shell itself. */
static int run_pipeline(const struct pipeline *pl) {
    int status;
    if (pl->n == 1) {
        status = run_simple(&pl->cmds[0]);
    } else {
        flush_all();
        pid_t *pids = calloc(pl->n, sizeof *pids);
        if (pids == NULL) {
            perror("ash: calloc");
            exit(2);
        }
        size_t started = 0;
        int prev = -1;                  /* read end of the pipe from the last member */
        status = 0;
        for (size_t c = 0; c < pl->n; c++) {
            int fds[2] = { -1, -1 };
            if (c + 1 < pl->n && pipe2(fds, O_CLOEXEC) < 0) {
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
                interactive = 0;        /* no farewell banner, no prompt-only behaviour */
                no_fork = 1;
                int st = run_simple(&pl->cmds[c]);
                flush_all();            /* _exit skips stdio's flush */
                _exit(st);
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
            if (k == pl->n - 1)
                status = st;
        }
        free(pids);
    }
    return pl->bang ? !status : status;
}

/* Run a chain left to right. A command after && runs only if the status so
 * far is 0; after || only if it is not. A skipped command leaves the status
 * alone, so `false && a || b` runs b. */
static int run_chain(const struct and_or *ao) {
    int status = run_pipeline(&ao->pipes[0]);
    for (size_t c = 1; c < ao->n && shell_running && !interrupted; c++) {
        enum tok_kind op = ao->pipes[c - 1].next_op;
        if ((op == T_AND_IF && status != 0) || (op == T_OR_IF && status == 0))
            continue;
        last_status = status;
        status = run_pipeline(&ao->pipes[c]);
    }
    return status;
}

static void run_and_or(const struct and_or *ao) {
    if (!ao->background) {
        last_status = run_chain(ao);
        return;
    }
    /* `a && b &`: the whole chain runs in a child; the shell carries on at
     * once with status 0. No job control yet -- finished background
     * children are reaped before each prompt (reap_background). */
    flush_all();
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        last_status = 1;
        return;
    }
    if (pid == 0) {
        interactive = 0;                /* no farewell banner from `exit` */
        in_background = 1;
        signal(SIGINT, SIG_IGN);
        signal(SIGQUIT, SIG_IGN);
        int devnull = open("/dev/null", O_RDONLY);
        if (devnull >= 0) {
            dup2(devnull, STDIN_FILENO);
            if (devnull != STDIN_FILENO)
                close(devnull);
        }
        int status = run_chain(ao);
        flush_all();                    /* _exit skips stdio's flush */
        _exit(status);
    }
    last_bg_pid = pid;
    last_status = 0;
}

static void reap_background(void) {
    while (waitpid(-1, NULL, WNOHANG) > 0)
        ;
}

/* Lex and run a whole command string. Like bash, it parses and runs one
 * complete command (one line, or several joined by && / || at a line end)
 * at a time, so a syntax error on line 2 does not stop line 1 from running.
 * A syntax error sets status 2 and abandons the rest of the string. */
static void run_line(const char *src) {
    struct token_list tl;
    char err[128];
    if (lex(src, &tl, err, sizeof err) < 0) {
        fprintf(stderr, "ash: %s\n", err);
        last_status = 2;
        tokens_free(&tl);
        return;
    }

    const struct token *t = tl.v;
    size_t pos = 0;
    interrupted = 0;
    while (shell_running && !interrupted) {
        while (t[pos].kind == T_NEWLINE)
            pos++;
        if (t[pos].kind == T_EOF)
            break;

        /* One complete command: and-or chains separated by ; or &, up to a
         * newline or the end. Parse it all before running any of it. */
        struct and_or *list = NULL;
        size_t n = 0;
        int bad = 0;
        for (;;) {
            struct and_or ao;
            if (parse_and_or(t, &pos, &ao) < 0) {
                and_or_free(&ao);
                bad = 1;
                break;
            }
            enum tok_kind k = t[pos].kind;
            if (k == T_AMP)
                ao.background = 1;
            struct and_or *grown = realloc(list, (n + 1) * sizeof *grown);
            if (grown == NULL) {
                perror("ash: realloc");
                exit(2);
            }
            list = grown;
            list[n++] = ao;

            if (k == T_SEMI || k == T_AMP) {
                pos++;
                k = t[pos].kind;        /* a trailing ; or & may end the line */
            }
            if (k == T_NEWLINE || k == T_EOF)
                break;
            if (t[pos - 1].kind != T_SEMI && t[pos - 1].kind != T_AMP) {
                /* two commands with no separator between them, e.g. `a )` */
                if (!not_yet(&t[pos]))
                    syntax_error(&t[pos]);
                bad = 1;
                break;
            }
        }

        if (!bad)
            for (size_t a = 0; a < n && shell_running && !interrupted; a++)
                run_and_or(&list[a]);
        for (size_t a = 0; a < n; a++)
            and_or_free(&list[a]);
        free(list);
        if (bad) {
            last_status = 2;
            break;
        }
    }
    tokens_free(&tl);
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
        child_signals();
        dup2(fds[1], STDOUT_FILENO);
        close(fds[1]);
        close(fds[0]);
        interactive = 0;
        no_fork = 0;
        run_line(src);
        flush_all();
        _exit(last_status);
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
                if (*f == 'c')
                    have_c = 1;
                else if (*f != 'l' && *f != 'i' && *f != 's') {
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
        fprintf(stderr, "ash: %s: running script files is not supported yet "
                        "(stage 6); run it with bash or sh\n", arg);
        return 2;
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
        return last_status;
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
        return last_status;
    }

    /* Interactive. A login shell must survive the keyboard: it ignores
     * SIGINT (Ctrl-C), SIGQUIT (Ctrl-\, which used to kill the session) and
     * SIGTERM, as bash does; each command gets them back before it runs
     * (child_signals). */
    signal(SIGINT, SIG_IGN);
    signal(SIGQUIT, SIG_IGN);
    signal(SIGTERM, SIG_IGN);

    interactive = 1;
    history_init();

    char prompt[PATH_MAX + 64];
    while (shell_running) {
        reap_background();
        build_prompt(prompt, sizeof prompt);

        char *line = le_readline(prompt);
        if (line == NULL) {             /* Ctrl-D / EOF: leave cleanly */
            putchar('\n');
            break;
        }
        history_record(line);

        run_line(line);
        free(line);
    }

    return last_status;
}
