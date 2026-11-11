/*
 * ash -- the Athenadria Shell.
 *
 * Version 0.4, grown from the original Project.c foundation (read -> tokenize
 * -> fork/exec). Highlights:
 *
 *   - 0.4, roadmap stage 1: a real lexer (lex.c). Quotes ('...', "...",
 *     backslash), comments, and command lists all work:
 *         echo 'a b' && ls -l; false || echo "it failed"; sleep 9 &
 *     Words keep their raw text and a temporary quote-removal pass stands in
 *     for expansion until stage 2, so $x is still printed literally. Pipes,
 *     redirections and ( ) are recognised but refused with a clear
 *     "not supported yet" instead of being mangled.
 *   - Line editing + history via readline: arrow keys, Ctrl-R, and a
 *     persistent ~/.ash_history. This is what lets ash be a real login shell.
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
 * Signal model (unchanged from 0.1, still login-safe): the shell ignores
 * SIGINT so a stray Ctrl-C can never drop your session; each child resets
 * SIGINT to default before exec, so Ctrl-C interrupts the running command.
 * readline is told NOT to install its own signal handlers (rl_catch_signals
 * = 0) so this single, simple model stays in force.
 *
 * Not yet (the roadmap to /bin/sh, in order): expansions and variables
 * ($x, $?, ${x:-y}) -- stage 2; pipes and redirections -- 3; $( ) and
 * $(( )) -- 4; if/for/while/case -- 5; functions, `.`, more built-ins -- 6;
 * globbing and field splitting -- 7; here-documents -- 8; set -e and
 * traps -- 9. bash remains /bin/sh and the system's script engine until
 * ash passes the bash-oracle harness (tests/ash/) for that stage.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>
#include <limits.h>
#include <pwd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/wait.h>

#include <readline/readline.h>
#include <readline/history.h>

#include "lex.h"

#define MAX_LINE 1024
#define MAX_ARGS 64
#define TOKEN_DELIMITERS " \t\r\n\a"
#define HISTORY_MAX 2000
#define ASH_VERSION "0.4"

/* Set to 0 by the exit built-in to end the main loop cleanly. */
static int shell_running = 1;
/* Exit status of the last command (return value of main(); future $?). */
static int last_status = 0;
/* 1 at the prompt, 0 under -c or in a background child. */
static int interactive = 0;

static char history_path[PATH_MAX];

/* ---- running external programs ------------------------------------------ */

/* Fork/exec argv and wait for it, returning its exit status. Shared by plain
 * external commands and by the Minerva-native built-ins (which are just
 * `minerva <sub> ...` under the hood). */
static int spawn(char **argv) {
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        return 1;
    }
    if (pid == 0) {
        signal(SIGINT, SIG_DFL);        /* the command responds to Ctrl-C */
        execvp(argv[0], argv);
        if (errno == ENOENT)
            fprintf(stderr, "ash: %s: command not found\n", argv[0]);
        else
            perror(argv[0]);
        _exit(127);
    }
    int status;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) {
            perror("ash: waitpid");
            return 1;
        }
    }
    return WIFEXITED(status) ? WEXITSTATUS(status)
                             : 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
}

/* ---- built-ins ---------------------------------------------------------- */

typedef int (*builtin_func)(char **args);

typedef struct {
    const char *name;
    builtin_func fn;
    const char *help;
} builtin;

