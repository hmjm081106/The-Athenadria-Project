/*
 * lex.c -- the ash lexer (roadmap stage 1). See lex.h for the contract.
 *
 * The rules, from POSIX "Token Recognition" (XCU 2.3), in the order the
 * main loop checks them:
 *
 *   - blanks (space, tab) separate tokens and are dropped;
 *   - backslash-newline is a line continuation: removed entirely, even in
 *     the middle of a word or inside double quotes (not inside '...');
 *   - '#' starts a comment ONLY at the start of a token: `echo a#b` prints
 *     a#b, `echo a #b` prints a;
 *   - a newline is its own token (it ends a command, like ';');
 *   - operators are matched longest-first: && is one token, not two &;
 *   - anything else builds a word, and inside a word quotes and the nested
 *     forms $( ), $(( )), ${ } and ` ` are copied whole, so spaces and
 *     operator characters inside them never split the word.
 *
 * Known limit, shared with many simple shells: inside $( ), parentheses are
 * counted, so a `case` pattern's unbalanced ')' inside $( ) confuses it.
 * Stage 4 (command substitution) is where that gets a real parser.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include "lex.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ---- a growable string -------------------------------------------------- */

struct sbuf {
    char *s;
    size_t len, cap;
};

static void sb_putc(struct sbuf *b, char c) {
    if (b->len + 2 > b->cap) {
        b->cap = b->cap ? b->cap * 2 : 32;
        char *n = realloc(b->s, b->cap);
        if (n == NULL) {
            perror("ash: realloc");
            exit(2);
        }
        b->s = n;
    }
    b->s[b->len++] = c;
    b->s[b->len] = '\0';
}

static char *sb_take(struct sbuf *b) {
    char *s = b->s ? b->s : strdup("");
    b->s = NULL;
    b->len = b->cap = 0;
    return s;
}

/* ---- lexer state -------------------------------------------------------- */

struct lexer {
    const char *s;
    size_t i;
    struct sbuf word;
    char *err;
    size_t errlen;
    int depth;          /* nesting of quotes/$( )/${ }/` ` being scanned */
};

/* The scanners recurse once per nesting level. Cap it, so a pathological
 * input ("$($($(..." a million deep) gets a clean error instead of
 * overflowing the stack. Real scripts nest a handful of levels. */
#define MAX_NESTING 1000

static int fail(struct lexer *lx, const char *msg) {
    if (lx->err != NULL && lx->errlen > 0)
        snprintf(lx->err, lx->errlen, "%s", msg);
    return -1;
}

/* Each scan_* starts with lx->i on the opening character, copies the whole
 * construct (delimiters included) into lx->word, and leaves lx->i just past
 * the closing character. Returns 0, or -1 if the input ends first. */
static int scan_squote(struct lexer *lx);
static int scan_dquote(struct lexer *lx);
static int scan_backquote(struct lexer *lx);
static int scan_dollar_paren(struct lexer *lx);
static int scan_dollar_brace(struct lexer *lx);

/* If lx->i is on "$(" or "${", scan that construct and return 1 (or -1 on
 * error). Otherwise return 0 and consume nothing. */
static int try_dollar(struct lexer *lx) {
    if (lx->s[lx->i] != '$')
        return 0;
    char n = lx->s[lx->i + 1];
    if (n != '(' && n != '{')
        return 0;
    if (++lx->depth > MAX_NESTING)
        return fail(lx, "nested too deeply");
    int r = n == '(' ? scan_dollar_paren(lx) : scan_dollar_brace(lx);
    lx->depth--;
    return r < 0 ? -1 : 1;
}

/* Quotes and backquotes nest inside $( ) too, so they count against the
 * same limit. */
static int nest(struct lexer *lx, int (*scan)(struct lexer *)) {
    if (++lx->depth > MAX_NESTING)
        return fail(lx, "nested too deeply");
    int r = scan(lx);
    lx->depth--;
    return r;
}

static int scan_squote(struct lexer *lx) {
    sb_putc(&lx->word, lx->s[lx->i++]);              /* the opening ' */
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0')
            return fail(lx, "unexpected EOF while looking for matching `''");
        sb_putc(&lx->word, c);
        lx->i++;
        if (c == '\'')
            return 0;
    }
}

