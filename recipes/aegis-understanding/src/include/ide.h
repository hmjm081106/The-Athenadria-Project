#ifndef IDE_H
#define IDE_H

#include <gtk/gtk.h>
#include <gtksourceview/gtksource.h>

/* One Aegis Understanding window: the file being edited, the editor, the
 * line under it that says what the compiler thinks, and the terminal. */
typedef struct {
    GtkWindow *window;
    GtkWidget *editor;            /* create_editor()'s scrolled window */
    GtkSourceView *view;
    GtkSourceBuffer *buffer;
    GFile *file;                  /* NULL: not saved yet */
    GtkLabel *status;             /* what `aegis check` said */
    GtkWidget *terminal;          /* Build and Run happen here */
    GtkWidget *paned;
    GtkTextTag *problem_tag;      /* the red underline */

    guint check_timer;            /* waiting for typing to pause */
    guint check_generation;       /* answers for older text are dropped */
    GCancellable *check_cancel;
    gboolean has_problem;         /* in this file, at problem_line/col */
    int problem_line, problem_col;

    gboolean night;
    GPid child;                   /* the build or program running, or 0 */
    gboolean close_when_saved;
} Ide;

/* Where aegis.lang and the colour schemes are. */
const char *ide_data_dir(void);
/* The aegis compiler to use ($AEGIS, else aegis on PATH). NULL if none. */
char *ide_compiler(void);
/* The file's name as the compiler should be told it ("untitled.aeg" in the
 * current folder for a buffer never saved). Free it. */
char *ide_source_path(Ide *ide);
void ide_update_title(Ide *ide);
gboolean ide_save(Ide *ide);      /* FALSE: not saved (no name yet, or an error) */

#endif
