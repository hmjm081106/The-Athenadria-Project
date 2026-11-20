#ifndef CHECKER_H
#define CHECKER_H

#include "ide.h"

/* Check the program as it is typed: half a second after the typing stops,
 * the text goes to `aegis check --brief --stdin`, and its answer is shown
 * under the editor (and underlined in it). */
void checker_attach(Ide *ide);
void checker_now(Ide *ide);       /* check straight away */
void checker_goto(Ide *ide);      /* put the cursor on the problem */

#endif
