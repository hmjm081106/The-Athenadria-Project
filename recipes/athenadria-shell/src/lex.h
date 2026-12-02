/*
 * lex.h -- the ash lexer (roadmap stage 1).
 *
 * Turns a command string into POSIX shell tokens: words and operators.
 *
 *   echo 'a b' && ls -l; true
 *   -> WORD(echo) WORD('a b') AND_IF WORD(ls) WORD(-l) SEMI WORD(true) EOF
 *
 * Words keep their quotes and backslashes exactly as written. Removing them
 * is expansion's job (expand.c), because "$x" and $x expand differently
 * and only the raw text can tell.
 *
 * Here-documents (stage 8): after the newline that ends a command, the
 * lexer reads the bodies of the << and <<- redirections on it, in order,
 * and hangs each body on its delimiter word.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#ifndef ASH_LEX_H
#define ASH_LEX_H

#include <stddef.h>

enum tok_kind {
    T_WORD,
    T_IO_NUMBER,    /* the 2 in 2>file: all digits, directly before < or > */
    T_NEWLINE,
    T_SEMI,         /* ;   */
    T_DSEMI,        /* ;;  */
    T_AMP,          /* &   */
    T_AND_IF,       /* &&  */
    T_PIPE,         /* |   */
    T_OR_IF,        /* ||  */
    T_LPAREN,       /* (   */
    T_RPAREN,       /* )   */
    T_LESS,         /* <   */
    T_GREAT,        /* >   */
    T_DLESS,        /* <<  */
    T_DLESSDASH,    /* <<- */
    T_DGREAT,       /* >>  */
    T_LESSAND,      /* <&  */
    T_GREATAND,     /* >&  */
    T_LESSGREAT,    /* <>  */
    T_CLOBBER,      /* >|  */
    T_EOF
};

struct token {
    enum tok_kind kind;
    char *text;     /* raw source text for T_WORD / T_IO_NUMBER, else NULL */
    /* The delimiter word after << or <<- carries the here-document's body
     * (the lines after the end of the command, up to the delimiter line;
     * <<- has already stripped leading tabs). heredoc_quoted: the
     * delimiter had quotes, so the body is not expanded. */
    char *heredoc;
    int heredoc_quoted;
};

struct token_list {
    struct token *v;
    size_t n;
    /* A here-document ran into the end of the input before its delimiter
     * line: interactively that means "read more lines"; in a script bash
     * warns and uses what there is. heredoc_wanted names the delimiter. */
    int heredoc_eof;
    char *heredoc_wanted;
};

/* Lex src into *out. Returns 0 on success. On a syntax error (an unclosed
 * quote, $( or ${, or a lone trailing backslash is fine) returns -1 and puts
 * a short message in err (no "ash: " prefix). The list always ends in T_EOF
 * on success; free it with tokens_free either way. */
int lex(const char *src, struct token_list *out, char *err, size_t errlen);
void tokens_free(struct token_list *tl);

/* The spelling of an operator, for error messages: T_AND_IF -> "&&". */
const char *tok_spelling(enum tok_kind k);

/* Length of the $( ), $(( )), ${ } or ` ` construct that starts at s,
 * delimiters included, measured exactly as the lexer measures it; 0 if s
 * does not start one or it is unclosed. The expander (expand.c) uses it to
 * find where a nested construct ends. */
size_t lex_construct_len(const char *s);

#endif
