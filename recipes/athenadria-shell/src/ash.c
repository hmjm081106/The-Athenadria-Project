/*
 * ash -- the Athenadria Shell.
 *
 * The native command environment of Athenadria. This is version 0.1: a
 * correct, small interactive shell, grown directly from the original
 * Project.c foundation (same read -> tokenize -> fork/exec main loop, same
 * strtok tokenizer). What 0.1 adds over the foundation:
 *
 *   - exit actually exits (the foundation's exit held a copy of cd's body).
 *   - a builtin dispatch TABLE instead of an if/else chain, so new builtins
 *     -- eventually the Athenadria-native ones (why, impact, inspect) -- are
 *     one row to add, not another branch in main().
 *   - SIGINT (Ctrl-C) is handled safely for a LOGIN shell: the shell ignores
 *     it so a stray Ctrl-C can never drop your session; each child resets it
 *     to default so Ctrl-C still interrupts the running command.
 *   - clear + help built-ins, a user@host:cwd prompt, exit-status tracking,
 *     and an EINTR-safe wait.
 *
 * Deliberately NOT in 0.1 (tracked for later): quoted/escaped arguments,
 * pipes and redirection, job control, line editing/history, and the native
 * Minerva/ELF command family. strtok stays for now to keep 0.1 on the same
 * tokenizer the foundation used.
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

#define MAX_LINE 1024
#define MAX_ARGS 64
#define TOKEN_DELIMITERS " \t\r\n\a"

/* Set to 0 by the exit built-in to end the main loop cleanly. */
static int shell_running = 1;
/* Exit status of the last command, for the return value of main() (and a
 * future $? built-in). */
static int last_status = 0;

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
    /* ANSI: erase screen (2J) then move the cursor home (H). */
    fputs("\033[2J\033[H", stdout);
    fflush(stdout);
    return 0;
}

static int builtin_exit(char **args) {
    (void)args;
    printf("Leaving the Athenadria shell.\n");
    shell_running = 0;
    return 0;
}

/* Forward reference: help lists the table, so the table must be visible. */
static const builtin builtins[];
static size_t builtins_count(void);

static int builtin_help(char **args) {
    (void)args;
    puts("");
    puts("  Athenadria Shell (ash) 0.1");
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
    { "cd",    builtin_cd,    "cd [dir]   change directory (no argument -> $HOME)" },
    { "clear", builtin_clear, "clear      clear the screen" },
    { "help",  builtin_help,  "help       show this menu" },
    { "exit",  builtin_exit,  "exit       leave the shell" },
};

static size_t builtins_count(void) {
    return sizeof(builtins) / sizeof(builtins[0]);
}

/* ---- prompt ------------------------------------------------------------- */

static void print_prompt(void) {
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

    printf("%s@%s:%s$ ", user, host, shown);
    fflush(stdout);
}

/* ---- main loop ---------------------------------------------------------- */

int main(void) {
    char line[MAX_LINE];
    char *args[MAX_ARGS];

    /* A login shell must survive Ctrl-C: ignore SIGINT in the shell itself,
     * and re-enable the default (terminate) in each child before exec, so
     * Ctrl-C interrupts the running command and never the shell. */
    signal(SIGINT, SIG_IGN);

    while (shell_running) {
        print_prompt();

        if (fgets(line, sizeof line, stdin) == NULL) {
            putchar('\n');          /* Ctrl-D / EOF: leave cleanly. */
            break;
        }

        /* Tokenize, exactly as the foundation did. */
        int i = 0;
        args[i] = strtok(line, TOKEN_DELIMITERS);
        while (args[i] != NULL && i < MAX_ARGS - 1) {
            i++;
            args[i] = strtok(NULL, TOKEN_DELIMITERS);
        }
        args[i] = NULL;

        if (args[0] == NULL)
            continue;               /* empty line */

        /* Built-in? Dispatch through the table. */
        int handled = 0;
        for (size_t b = 0; b < builtins_count(); b++) {
            if (strcmp(args[0], builtins[b].name) == 0) {
                last_status = builtins[b].fn(args);
                handled = 1;
                break;
            }
        }
        if (handled)
            continue;

        /* External command. */
        pid_t pid = fork();
        if (pid < 0) {
            perror("ash: fork");
            continue;
        }
        if (pid == 0) {
            signal(SIGINT, SIG_DFL);    /* the command responds to Ctrl-C */
            execvp(args[0], args);
            /* reached only if exec failed */
            if (errno == ENOENT)
                fprintf(stderr, "ash: %s: command not found\n", args[0]);
            else
                perror(args[0]);
            _exit(127);
        }

        int status;
        while (waitpid(pid, &status, 0) < 0) {
            if (errno != EINTR) {       /* a real error, not an interrupt */
                perror("ash: waitpid");
                break;
            }
        }
        last_status = WIFEXITED(status) ? WEXITSTATUS(status)
                                        : 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
    }

    return last_status;
}
