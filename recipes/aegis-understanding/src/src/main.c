/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include <string.h>
#include <gtk/gtk.h>
#include "editor.h"
#include "ide.h"
#include "checker.h"
#include "runner.h"

/* Aegis Understand */

#ifndef AU_DATADIR
#define AU_DATADIR "/usr/local/share/aegis-understanding"
#endif

const char *ide_data_dir(void)
{
    static char *dir;
    if (dir == NULL) {
        /* run from the source tree: its data/ folder; installed: AU_DATADIR */
        char *exe = g_file_read_link("/proc/self/exe", NULL);
        char *here = exe ? g_path_get_dirname(exe) : g_strdup(".");
        char *local = g_build_filename(here, "data", NULL);
        char *lang = g_build_filename(local, "aegis.lang", NULL);
        dir = g_file_test(lang, G_FILE_TEST_EXISTS) ? g_strdup(local) : g_strdup(AU_DATADIR);
        g_free(lang);
        g_free(local);
        g_free(here);
        g_free(exe);
    }
    return dir;
}

char *ide_compiler(void)
{
    const char *env = g_getenv("AEGIS");
    char *found;
    if (env && *env)
        return g_strdup(env);
    found = g_find_program_in_path("aegis");
    if (found)
        return found;
    /* where the aegis package puts it, even if PATH does not say so */
    if (g_file_test("/usr/local/bin/aegis", G_FILE_TEST_IS_EXECUTABLE))
        return g_strdup("/usr/local/bin/aegis");
    if (g_file_test("/usr/bin/aegis", G_FILE_TEST_IS_EXECUTABLE))
        return g_strdup("/usr/bin/aegis");
    return NULL;
}

char *ide_source_path(Ide *ide)
{
    if (ide->file)
        return g_file_get_path(ide->file);
    {
        char *cwd = g_get_current_dir();
        char *p = g_build_filename(cwd, "untitled.aeg", NULL);
        g_free(cwd);
        return p;
    }
}

void ide_update_title(Ide *ide)
{
    char *name = ide->file ? g_file_get_basename(ide->file) : g_strdup("untitled.aeg");
    gboolean dirty = gtk_text_buffer_get_modified(GTK_TEXT_BUFFER(ide->buffer));
    char *title = g_strdup_printf("%s%s — Aegis Understanding", dirty ? "• " : "", name);
    gtk_window_set_title(ide->window, title);
    g_free(title);
    g_free(name);
}

/* --- files -------------------------------------------------------------- */

static void load(Ide *ide, GFile *file)
{
    char *text = NULL;
    gsize len = 0;
    GError *error = NULL;

    if (!g_file_load_contents(file, NULL, &text, &len, NULL, &error)) {
        GtkAlertDialog *a = gtk_alert_dialog_new("Cannot open the file");
        gtk_alert_dialog_set_detail(a, error->message);
        gtk_alert_dialog_show(a, ide->window);
        g_object_unref(a);
        g_clear_error(&error);
        return;
    }
    gtk_text_buffer_begin_irreversible_action(GTK_TEXT_BUFFER(ide->buffer));
    gtk_text_buffer_set_text(GTK_TEXT_BUFFER(ide->buffer), text, (int) len);
    gtk_text_buffer_end_irreversible_action(GTK_TEXT_BUFFER(ide->buffer));
    {
        GtkTextIter start;
        gtk_text_buffer_get_start_iter(GTK_TEXT_BUFFER(ide->buffer), &start);
        gtk_text_buffer_place_cursor(GTK_TEXT_BUFFER(ide->buffer), &start);
    }
    g_free(text);
    g_set_object(&ide->file, file);
    gtk_text_buffer_set_modified(GTK_TEXT_BUFFER(ide->buffer), FALSE);
    ide_update_title(ide);
    checker_now(ide);
}

static gboolean write_to(Ide *ide, GFile *file)
{
    GtkTextIter start, end;
    char *text;
    GError *error = NULL;
    gboolean ok;

    gtk_text_buffer_get_bounds(GTK_TEXT_BUFFER(ide->buffer), &start, &end);
    text = gtk_text_buffer_get_text(GTK_TEXT_BUFFER(ide->buffer), &start, &end, FALSE);
    ok = g_file_replace_contents(file, text, strlen(text), NULL, FALSE,
                                 G_FILE_CREATE_NONE, NULL, NULL, &error);
    g_free(text);
    if (!ok) {
        GtkAlertDialog *a = gtk_alert_dialog_new("Cannot save the file");
        gtk_alert_dialog_set_detail(a, error->message);
        gtk_alert_dialog_show(a, ide->window);
        g_object_unref(a);
        g_clear_error(&error);
        return FALSE;
    }
    g_set_object(&ide->file, file);
    gtk_text_buffer_set_modified(GTK_TEXT_BUFFER(ide->buffer), FALSE);
    ide_update_title(ide);
    return TRUE;
}

