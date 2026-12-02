/*
 * parse.h -- the ash parser (roadmap stages 5-6): tokens in, a command tree out.
 *
 * The grammar (POSIX XCU 2.10, the parts ash runs so far):
 *
 *   complete_command := list (ends at a newline or the end of input)
 *   list       := and_or ( (';' | '&') and_or )* [';' | '&']
 *   and_or     := pipeline ( ('&&' | '||') newline* pipeline )*
 *   pipeline   := ['!'] command ( '|' newline* command )*
 *   command    := simple | compound redirect* | funcdef
 *   funcdef    := name '(' ')' newline* compound redirect*
 *               | 'function' name ['(' ')'] newline* compound redirect*
 *   compound   := '{' list '}' | '(' list ')'
 *               | if list then list (elif list then list)* [else list] fi
 *               | while list do list done | until list do list done
 *               | for name [in word*] do list done
 *               | case word in ( ['('] pattern ('|' pattern)* ')' list ';;' )* esac
 *   simple     := ( word | redirect )+
 *   redirect   := [IO_NUMBER] ('<' | '>' | '>>' | '<>' | '>|' | '<&' | '>&'
 *                               | '<<' | '<<-') word
 *
 * Inside compound commands, newlines separate commands like ';'. Reserved
 * words (if then else elif fi do done case esac while until for { } ! in
 * function)
 * are only reserved where a command could start (and `in` after for/case),
 * so `echo if` still prints "if".
 *
 * Words stay raw; expansion happens when a command runs (expand.c).
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_PARSE_H
#define ASH_PARSE_H

#include <stddef.h>
#include "lex.h"

/* One redirection: `2>err` is { 2, T_GREAT, "err" }. */
struct redir {
    int fd;
    enum tok_kind op;
    char *target;                       /* raw word (a here-document's delimiter) */
    char *body;                         /* here-document body, else NULL */
    int body_quoted;                    /* delimiter was quoted: body taken literally */
};

enum node_kind {
    N_SIMPLE,       /* words + redirs */
    N_PIPELINE,     /* kids = members, bang */
    N_AND_OR,       /* kids = pipelines; ops[i] joins kids[i-1] and kids[i] */
    N_LIST,         /* kids = and_ors; ops[i] = 1 if kids[i] runs in the background */
    N_GROUP,        /* { body; } */
    N_SUBSHELL,     /* ( body ) */
    N_IF,           /* if cond; then body; else alt (an N_IF for elif, or a list) */
    N_WHILE,        /* while cond; do body; done */
    N_UNTIL,        /* until cond; do body; done */
    N_FOR,          /* for name in words; do body; done */
    N_CASE,         /* case words[0] in items esac */
    N_FUNCDEF,      /* name() body */
};

struct case_item {
    char **patterns;                    /* raw words */
    size_t npat;
    struct node *body;                  /* NULL for an empty `a) ;;` */
};

struct node {
    enum node_kind kind;
    struct redir *redirs;               /* on a simple command, or after a compound one */
    size_t nredir;
    char **words;                       /* SIMPLE words, FOR list, CASE subject */
    size_t nwords;
    struct node **kids;
    size_t nkids;
    int *ops;
    struct node *cond, *body, *alt;
    char *name;                         /* FOR variable, FUNCDEF name */
    int bang;                           /* PIPELINE: leading ! */
    int has_in;                         /* FOR: an `in` list was given (else "$@") */
    struct case_item *items;
    size_t nitems;
};

enum parse_status {
    PARSE_OK,
    PARSE_ERROR,        /* a syntax error; the message has been printed */
    PARSE_INCOMPLETE,   /* the input ended inside a command: more lines needed */
};

/* Parse one complete command starting at *pos (which must not be on a
 * newline or the end). On PARSE_OK, *out is the tree and *pos is just past
 * the newline that ended it. quiet: print nothing (used to ask "is this
 * line finished?" before running it). */
enum parse_status parse_complete_command(const struct token *t, size_t *pos,
                                         struct node **out, int quiet);

/* The exit status a PARSE_ERROR should give: 2, except where bash uses 1
 * (`for 1x in ...`: not a valid identifier). */
extern int parse_error_status;

void node_free(struct node *n);

/* A deep copy, so a function body outlives the command line that defined
 * it. */
struct node *node_copy(const struct node *n);

#endif