static int scan_dquote(struct lexer *lx) {
    sb_putc(&lx->word, lx->s[lx->i++]);              /* the opening " */
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0')
            return fail(lx, "unexpected EOF while looking for matching `\"'");
        if (c == '"') {
            sb_putc(&lx->word, c);
            lx->i++;
            return 0;
        }
        if (c == '\\') {
            char n = lx->s[lx->i + 1];
            if (n == '\n') {                          /* line continuation */
                lx->i += 2;
                continue;
            }
            if (n == '\0')
                return fail(lx, "unexpected EOF while looking for matching `\"'");
            sb_putc(&lx->word, c);
            sb_putc(&lx->word, n);
            lx->i += 2;
            continue;
        }
        if (c == '`') {
            if (nest(lx, scan_backquote) < 0)
                return -1;
            continue;
        }
        int d = try_dollar(lx);
        if (d < 0)
            return -1;
        if (d > 0)
            continue;
        sb_putc(&lx->word, c);
        lx->i++;
    }
}

static int scan_backquote(struct lexer *lx) {
    sb_putc(&lx->word, lx->s[lx->i++]);              /* the opening ` */
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0')
            return fail(lx, "unexpected EOF while looking for matching ``'");
        if (c == '\\' && lx->s[lx->i + 1] != '\0') {
            sb_putc(&lx->word, c);
            sb_putc(&lx->word, lx->s[lx->i + 1]);
            lx->i += 2;
            continue;
        }
        sb_putc(&lx->word, c);
        lx->i++;
        if (c == '`')
            return 0;
    }
}

/* $( ... ) and $(( ... )): count parentheses, but skip over quotes and
 * nested constructs so a ')' inside them does not count. */
static int scan_dollar_paren(struct lexer *lx) {
    sb_putc(&lx->word, lx->s[lx->i++]);              /* $ */
    sb_putc(&lx->word, lx->s[lx->i++]);              /* ( */
    int depth = 1;
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0')
            return fail(lx, "unexpected EOF while looking for matching `)'");
        if (c == '\'') { if (scan_squote(lx) < 0) return -1; continue; }
        if (c == '"')  { if (nest(lx, scan_dquote) < 0) return -1; continue; }
        if (c == '`')  { if (nest(lx, scan_backquote) < 0) return -1; continue; }
        if (c == '\\' && lx->s[lx->i + 1] != '\0') {
            sb_putc(&lx->word, c);
            sb_putc(&lx->word, lx->s[lx->i + 1]);
            lx->i += 2;
            continue;
        }
        int d = try_dollar(lx);
        if (d < 0)
            return -1;
        if (d > 0)
            continue;
        sb_putc(&lx->word, c);
        lx->i++;
        if (c == '(')
            depth++;
        else if (c == ')' && --depth == 0)
            return 0;
    }
}

/* ${ ... }: ends at the first '}' that is not inside quotes or a nested
 * construct. */
static int scan_dollar_brace(struct lexer *lx) {
    sb_putc(&lx->word, lx->s[lx->i++]);              /* $ */
    sb_putc(&lx->word, lx->s[lx->i++]);              /* { */
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0')
            return fail(lx, "unexpected EOF while looking for matching `}'");
        if (c == '\'') { if (scan_squote(lx) < 0) return -1; continue; }
        if (c == '"')  { if (nest(lx, scan_dquote) < 0) return -1; continue; }
        if (c == '`')  { if (nest(lx, scan_backquote) < 0) return -1; continue; }
        if (c == '\\' && lx->s[lx->i + 1] != '\0') {
            sb_putc(&lx->word, c);
            sb_putc(&lx->word, lx->s[lx->i + 1]);
            lx->i += 2;
            continue;
        }
        int d = try_dollar(lx);
        if (d < 0)
            return -1;
        if (d > 0)
            continue;
        sb_putc(&lx->word, c);
        lx->i++;
        if (c == '}')
            return 0;
    }
}

/* ---- operators ---------------------------------------------------------- */