static GtkFileDialog *aeg_dialog(const char *title)
{
    GtkFileDialog *d = gtk_file_dialog_new();
    GtkFileFilter *f = gtk_file_filter_new();
    GListStore *filters = g_list_store_new(GTK_TYPE_FILE_FILTER);
    gtk_file_dialog_set_title(d, title);
    gtk_file_filter_set_name(f, "Aegis programs (*.aeg)");
    gtk_file_filter_add_pattern(f, "*.aeg");
    g_list_store_append(filters, f);
    gtk_file_dialog_set_filters(d, G_LIST_MODEL(filters));
    g_object_unref(filters);
    g_object_unref(f);
    return d;
}

static void saved_as(GObject *source, GAsyncResult *result, gpointer data)
{
    Ide *ide = data;
    GFile *file = gtk_file_dialog_save_finish(GTK_FILE_DIALOG(source), result, NULL);
    if (file == NULL) {
        ide->close_when_saved = FALSE;
        return;
    }
    if (write_to(ide, file)) {
        checker_now(ide);
        if (ide->close_when_saved)
            gtk_window_destroy(ide->window);
    }
    g_object_unref(file);
}

static void save_as(Ide *ide)
{
    GtkFileDialog *d = aeg_dialog("Save the program as");
    gtk_file_dialog_set_initial_name(d, ide->file ? NULL : "untitled.aeg");
    gtk_file_dialog_save(d, ide->window, NULL, saved_as, ide);
    g_object_unref(d);
}

gboolean ide_save(Ide *ide)
{
    if (ide->file == NULL) {
        save_as(ide);
        return FALSE;
    }
    return write_to(ide, ide->file);
}

static void opened(GObject *source, GAsyncResult *result, gpointer data)
{
    GFile *file = gtk_file_dialog_open_finish(GTK_FILE_DIALOG(source), result, NULL);
    if (file) {
        load(data, file);
        g_object_unref(file);
    }
}

/* --- actions ------------------------------------------------------------ */

static void act_open(GSimpleAction *a, GVariant *p, gpointer data)
{
    GtkFileDialog *d = aeg_dialog("Open an Aegis program");
    (void) a; (void) p;
    gtk_file_dialog_open(d, ((Ide *) data)->window, NULL, opened, data);
    g_object_unref(d);
}

static void act_new(GSimpleAction *a, GVariant *p, gpointer data)
{
    GApplication *app = G_APPLICATION(gtk_window_get_application(((Ide *) data)->window));
    (void) a; (void) p;
    g_application_activate(app);
}

static void act_save(GSimpleAction *a, GVariant *p, gpointer data)
{
    Ide *ide = data;
    (void) a; (void) p;
    if (ide_save(ide))
        checker_now(ide);
}

static void act_save_as(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    save_as(data);
}

static void act_check(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    checker_now(data);
}

static void act_problem(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    checker_goto(data);
}

static void act_build(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    runner_build(data, FALSE);
}

static void act_run(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    runner_build(data, TRUE);
}

static void act_night(GSimpleAction *a, GVariant *p, gpointer data)
{
    Ide *ide = data;
    (void) p;
    ide->night = !ide->night;
    g_simple_action_set_state(a, g_variant_new_boolean(ide->night));
    editor_set_night(ide->editor, ide->night);
}

static void act_close(GSimpleAction *a, GVariant *p, gpointer data)
{
    (void) a; (void) p;
    gtk_window_close(((Ide *) data)->window);
}

/* --- closing with unsaved work ------------------------------------------- */

static void close_answered(GObject *source, GAsyncResult *result, gpointer data)
{
    Ide *ide = data;
    int choice = gtk_alert_dialog_choose_finish(GTK_ALERT_DIALOG(source), result, NULL);
    if (choice == 1) {                         /* Close without saving */
        gtk_text_buffer_set_modified(GTK_TEXT_BUFFER(ide->buffer), FALSE);
        gtk_window_destroy(ide->window);
    } else if (choice == 2) {                  /* Save */
        ide->close_when_saved = TRUE;
        if (ide_save(ide))
            gtk_window_destroy(ide->window);
    }
}

static gboolean close_request(GtkWindow *w, gpointer data)
{
    Ide *ide = data;
    GtkAlertDialog *a;
    (void) w;
    if (!gtk_text_buffer_get_modified(GTK_TEXT_BUFFER(ide->buffer)))
        return FALSE;
    a = gtk_alert_dialog_new("Save the changes before closing?");
    gtk_alert_dialog_set_detail(a, "What has not been saved will be lost.");
    gtk_alert_dialog_set_buttons(a, (const char *[]) {"Cancel", "Close without saving", "Save", NULL});
    gtk_alert_dialog_set_cancel_button(a, 0);
    gtk_alert_dialog_set_default_button(a, 2);
    gtk_alert_dialog_choose(a, ide->window, NULL, close_answered, ide);
    g_object_unref(a);
    return TRUE;
}

