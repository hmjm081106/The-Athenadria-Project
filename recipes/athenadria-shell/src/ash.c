/*
 * ash -- the Athenadria Shell.
 *
 * Version 0.2, grown from the original Project.c foundation (read -> tokenize
 * -> fork/exec). What 0.2 adds over 0.1:
 *
 *   - Line editing + history via readline: arrow keys, Ctrl-R, and a
 *     persistent ~/.ash_history. This is what lets ash be a real login shell.
 *   - A native command family that surfaces Minerva's own dependency
 *     intelligence -- why / deps / rdeps / owns / inspect -- so the shell can
 *     explain the system, not just run programs. These are thin fronts over
 *     the queries Minerva already measures from real ELF linkage; the shell
 *     does not reimplement any of that.
 *
 * Signal model (unchanged from 0.1, still login-safe): the shell ignores
 * SIGINT so a stray Ctrl-C can never drop your session; each child resets
 * SIGINT to default before exec, so Ctrl-C interrupts the running command.
 * readline is told NOT to install its own signal handlers (rl_catch_signals
 * = 0) so this single, simple model stays in force.
 *
 * Deliberately NOT in 0.2 (tracked for later): quoted/escaped arguments,
 * pipes and redirection, job control, scripting, and richer diagnostics
 * (e.g. impact-of-removal, missing-library suggestions). ash is an
 * interactive shell; bash remains /bin/sh and the system's script engine.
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
#include <sys/wait.h>

#include <readline/readline.h>
#include <readline/history.h>

#define MAX_LINE 1024
#define MAX_ARGS 64
#define TOKEN_DELIMITERS " \t\r\n\a"
#define HISTORY_MAX 2000

/* Set to 0 by the exit built-in to end the main loop cleanly. */
static int shell_running = 1;
/* Exit status of the last command (return value of main(); future $?). */
static int last_status = 0;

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
    fputs("\033[2J\033[H", stdout);     /* ANSI: erase screen, cursor home */
    fflush(stdout);
    return 0;
}

static int builtin_exit(char **args) {
    (void)args;
    printf("Leaving the Athenadria shell.\n");
    shell_running = 0;
    return 0;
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
    puts("  Athenadria Shell (ash) 0.2");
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

/* ---- main loop ---------------------------------------------------------- */

int main(void) {
    char *args[MAX_ARGS];
    char prompt[PATH_MAX + 64];

    /* A login shell must survive Ctrl-C: the shell ignores SIGINT, children
     * reset it to default before exec. Keep readline out of signal handling
     * so this one model governs everything. */
    signal(SIGINT, SIG_IGN);
    rl_catch_signals = 0;

    history_init();

    while (shell_running) {
        build_prompt(prompt, sizeof prompt);

        char *line = readline(prompt);
        if (line == NULL) {             /* Ctrl-D / EOF: leave cleanly */
            putchar('\n');
            break;
        }
        if (*line != '\0')
            add_history(line);

        /* Tokenize, as the foundation did. readline gives us a fresh buffer; it
         * is long-lived enough for strtok's in-place pointers to stay valid
         * until we free it at the end of the iteration. */
        int i = 0;
        args[i] = strtok(line, TOKEN_DELIMITERS);
        while (args[i] != NULL && i < MAX_ARGS - 1) {
            i++;
            args[i] = strtok(NULL, TOKEN_DELIMITERS);
        }
        args[i] = NULL;

        if (args[0] == NULL) {
            free(line);
            continue;                   /* blank line */
        }

        /* Built-in? Dispatch through the table. */
        int handled = 0;
        for (size_t b = 0; b < builtins_count(); b++) {
            if (strcmp(args[0], builtins[b].name) == 0) {
                last_status = builtins[b].fn(args);
                handled = 1;
                break;
            }
        }
        if (!handled)
            last_status = spawn(args);  /* external command */

        free(line);
    }

    history_save();
    return last_status;
}