static const struct {
    const char *text;
    enum tok_kind kind;
} operators[] = {
    /* longest first, so the first match is the longest match */
    { "<<-", T_DLESSDASH },
    { "&&",  T_AND_IF },   { "||", T_OR_IF },    { ";;", T_DSEMI },
    { "<<",  T_DLESS },    { ">>", T_DGREAT },   { "<&", T_LESSAND },
    { ">&",  T_GREATAND }, { "<>", T_LESSGREAT },{ ">|", T_CLOBBER },
    { ";",   T_SEMI },     { "&",  T_AMP },      { "|",  T_PIPE },
    { "(",   T_LPAREN },   { ")",  T_RPAREN },   { "<",  T_LESS },
    { ">",   T_GREAT },
};
#define N_OPERATORS (sizeof operators / sizeof operators[0])

static int is_operator_start(char c) {
    return c == ';' || c == '&' || c == '|' || c == '(' || c == ')' ||
           c == '<' || c == '>';
}

const char *tok_spelling(enum tok_kind k) {
    for (size_t o = 0; o < N_OPERATORS; o++)
        if (operators[o].kind == k)
            return operators[o].text;
    switch (k) {
    case T_NEWLINE: return "newline";
    case T_EOF:     return "EOF";
    default:        return "word";
    }
}

/* ---- token list --------------------------------------------------------- */