static void destroyed(GtkWidget *w, gpointer data)
{
    Ide *ide = data;
    (void) w;
    if (ide->check_timer)
        g_source_remove(ide->check_timer);
    if (ide->check_cancel) {
        g_cancellable_cancel(ide->check_cancel);
        g_object_unref(ide->check_cancel);
    }
    g_clear_object(&ide->file);
    g_free(ide);
}

static void modified_changed(GtkTextBuffer *b, gpointer data)
{
    (void) b;
    ide_update_title(data);
}

/* --- the window ---------------------------------------------------------- */

static const char *CSS =
    ".aegis-status { padding: 6px 10px; border-top: 1px solid alpha(currentColor, 0.15); }\n"
    ".aegis-good { color: #1f5e5b; }\n"
    ".aegis-problem { color: #a12a2a; }\n"
    ".aegis-quiet { opacity: 0.6; }\n";

static GtkWidget *button(const char *icon, const char *label, const char *action, const char *tip)
{
    GtkWidget *b = gtk_button_new();
    GtkWidget *box = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 6);
    if (icon)
        gtk_box_append(GTK_BOX(box), gtk_image_new_from_icon_name(icon));
    if (label)
        gtk_box_append(GTK_BOX(box), gtk_label_new(label));
    gtk_button_set_child(GTK_BUTTON(b), box);
    gtk_actionable_set_action_name(GTK_ACTIONABLE(b), action);
    gtk_widget_set_tooltip_text(b, tip);
    return b;
}

static Ide *new_window(GtkApplication *app)
{
    Ide *ide = g_new0(Ide, 1);
    GtkWidget *window, *box, *header, *paned, *night;
    static const GActionEntry actions[] = {
        {"open", act_open, NULL, NULL, NULL, {0}},
        {"new", act_new, NULL, NULL, NULL, {0}},
        {"save", act_save, NULL, NULL, NULL, {0}},
        {"save-as", act_save_as, NULL, NULL, NULL, {0}},
        {"check", act_check, NULL, NULL, NULL, {0}},
        {"problem", act_problem, NULL, NULL, NULL, {0}},
        {"build", act_build, NULL, NULL, NULL, {0}},
        {"run", act_run, NULL, NULL, NULL, {0}},
        {"night", act_night, NULL, "false", NULL, {0}},
        {"close", act_close, NULL, NULL, NULL, {0}},
    };

    window = gtk_application_window_new(app);
    ide->window = GTK_WINDOW(window);
    gtk_window_set_title(GTK_WINDOW(window), "Aegis Understanding");
    gtk_window_set_default_size(GTK_WINDOW(window), 1000, 700);
    g_action_map_add_action_entries(G_ACTION_MAP(window), actions, G_N_ELEMENTS(actions), ide);

    header = gtk_header_bar_new();
    gtk_header_bar_pack_start(GTK_HEADER_BAR(header),
        button("document-open-symbolic", "Open", "win.open", "Open a program (Ctrl+O)"));
    gtk_header_bar_pack_start(GTK_HEADER_BAR(header),
        button("document-save-symbolic", "Save", "win.save", "Save (Ctrl+S)"));
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header),
        button("media-playback-start-symbolic", "Run", "win.run", "Build and run (F5)"));
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header),
        button("system-run-symbolic", "Build", "win.build", "Build (F7)"));
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header),
        button("emblem-ok-symbolic", "Check", "win.check", "Check now (F8)"));
    night = gtk_toggle_button_new();
    gtk_button_set_icon_name(GTK_BUTTON(night), "weather-clear-night-symbolic");
    gtk_actionable_set_action_name(GTK_ACTIONABLE(night), "win.night");
    gtk_widget_set_tooltip_text(night, "Night colours");
    gtk_header_bar_pack_end(GTK_HEADER_BAR(header), night);
    gtk_window_set_titlebar(GTK_WINDOW(window), header);

    box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0);

    ide->editor = create_editor();
    ide->view = editor_view(ide->editor);
    ide->buffer = GTK_SOURCE_BUFFER(gtk_text_view_get_buffer(GTK_TEXT_VIEW(ide->view)));

    ide->status = GTK_LABEL(gtk_label_new("Type a program, or open one."));
    gtk_label_set_xalign(ide->status, 0);
    gtk_label_set_wrap(ide->status, TRUE);
    gtk_widget_add_css_class(GTK_WIDGET(ide->status), "aegis-status");
    gtk_widget_add_css_class(GTK_WIDGET(ide->status), "aegis-quiet");

    {
        GtkWidget *top = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0);
        gtk_box_append(GTK_BOX(top), ide->editor);
        gtk_box_append(GTK_BOX(top), GTK_WIDGET(ide->status));
        paned = gtk_paned_new(GTK_ORIENTATION_VERTICAL);
        gtk_paned_set_start_child(GTK_PANED(paned), top);
        gtk_paned_set_end_child(GTK_PANED(paned), runner_create(ide));
        gtk_paned_set_resize_end_child(GTK_PANED(paned), FALSE);
        gtk_paned_set_shrink_end_child(GTK_PANED(paned), FALSE);
        gtk_paned_set_position(GTK_PANED(paned), 500);
        gtk_widget_set_vexpand(paned, TRUE);
        ide->paned = paned;
    }
    gtk_box_append(GTK_BOX(box), ide->paned);
    gtk_window_set_child(GTK_WINDOW(window), box);

    checker_attach(ide);
    g_signal_connect(ide->buffer, "modified-changed", G_CALLBACK(modified_changed), ide);
    g_signal_connect(window, "close-request", G_CALLBACK(close_request), ide);
    g_signal_connect(window, "destroy", G_CALLBACK(destroyed), ide);
    ide_update_title(ide);
    gtk_window_present(GTK_WINDOW(window));
    gtk_widget_grab_focus(GTK_WIDGET(ide->view));
    return ide;
}

