#ifndef RUNNER_H
#define RUNNER_H

#include "ide.h"

/* The terminal under the editor, where Build and Run happen. */
GtkWidget *runner_create(Ide *ide);

/* Build the file (saving it first); with run, then run the program. A file
 * with export lines is built as a shared library, lib<name>.so.1. */
void runner_build(Ide *ide, gboolean run);

#endif
