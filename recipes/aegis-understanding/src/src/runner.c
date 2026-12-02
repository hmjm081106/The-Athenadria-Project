/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include <signal.h>
#include <sys/wait.h>
#include <string.h>
#include <vte/vte.h>
#include "runner.h"

/* Build and Run happen in a real terminal (VTE), under the editor, so a
 * program that asks for input can be answered there. They run through the
 * Aegis compiler itself:
 *
 *     aegis build FILE.aeg && ./FILE                         (Run)
 *     aegis build --library libFILE.so.1 FILE.aeg            (a library)
 */

static void say(Ide *ide, const char *text)
{
    vte_terminal_feed(VTE_TERMINAL(ide->terminal), text, -1);
}

static void child_exited(VteTerminal *t, int status, gpointer data)
{
    Ide *ide = data;
    char line[160];
    (void) t;
    ide->child = 0;
    if (WIFEXITED(status))
        g_snprintf(line, sizeof line, "\r\n\x1b[2m── finished: %s (exit %d) ──\x1b[0m\r\n",
                   WEXITSTATUS(status) == 0 ? "ok" : "failed", WEXITSTATUS(status));
    else
        g_snprintf(line, sizeof line, "\r\n\x1b[2m── stopped ──\x1b[0m\r\n");
    say(ide, line);
}

static void spawned(VteTerminal *t, GPid pid, GError *error, gpointer data)
{
    Ide *ide = data;
    (void) t;
    if (error) {
        char *m = g_strdup_printf("could not start: %s\r\n", error->message);
        say(ide, m);
        g_free(m);
        return;
    }
    ide->child = pid;
}

/* Does the program have export lines (so it is a shared library)? */
static gboolean has_exports(Ide *ide)
{
    GtkTextIter start, end;
    char *text, **lines;
    gboolean found = FALSE;

    gtk_text_buffer_get_bounds(GTK_TEXT_BUFFER(ide->buffer), &start, &end);
    text = gtk_text_buffer_get_text(GTK_TEXT_BUFFER(ide->buffer), &start, &end, FALSE);
    lines = g_strsplit(text, "\n", -1);
    for (int i = 0; lines[i] && !found; i++)
        found = g_ascii_strncasecmp(g_strchug(lines[i]), "export ", 7) == 0;
    g_strfreev(lines);
    g_free(text);
    return found;
}

void runner_build(Ide *ide, gboolean run)
{
    char *aegis, *path, *dir, *base, *stem, *cmd, *q_aegis, *q_base, *q_stem, *banner;
    char *argv[] = {"/bin/sh", "-c", NULL, NULL};
    gboolean library;

    if (!ide_save(ide))
        return;                        /* never saved: Save As runs first */
    aegis = ide_compiler();
    if (aegis == NULL) {
        say(ide, "The Aegis compiler (aegis) is not installed.\r\n");
        return;
    }
    if (ide->child > 0)
        kill(ide->child, SIGKILL);     /* one thing at a time */

    path = g_file_get_path(ide->file);
    dir = g_path_get_dirname(path);
    base = g_path_get_basename(path);
    stem = g_strndup(base, strlen(base) > 4 ? strlen(base) - 4 : strlen(base));
    q_aegis = g_shell_quote(aegis);
    q_base = g_shell_quote(base);
    q_stem = g_shell_quote(stem);
    library = has_exports(ide);

    if (library) {
        char *lib = g_strdup_printf("lib%s.so.1", stem);
        char *q_lib = g_shell_quote(lib);
        cmd = g_strdup_printf("%s build --library %s %s && echo 'made %s'",
                              q_aegis, q_lib, q_base, lib);
        banner = g_strdup_printf("\x1b[1m── building the library %s ──\x1b[0m\r\n", lib);
        g_free(lib);
        g_free(q_lib);
    } else if (run) {
        cmd = g_strdup_printf("%s build %s && ./%s", q_aegis, q_base, q_stem);
        banner = g_strdup_printf("\x1b[1m── building and running %s ──\x1b[0m\r\n", base);
    } else {
        cmd = g_strdup_printf("%s build %s && echo 'made %s'", q_aegis, q_base, stem);
        banner = g_strdup_printf("\x1b[1m── building %s ──\x1b[0m\r\n", base);
    }

    vte_terminal_reset(VTE_TERMINAL(ide->terminal), TRUE, TRUE);
    say(ide, banner);
    argv[2] = cmd;
    vte_terminal_spawn_async(VTE_TERMINAL(ide->terminal), VTE_PTY_DEFAULT, dir, argv, NULL,
                             G_SPAWN_DEFAULT, NULL, NULL, NULL, -1, NULL, spawned, ide);
    gtk_widget_grab_focus(ide->terminal);

    g_free(banner);
    g_free(cmd);
    g_free(q_aegis);
    g_free(q_base);
    g_free(q_stem);
    g_free(stem);
    g_free(base);
    g_free(dir);
    g_free(path);
    g_free(aegis);
}

/* A clean start: VTE may have written a note of its own (a VTE built
 * without GnuTLS warns about its scrollback file) - clear it, then say
 * what the panel is for. */
static gboolean greet_now(gpointer data)
{
    Ide *ide = data;
    if (ide->child == 0) {                   /* (not if a run already began) */
        vte_terminal_reset(VTE_TERMINAL(ide->terminal), TRUE, TRUE);
        vte_terminal_feed(VTE_TERMINAL(ide->terminal),
            "\x1b[2mBuild (F7) and Run (F5) happen here.\x1b[0m\r\n", -1);
    }
    return G_SOURCE_REMOVE;
}

static void greet(GtkWidget *t, gpointer data)
{
    (void) t;
    g_timeout_add(150, greet_now, data);
}

GtkWidget *runner_create(Ide *ide)
{
    GtkWidget *t = vte_terminal_new();
    vte_terminal_set_scrollback_lines(VTE_TERMINAL(t), 5000);
    vte_terminal_set_font_scale(VTE_TERMINAL(t), 0.95);
    gtk_widget_set_size_request(t, -1, 120);
    g_signal_connect(t, "child-exited", G_CALLBACK(child_exited), ide);
    g_signal_connect(t, "map", G_CALLBACK(greet), ide);
    ide->terminal = t;
    return t;
}
