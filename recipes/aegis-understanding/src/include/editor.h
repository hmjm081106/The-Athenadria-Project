#ifndef EDITOR_H
#define EDITOR_H

#include <gtk/gtk.h>
#include <gtksourceview/gtksource.h>

/* The editor: a source view for Aegis (colours, line numbers, Aegis's
 * three-space indentation) in a scrolled window. */
GtkWidget *create_editor(void);

/* The source view inside an editor made by create_editor(). */
GtkSourceView *editor_view(GtkWidget *editor);

/* Day (lapis on parchment) or night (gold on lapis) colours. */
void editor_set_night(GtkWidget *editor, gboolean night);

#endif