static void activate(GtkApplication *app, gpointer user_data)
{
    (void) user_data;
    new_window(app);
}

static gboolean run_at_start;     /* aegis-understand --run FILE.aeg */

static gboolean run_soon(gpointer data)
{
    runner_build(data, TRUE);
    return G_SOURCE_REMOVE;
}

static void open_files(GApplication *app, GFile **files, int n, const char *hint, gpointer data)
{
    (void) hint; (void) data;
    for (int i = 0; i < n; i++) {
        Ide *ide = new_window(GTK_APPLICATION(app));
        if (g_file_query_exists(files[i], NULL)) {
            load(ide, files[i]);
            if (run_at_start)
                g_timeout_add(300, run_soon, ide);
        } else {
            g_set_object(&ide->file, files[i]);    /* a new file of that name */
            ide_update_title(ide);
        }
    }
}

static int local_options(GApplication *app, GVariantDict *options, gpointer data)
{
    (void) app; (void) data;
    run_at_start = g_variant_dict_contains(options, "run");
    return -1;                                  /* carry on */
}

static void startup(GApplication *app, gpointer data)
{
    GtkCssProvider *css = gtk_css_provider_new();
    struct { const char *action; const char *keys[3]; } keys[] = {
        {"win.open", {"<Control>o", NULL}},
        {"win.new", {"<Control>n", NULL}},
        {"win.save", {"<Control>s", NULL}},
        {"win.save-as", {"<Control><Shift>s", NULL}},
        {"win.check", {"F8", NULL}},
        {"win.problem", {"<Control>e", NULL}},
        {"win.build", {"F7", "<Control>b", NULL}},
        {"win.run", {"F5", "<Control>r", NULL}},
        {"win.close", {"<Control>w", "<Control>q", NULL}},
    };
    (void) data;
    gtk_source_init();
    for (gsize i = 0; i < G_N_ELEMENTS(keys); i++)
        gtk_application_set_accels_for_action(GTK_APPLICATION(app), keys[i].action, keys[i].keys);
    gtk_css_provider_load_from_string(css, CSS);
    gtk_style_context_add_provider_for_display(gdk_display_get_default(), GTK_STYLE_PROVIDER(css),
                                               GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(css);
}

int main(int argc, char **argv)
{
    GtkApplication *app;
    int status;

    app = gtk_application_new(
        "org.athenadria.aegisunderstand",
        G_APPLICATION_HANDLES_OPEN | G_APPLICATION_NON_UNIQUE
    );

    g_application_add_main_option(G_APPLICATION(app), "run", 'r', G_OPTION_FLAG_NONE,
                                  G_OPTION_ARG_NONE, "Build and run the file once it is open", NULL);
    g_signal_connect(app, "handle-local-options", G_CALLBACK(local_options), NULL);
    g_signal_connect(app, "startup", G_CALLBACK(startup), NULL);
    g_signal_connect(app, "activate", G_CALLBACK(activate), NULL);
    g_signal_connect(app, "open", G_CALLBACK(open_files), NULL);

    status = g_application_run(G_APPLICATION(app), argc, argv);

    g_object_unref(app);
    return status;
}