static int builtin_cd(char **args) {
    const char *dir = args[1] ? args[1] : getenv("HOME");
    if (dir == NULL) {
        fprintf(stderr, "ash: cd: HOME is not set\n");
        return 1;
    }
    if (chdir(dir) != 0) {
        perror("ash: cd");
        return 1;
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

/* Build the "user@host:cwd$ " prompt into buf. readline needs the prompt as a
 * string (so it can measure it for line editing), not printf'd separately. */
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
    if (getcwd(cwd, sizeof cwd) == NULL)
        shown = "?";

    /* Collapse a leading $HOME to ~, the way an interactive shell does. */
    char tilde[PATH_MAX + 1];
    const char *home = getenv("HOME");
    if (home && *home && strncmp(cwd, home, strlen(home)) == 0 &&
        (cwd[strlen(home)] == '/' || cwd[strlen(home)] == '\0')) {
        snprintf(tilde, sizeof tilde, "~%s", cwd + strlen(home));
        shown = tilde;
    }

    snprintf(buf, n, "%s@%s:%s$ ", user, host, shown);
}

/* ---- history ------------------------------------------------------------ */

static void history_init(void) {
    const char *home = getenv("HOME");
    if (home == NULL)
        return;
    snprintf(history_path, sizeof history_path, "%s/.ash_history", home);
    using_history();
    read_history(history_path);
    stifle_history(HISTORY_MAX);
}

static void history_save(void) {
    if (history_path[0])
        write_history(history_path);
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

    char newpath[4096];
    snprintf(newpath, sizeof newpath, "%s:%s", dir, path);
    setenv("PATH", newpath, 1);
}

/* ---- command dispatch --------------------------------------------------- */

/* ---- running a command line (stage 1: lexer + lists) -------------------- */

/* One simple command and how it connects to the next one in its and-or
 * chain: T_AND_IF (&&), T_OR_IF (||), or T_EOF for the last command. */
struct simple_cmd {
    char **argv;                        /* quote-removed words, NULL-terminated */
    enum tok_kind next_op;
};

/* An and-or chain: `a && b || c`, run in the foreground or, with a
 * trailing '&', in the background. */
struct and_or {
    struct simple_cmd *cmds;
    size_t n;
    int background;
};

static void and_or_free(struct and_or *ao) {
    for (size_t c = 0; c < ao->n; c++) {
        for (char **w = ao->cmds[c].argv; *w != NULL; w++)
            free(*w);
        free(ao->cmds[c].argv);
    }
    free(ao->cmds);
    ao->cmds = NULL;
    ao->n = 0;
}

static void syntax_error(const struct token *t) {
    if (t->kind == T_EOF)
        fprintf(stderr, "ash: syntax error: unexpected end of file\n");
    else
        fprintf(stderr, "ash: syntax error near unexpected token `%s'\n",
                t->kind == T_WORD ? t->text : tok_spelling(t->kind));
}

/* Operators the lexer knows but ash cannot run yet. Saying so plainly beats
 * silently doing the wrong thing. Returns 1 if t is one of them. */
static int not_yet(const struct token *t) {
    const char *what;
    switch (t->kind) {
    case T_PIPE:
        what = "pipelines (|) arrive in stage 3";
        break;
    case T_LPAREN:
        what = "subshells ( ) arrive in stage 5";
        break;
    case T_IO_NUMBER: case T_LESS: case T_GREAT: case T_DGREAT:
    case T_LESSAND: case T_GREATAND: case T_LESSGREAT: case T_CLOBBER:
        what = "redirections arrive in stage 3";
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

/* Parse one simple command (one or more words) at *pos. Returns 0, or -1
 * after printing why not. */
static int parse_simple(const struct token *t, size_t *pos, struct simple_cmd *out) {
    size_t start = *pos;
    while (t[*pos].kind == T_WORD)
        (*pos)++;
    if (*pos == start) {
        if (!not_yet(&t[*pos]))
            syntax_error(&t[*pos]);
        return -1;
    }
    if (not_yet(&t[*pos]))              /* e.g. `echo a | cat`, `echo a >f` */
        return -1;

    size_t n = *pos - start;
    out->argv = malloc((n + 1) * sizeof *out->argv);
    if (out->argv == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    for (size_t w = 0; w < n; w++)
        out->argv[w] = word_unquote(t[start + w].text);
    out->argv[n] = NULL;
    out->next_op = T_EOF;
    return 0;
}

/* Parse an and-or chain at *pos:  simple ( (&& | ||) newline* simple )*  */
static int parse_and_or(const struct token *t, size_t *pos, struct and_or *ao) {
    ao->cmds = NULL;
    ao->n = 0;
    ao->background = 0;
    for (;;) {
        struct simple_cmd sc;
        if (parse_simple(t, pos, &sc) < 0)
            return -1;
        struct simple_cmd *grown = realloc(ao->cmds, (ao->n + 1) * sizeof *grown);
        if (grown == NULL) {
            perror("ash: realloc");
            exit(2);
        }
        ao->cmds = grown;
        ao->cmds[ao->n++] = sc;

        enum tok_kind k = t[*pos].kind;
        if (k != T_AND_IF && k != T_OR_IF)
            return 0;
        ao->cmds[ao->n - 1].next_op = k;
        (*pos)++;
        while (t[*pos].kind == T_NEWLINE)   /* `a &&<newline> b` continues */
            (*pos)++;
    }
}

static int run_simple(char **argv) {
    for (size_t b = 0; b < builtins_count(); b++)
        if (strcmp(argv[0], builtins[b].name) == 0)
            return builtins[b].fn(argv);
    return spawn(argv);
}

/* Run a chain left to right. A command after && runs only if the status so
 * far is 0; after || only if it is not. A skipped command leaves the status
 * alone, so `false && a || b` runs b. */
static int run_chain(const struct and_or *ao) {
    int status = run_simple(ao->cmds[0].argv);
    for (size_t c = 1; c < ao->n && shell_running; c++) {
        enum tok_kind op = ao->cmds[c - 1].next_op;
        if ((op == T_AND_IF && status != 0) || (op == T_OR_IF && status == 0))
            continue;
        last_status = status;
        status = run_simple(ao->cmds[c].argv);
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
    pid_t pid = fork();
    if (pid < 0) {
        perror("ash: fork");
        last_status = 1;
        return;
    }
    if (pid == 0) {
        interactive = 0;                /* no farewell banner from `exit` */
        _exit(run_chain(ao));
    }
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
    while (shell_running) {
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
            for (size_t a = 0; a < n && shell_running; a++)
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

/* ---- main --------------------------------------------------------------- */

int main(int argc, char **argv) {
    /* PATH continuity first, so even `ash -c "some-tool ..."` finds ~/.local/bin. */
    ensure_local_bin_on_path();

    /* Non-interactive: `ash -c "command"`. A login shell is invoked like this
     * by ssh/scp/rsync and some launchers. Other flags (-l, --login, -i, a
     * leading '-' as argv[0]) are login/interactive markers -- ignore them. */
    for (int a = 1; a < argc; a++) {
        /* `ash --version` and `ash --help` print and exit. Other tools ask a
         * shell about itself this way -- fastfetch runs `ash --help` to learn
         * the version. Without these, ash started an interactive session and
         * the caller sat waiting until its own timeout (5 seconds). */
        if (strcmp(argv[a], "--version") == 0) {
            puts("ash " ASH_VERSION);
            return 0;
        }
        if (strcmp(argv[a], "--help") == 0) {
            builtin_help(NULL);
            return 0;
        }
        if (strcmp(argv[a], "-c") == 0 && a + 1 < argc) {
            run_line(argv[a + 1]);
            return last_status;
        }
    }

    /* Interactive. A login shell must survive Ctrl-C: the shell ignores
     * SIGINT, children reset it to default before exec. Keep readline out of
     * signal handling so this one model governs everything. */
    signal(SIGINT, SIG_IGN);
    rl_catch_signals = 0;

    interactive = 1;
    history_init();

    char prompt[PATH_MAX + 64];
    while (shell_running) {
        reap_background();
        build_prompt(prompt, sizeof prompt);

        char *line = readline(prompt);
        if (line == NULL) {             /* Ctrl-D / EOF: leave cleanly */
            putchar('\n');
            break;
        }
        if (*line != '\0')
            add_history(line);

        run_line(line);
        free(line);
    }

    history_save();
    return last_status;
}
