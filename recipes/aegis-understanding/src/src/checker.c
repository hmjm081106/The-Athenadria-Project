/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include <string.h>
#include "checker.h"

/* Checking as you type, with the Aegis compiler itself:
 *
 *     aegis check --brief --stdin FILE.aeg   < the editor's text
 *
 * --stdin: what is checked is what is in the editor, saved or not;
 * FILE.aeg only says where its `with` files are. --brief: a problem comes
 * back as one line, its parts separated by tabs:
 *
 *     problem  FILE  LINE  COLUMN  LENGTH  MESSAGE  EXPLANATION  HINT
 *
 * and a good program as nothing at all. The compiler stops at its first
 * problem, so there is one at a time - the one to fix next. */

#define CHECK_DELAY_MS 500

typedef struct {
    Ide *ide;
    guint generation;
    char *path;
} Check;

static void clear_problem(Ide *ide)
{
    GtkTextIter start, end;
    GtkTextBuffer *b = GTK_TEXT_BUFFER(ide->buffer);
    gtk_text_buffer_get_bounds(b, &start, &end);
    gtk_text_buffer_remove_tag(b, ide->problem_tag, &start, &end);
    ide->has_problem = FALSE;
}

static void show(Ide *ide, const char *css, const char *markup)
{
    gtk_widget_remove_css_class(GTK_WIDGET(ide->status), "aegis-good");
    gtk_widget_remove_css_class(GTK_WIDGET(ide->status), "aegis-problem");
    gtk_widget_remove_css_class(GTK_WIDGET(ide->status), "aegis-quiet");
    gtk_widget_add_css_class(GTK_WIDGET(ide->status), css);
    gtk_label_set_markup(ide->status, markup);
}

/* Underline LEN characters from LINE:COL (both from 1). */
static void underline(Ide *ide, int line, int col, int len)
{
    GtkTextBuffer *b = GTK_TEXT_BUFFER(ide->buffer);
    GtkTextIter start, end;
    int lines = gtk_text_buffer_get_line_count(b);

    if (line < 1 || line > lines)
        return;
    gtk_text_buffer_get_iter_at_line(b, &start, line - 1);
    end = start;
    if (!gtk_text_iter_ends_line(&end))
        gtk_text_iter_forward_to_line_end(&end);
    if (col > 1)
        gtk_text_iter_forward_chars(&start, MIN(col - 1, gtk_text_iter_get_line_offset(&end)));
    end = start;
    if (len < 1)
        len = 1;
    gtk_text_iter_forward_chars(&end, len);
    if (gtk_text_iter_equal(&start, &end) || gtk_text_iter_get_line(&end) != line - 1) {
        /* at the end of the line: mark the last character instead */
        end = start;
        if (!gtk_text_iter_starts_line(&start))
            gtk_text_iter_backward_char(&start);
        else
            gtk_text_iter_forward_to_line_end(&end);
    }
    gtk_text_buffer_apply_tag(b, ide->problem_tag, &start, &end);
}

static gboolean same_file(const char *a, const char *b)
{
    char *ba = g_path_get_basename(a), *bb = g_path_get_basename(b);
    gboolean same = g_strcmp0(a, b) == 0 || g_strcmp0(ba, bb) == 0;
    g_free(ba);
    g_free(bb);
    return same;
}