static void push(struct token_list *tl, enum tok_kind kind, char *text) {
    struct token *n = realloc(tl->v, (tl->n + 1) * sizeof *n);
    if (n == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    tl->v = n;
    tl->v[tl->n].kind = kind;
    tl->v[tl->n].text = text;
    tl->v[tl->n].heredoc = NULL;
    tl->v[tl->n].heredoc_quoted = 0;
    tl->n++;
}

void tokens_free(struct token_list *tl) {
    for (size_t k = 0; k < tl->n; k++) {
        free(tl->v[k].text);
        free(tl->v[k].heredoc);
    }
    free(tl->v);
    free(tl->heredoc_wanted);
    tl->v = NULL;
    tl->n = 0;
    tl->heredoc_eof = 0;
    tl->heredoc_wanted = NULL;
}

/* ---- here-documents ----------------------------------------------------- */

/* The delimiter as the body's last line must spell it: quotes removed, no
 * expansion. Any quoting at all means the body is taken literally. */
static char *heredoc_delim(const char *raw, int *quoted) {
    struct sbuf d = { 0 };
    *quoted = 0;
    for (const char *c = raw; *c; c++) {
        if (*c == '\\' && c[1] != '\0') {
            sb_putc(&d, *++c);
            *quoted = 1;
        } else if (*c == '\'' || *c == '"') {
            *quoted = 1;
        } else {
            sb_putc(&d, *c);
        }
    }
    return sb_take(&d);
}

/* Read the bodies of the pending here-documents from lx->s at lx->i, which
 * is just after a newline. pending[] are token indexes of delimiter words;
 * dash[] says which were <<- (strip leading tabs). */
static void read_heredocs(struct lexer *lx, struct token_list *out,
                          const size_t *pending, const int *dash, size_t npending) {
    for (size_t p = 0; p < npending; p++) {
        struct token *t = &out->v[pending[p]];
        char *delim = heredoc_delim(t->text, &t->heredoc_quoted);
        size_t dl = strlen(delim);
        struct sbuf body = { 0 };
        int found = 0;
        while (lx->s[lx->i] != '\0') {
            size_t start = lx->i;
            if (dash[p])
                while (lx->s[start] == '\t')
                    start++;
            size_t end = start;
            while (lx->s[end] != '\0' && lx->s[end] != '\n')
                end++;
            lx->i = lx->s[end] == '\n' ? end + 1 : end;
            if (end - start == dl && strncmp(lx->s + start, delim, dl) == 0) {
                found = 1;
                break;
            }
            for (size_t k = start; k < end; k++)
                sb_putc(&body, lx->s[k]);
            sb_putc(&body, '\n');
        }
        if (!found && !out->heredoc_eof) {
            out->heredoc_eof = 1;
            out->heredoc_wanted = strdup(delim);
        }
        t->heredoc = sb_take(&body);
        free(delim);
    }
}

/* ---- the main loop ------------------------------------------------------ */

/* Read one word starting at lx->i. Sets *io_number if the word is a plain
 * run of digits ending right before '<' or '>' (the 2 in 2>err). */
static int read_word(struct lexer *lx, int *io_number) {
    int all_digits = 1;
    *io_number = 0;
    for (;;) {
        char c = lx->s[lx->i];
        if (c == '\0' || c == ' ' || c == '\t' || c == '\n')
            return 0;
        if (is_operator_start(c)) {
            if ((c == '<' || c == '>') && all_digits && lx->word.len > 0)
                *io_number = 1;
            return 0;
        }
        if (c < '0' || c > '9')
            all_digits = 0;

        if (c == '\\') {
            char n = lx->s[lx->i + 1];
            if (n == '\n') {                          /* line continuation */
                lx->i += 2;
                continue;
            }
            sb_putc(&lx->word, c);
            lx->i++;
            if (n != '\0') {                          /* a lone trailing \ stays literal */
                sb_putc(&lx->word, n);
                lx->i++;
            }
            continue;
        }
        if (c == '\'') { if (scan_squote(lx) < 0) return -1; continue; }
        if (c == '"')  { if (nest(lx, scan_dquote) < 0) return -1; continue; }
        if (c == '`')  { if (nest(lx, scan_backquote) < 0) return -1; continue; }
        int d = try_dollar(lx);
        if (d < 0)
            return -1;
        if (d > 0)
            continue;
        sb_putc(&lx->word, c);
        lx->i++;
    }
}

int lex(const char *src, struct token_list *out, char *err, size_t errlen) {
    struct lexer lx = { .s = src, .i = 0, .err = err, .errlen = errlen };
    out->v = NULL;
    out->n = 0;
    out->heredoc_eof = 0;
    out->heredoc_wanted = NULL;
    /* Here-documents opened on the current line, waiting for its newline. */
    size_t *pending = NULL;
    int *dash = NULL;
    size_t npending = 0;

    for (;;) {
        char c = src[lx.i];

        if (c == ' ' || c == '\t') {
            lx.i++;
            continue;
        }
        if (c == '\\' && src[lx.i + 1] == '\n') {     /* continuation between words */
            lx.i += 2;
            continue;
        }
        if (c == '\0') {
            if (npending > 0)               /* `cat <<EOF` and nothing after it */
                read_heredocs(&lx, out, pending, dash, npending);
            free(pending);
            free(dash);
            push(out, T_EOF, NULL);
            return 0;
        }
        if (c == '#') {                               /* comment to end of line */
            while (src[lx.i] != '\0' && src[lx.i] != '\n')
                lx.i++;
            continue;
        }
        if (c == '\n') {
            push(out, T_NEWLINE, NULL);
            lx.i++;
            if (npending > 0) {
                read_heredocs(&lx, out, pending, dash, npending);
                npending = 0;
            }
            continue;
        }
        if (is_operator_start(c)) {
            for (size_t o = 0; o < N_OPERATORS; o++) {
                size_t len = strlen(operators[o].text);
                if (strncmp(src + lx.i, operators[o].text, len) == 0) {
                    push(out, operators[o].kind, NULL);
                    lx.i += len;
                    break;
                }
            }
            continue;
        }

        int io_number;
        if (read_word(&lx, &io_number) < 0) {
            free(lx.word.s);
            free(pending);
            free(dash);
            return -1;
        }
        push(out, io_number ? T_IO_NUMBER : T_WORD, sb_take(&lx.word));
        /* The word after << or <<- is a here-document delimiter. */
        if (!io_number && out->n >= 2 &&
            (out->v[out->n - 2].kind == T_DLESS || out->v[out->n - 2].kind == T_DLESSDASH)) {
            size_t *gp = realloc(pending, (npending + 1) * sizeof *gp);
            int *gd = gp ? realloc(dash, (npending + 1) * sizeof *gd) : NULL;
            if (gp == NULL || gd == NULL) {
                perror("ash: realloc");
                exit(2);
            }
            pending = gp;
            dash = gd;
            pending[npending] = out->n - 1;
            dash[npending] = out->v[out->n - 2].kind == T_DLESSDASH;
            npending++;
        }
    }
}

/* ---- construct extents, for the expander ------------------------------- */

size_t lex_construct_len(const char *s) {
    /* The same scanners the lexer used, so the expander and the lexer can
     * never disagree about where a $( ), ${ } or ` ` ends. */
    struct lexer lx = { .s = s, .i = 0 };
    int ok;
    if (s[0] == '`')
        ok = nest(&lx, scan_backquote) == 0;
    else
        ok = try_dollar(&lx) > 0;
    free(lx.word.s);
    return ok ? lx.i : 0;
}
