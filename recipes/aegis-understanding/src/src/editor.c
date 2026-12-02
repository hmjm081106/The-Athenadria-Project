/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include <gtk/gtk.h>
#include <gtksourceview/gtksource.h>
#include "editor.h"
#include "ide.h"

GtkWidget *create_editor(void)
{
    GtkWidget *editor;
    GtkWidget *scroll;
    GtkSourceBuffer *buffer;
    GtkSourceLanguageManager *languages;
    GtkSourceLanguage *aegis;

    /* Aegis's colours: aegis.lang, beside the program or installed */
    languages = gtk_source_language_manager_get_default();
    {
        const char * const *old = gtk_source_language_manager_get_search_path(languages);
        GPtrArray *paths = g_ptr_array_new();
        g_ptr_array_add(paths, (gpointer) ide_data_dir());
        for (int i = 0; old && old[i]; i++)
            g_ptr_array_add(paths, (gpointer) old[i]);
        g_ptr_array_add(paths, NULL);
        gtk_source_language_manager_set_search_path(languages, (const char * const *) paths->pdata);
        g_ptr_array_free(paths, TRUE);
    }
    gtk_source_style_scheme_manager_prepend_search_path(
        gtk_source_style_scheme_manager_get_default(), ide_data_dir());

    aegis = gtk_source_language_manager_get_language(languages, "aegis");
    buffer = gtk_source_buffer_new_with_language(aegis);
    gtk_source_buffer_set_highlight_matching_brackets(buffer, TRUE);

    editor = gtk_source_view_new_with_buffer(buffer);
    g_object_unref(buffer);

    gtk_text_view_set_monospace(GTK_TEXT_VIEW(editor), TRUE);
    gtk_text_view_set_wrap_mode(GTK_TEXT_VIEW(editor), GTK_WRAP_NONE);
    gtk_widget_set_hexpand(editor, TRUE);
    gtk_widget_set_vexpand(editor, TRUE);

    /* Aegis is indented three spaces at a time, with spaces */
    gtk_source_view_set_show_line_numbers(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_highlight_current_line(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_auto_indent(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_indent_on_tab(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_insert_spaces_instead_of_tabs(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_tab_width(GTK_SOURCE_VIEW(editor), 3);
    gtk_source_view_set_indent_width(GTK_SOURCE_VIEW(editor), 3);
    gtk_source_view_set_smart_backspace(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_source_view_set_right_margin_position(GTK_SOURCE_VIEW(editor), 100);
    gtk_source_view_set_show_right_margin(GTK_SOURCE_VIEW(editor), TRUE);
    gtk_text_view_set_left_margin(GTK_TEXT_VIEW(editor), 6);

    scroll = gtk_scrolled_window_new();
    gtk_scrolled_window_set_child(GTK_SCROLLED_WINDOW(scroll), editor);
    gtk_widget_set_hexpand(scroll, TRUE);
    gtk_widget_set_vexpand(scroll, TRUE);
    g_object_set_data(G_OBJECT(scroll), "aegis-view", editor);

    editor_set_night(scroll, FALSE);
    return scroll;
}

GtkSourceView *editor_view(GtkWidget *editor)
{
    return GTK_SOURCE_VIEW(g_object_get_data(G_OBJECT(editor), "aegis-view"));
}

void editor_set_night(GtkWidget *editor, gboolean night)
{
    GtkSourceStyleScheme *scheme = gtk_source_style_scheme_manager_get_scheme(
        gtk_source_style_scheme_manager_get_default(),
        night ? "athenadria-night" : "athenadria-day");
    GtkTextBuffer *buffer = gtk_text_view_get_buffer(GTK_TEXT_VIEW(editor_view(editor)));
    if (scheme)
        gtk_source_buffer_set_style_scheme(GTK_SOURCE_BUFFER(buffer), scheme);
}