static void answered(GObject *source, GAsyncResult *result, gpointer data)
{
    Check *c = data;
    Ide *ide = c->ide;
    char *out = NULL, *err = NULL;
    GError *error = NULL;

    if (!g_subprocess_communicate_utf8_finish(G_SUBPROCESS(source), result, &out, &err, &error)) {
        if (!g_error_matches(error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
            show(ide, "aegis-problem", "The compiler could not be asked.");
        g_clear_error(&error);
        goto done;
    }
    if (c->generation != ide->check_generation)
        goto done;                         /* the text changed since */

    clear_problem(ide);
    if (out == NULL || strncmp(out, "problem\t", 8) != 0) {
        if (g_subprocess_get_exit_status(G_SUBPROCESS(source)) == 0)
            show(ide, "aegis-good", "✓  No problems.");
        else
            show(ide, "aegis-problem", "The compiler stopped without saying why.");
        goto done;
    }

    {
        char *nl = strchr(out, '\n');
        char **f;
        if (nl)
            *nl = '\0';
        f = g_strsplit(out, "\t", 8);
        if (g_strv_length(f) >= 6) {
            const char *file = f[1];
            int line = atoi(f[2]), col = atoi(f[3]), len = atoi(f[4]);
            const char *msg = f[5];
            const char *explain = g_strv_length(f) > 6 ? f[6] : "";
            const char *hint = g_strv_length(f) > 7 ? f[7] : "";
            gboolean here = same_file(file, c->path);
            GString *m = g_string_new(NULL);
            char *e;

            if (here && line > 0) {
                underline(ide, line, col, len);
                ide->has_problem = TRUE;
                ide->problem_line = line;
                ide->problem_col = col;
                g_string_append_printf(m, "<b>Line %d:</b> ", line);
            } else if (line > 0) {
                e = g_markup_escape_text(file, -1);
                g_string_append_printf(m, "<b>%s, line %d:</b> ", e, line);
                g_free(e);
            }
            e = g_markup_escape_text(msg, -1);
            g_string_append(m, e);
            g_free(e);
            if (*explain) {
                e = g_markup_escape_text(explain, -1);
                g_string_append_printf(m, "\n<small>%s</small>", e);
                g_free(e);
            }
            if (*hint) {
                e = g_markup_escape_text(hint, -1);
                g_string_append_printf(m, "\n<small><i>%s</i></small>", e);
                g_free(e);
            }
            show(ide, "aegis-problem", m->str);
            g_string_free(m, TRUE);
        }
        g_strfreev(f);
    }

done:
    g_free(out);
    g_free(err);
    g_free(c->path);
    g_free(c);
}

void checker_now(Ide *ide)
{
    char *aegis = ide_compiler();
    GtkTextIter start, end;
    char *text;
    GSubprocessLauncher *launcher;
    GSubprocess *proc;
    GError *error = NULL;
    Check *c;
    char *dir;

    if (ide->check_timer) {
        g_source_remove(ide->check_timer);
        ide->check_timer = 0;
    }
    if (aegis == NULL) {
        show(ide, "aegis-problem", "The Aegis compiler (aegis) is not installed.");
        return;
    }
    if (ide->check_cancel) {
        g_cancellable_cancel(ide->check_cancel);
        g_object_unref(ide->check_cancel);
    }
    ide->check_cancel = g_cancellable_new();

    c = g_new0(Check, 1);
    c->ide = ide;
    c->generation = ++ide->check_generation;
    c->path = ide_source_path(ide);

    launcher = g_subprocess_launcher_new(G_SUBPROCESS_FLAGS_STDIN_PIPE
                                         | G_SUBPROCESS_FLAGS_STDOUT_PIPE
                                         | G_SUBPROCESS_FLAGS_STDERR_PIPE);
    dir = g_path_get_dirname(c->path);
    g_subprocess_launcher_set_cwd(launcher, dir);
    g_free(dir);
    proc = g_subprocess_launcher_spawn(launcher, &error, aegis, "check", "--brief",
                                       "--stdin", c->path, NULL);
    g_object_unref(launcher);
    g_free(aegis);
    if (proc == NULL) {
        show(ide, "aegis-problem", "The compiler could not be started.");
        g_clear_error(&error);
        g_free(c->path);
        g_free(c);
        return;
    }
    gtk_text_buffer_get_bounds(GTK_TEXT_BUFFER(ide->buffer), &start, &end);
    text = gtk_text_buffer_get_text(GTK_TEXT_BUFFER(ide->buffer), &start, &end, FALSE);
    g_subprocess_communicate_utf8_async(proc, text, ide->check_cancel, answered, c);
    g_free(text);
    g_object_unref(proc);
}

static gboolean check_later(gpointer data)
{
    Ide *ide = data;
    ide->check_timer = 0;
    checker_now(ide);
    return G_SOURCE_REMOVE;
}

static void changed(GtkTextBuffer *buffer, gpointer data)
{
    Ide *ide = data;
    (void) buffer;
    ide->check_generation++;               /* an answer on the way is stale */
    if (ide->check_timer)
        g_source_remove(ide->check_timer);
    ide->check_timer = g_timeout_add(CHECK_DELAY_MS, check_later, ide);
    show(ide, "aegis-quiet", "Checking…");
}

static void clicked(GtkGestureClick *g, int n, double x, double y, gpointer data)
{
    (void) g; (void) n; (void) x; (void) y;
    checker_goto(data);
}

void checker_goto(Ide *ide)
{
    GtkTextIter at;
    GtkTextBuffer *b = GTK_TEXT_BUFFER(ide->buffer);

    if (!ide->has_problem)
        return;
    gtk_text_buffer_get_iter_at_line_offset(b, &at, ide->problem_line - 1, 0);
    if (ide->problem_col > 1 && !gtk_text_iter_ends_line(&at)) {
        GtkTextIter end = at;
        gtk_text_iter_forward_to_line_end(&end);
        gtk_text_iter_forward_chars(&at, MIN(ide->problem_col - 1,
                                             gtk_text_iter_get_line_offset(&end)));
    }
    gtk_text_buffer_place_cursor(b, &at);
    gtk_text_view_scroll_to_iter(GTK_TEXT_VIEW(ide->view), &at, 0.2, FALSE, 0, 0.3);
    gtk_widget_grab_focus(GTK_WIDGET(ide->view));
}

void checker_attach(Ide *ide)
{
    GtkGesture *click = gtk_gesture_click_new();

    ide->problem_tag = gtk_text_buffer_create_tag(GTK_TEXT_BUFFER(ide->buffer), "aegis-problem",
                                                  "underline", PANGO_UNDERLINE_ERROR,
                                                  "underline-rgba", &(GdkRGBA){0.85, 0.1, 0.1, 1},
                                                  NULL);
    g_signal_connect(ide->buffer, "changed", G_CALLBACK(changed), ide);
    g_signal_connect(click, "released", G_CALLBACK(clicked), ide);
    gtk_widget_add_controller(GTK_WIDGET(ide->status), GTK_EVENT_CONTROLLER(click));
    gtk_widget_set_tooltip_text(GTK_WIDGET(ide->status), "Click to go to the problem");
}
