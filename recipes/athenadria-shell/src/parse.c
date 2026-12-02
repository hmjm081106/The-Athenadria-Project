/*
 * parse.c -- the ash parser. See parse.h for the grammar.
 *
 * Recursive descent, one function per grammar rule. Every function returns
 * a parse_status; running into the end of the input where more is needed
 * is PARSE_INCOMPLETE rather than an error, so the interactive shell can
 * show its "> " prompt and read another line (`if true` <Enter> `then ...`).
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include "parse.h"
#include "vars.h"

#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int parse_error_status = 2;

struct parser {
    const struct token *t;
    size_t pos;
    int quiet;
    int depth;          /* compound commands open around the current one */
};

/* Same cap as the lexer's: a pathological input (`if if if ...` a hundred
 * thousand deep) gets a clean error instead of overflowing the stack. */
#define MAX_DEPTH 1000

/* ---- allocation --------------------------------------------------------- */

static void *xrealloc(void *p, size_t n) {
    void *q = realloc(p, n);
    if (q == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    return q;
}

static char *xstrdup(const char *s) {
    char *d = strdup(s);
    if (d == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    return d;
}

static struct node *new_node(enum node_kind kind) {
    struct node *n = calloc(1, sizeof *n);
    if (n == NULL) {
        perror("ash: calloc");
        exit(2);
    }
    n->kind = kind;
    return n;
}

static void add_kid(struct node *n, struct node *kid, int op) {
    n->kids = xrealloc(n->kids, (n->nkids + 1) * sizeof *n->kids);
    n->ops = xrealloc(n->ops, (n->nkids + 1) * sizeof *n->ops);
    n->kids[n->nkids] = kid;
    n->ops[n->nkids] = op;
    n->nkids++;
}

static void add_word(char ***v, size_t *n, const char *w) {
    *v = xrealloc(*v, (*n + 1) * sizeof **v);
    (*v)[(*n)++] = xstrdup(w);
}

static void free_words(char **v, size_t n) {
    for (size_t k = 0; k < n; k++)
        free(v[k]);
    free(v);
}

void node_free(struct node *n) {
    if (n == NULL)
        return;
    for (size_t r = 0; r < n->nredir; r++) {
        free(n->redirs[r].target);
        free(n->redirs[r].body);
    }
    free(n->redirs);
    free_words(n->words, n->nwords);
    for (size_t k = 0; k < n->nkids; k++)
        node_free(n->kids[k]);
    free(n->kids);
    free(n->ops);
    node_free(n->cond);
    node_free(n->body);
    node_free(n->alt);
    free(n->name);
    for (size_t i = 0; i < n->nitems; i++) {
        free_words(n->items[i].patterns, n->items[i].npat);
        node_free(n->items[i].body);
    }
    free(n->items);
    free(n);
}

static char **copy_words(char **v, size_t n) {
    if (n == 0)
        return NULL;
    char **c = xrealloc(NULL, n * sizeof *c);
    for (size_t k = 0; k < n; k++)
        c[k] = xstrdup(v[k]);
    return c;
}

struct node *node_copy(const struct node *n) {
    if (n == NULL)
        return NULL;
    struct node *c = new_node(n->kind);
    if (n->nredir) {
        c->redirs = xrealloc(NULL, n->nredir * sizeof *c->redirs);
        for (size_t r = 0; r < n->nredir; r++) {
            c->redirs[r] = n->redirs[r];
            c->redirs[r].target = xstrdup(n->redirs[r].target);
            c->redirs[r].body = n->redirs[r].body ? xstrdup(n->redirs[r].body) : NULL;
        }
        c->nredir = n->nredir;
    }
    c->words = copy_words(n->words, n->nwords);
    c->nwords = n->nwords;
    for (size_t k = 0; k < n->nkids; k++)
        add_kid(c, node_copy(n->kids[k]), n->ops[k]);
    c->cond = node_copy(n->cond);
    c->body = node_copy(n->body);
    c->alt = node_copy(n->alt);
    c->name = n->name ? xstrdup(n->name) : NULL;
    c->bang = n->bang;
    c->has_in = n->has_in;
    if (n->nitems) {
        c->items = xrealloc(NULL, n->nitems * sizeof *c->items);
        for (size_t i = 0; i < n->nitems; i++) {
            c->items[i].patterns = copy_words(n->items[i].patterns, n->items[i].npat);
            c->items[i].npat = n->items[i].npat;
            c->items[i].body = node_copy(n->items[i].body);
        }
        c->nitems = n->nitems;
    }
    return c;
}

/* ---- tokens and errors -------------------------------------------------- */

static const struct token *cur(struct parser *p) {
    return &p->t[p->pos];
}

/* Is the current token the reserved word w? (Only meaningful where a
 * command could start; callers make sure of that.) */
static int is_word(struct parser *p, const char *w) {
    return cur(p)->kind == T_WORD && strcmp(cur(p)->text, w) == 0;
}

static void skip_newlines(struct parser *p) {
    while (cur(p)->kind == T_NEWLINE)
        p->pos++;
}

/* The input ended where more was needed, or a token that does not belong
 * here: report it the way bash does. */
static enum parse_status unexpected(struct parser *p) {
    const struct token *t = cur(p);
    if (t->kind == T_EOF)
        return PARSE_INCOMPLETE;
    if (!p->quiet)
        fprintf(stderr, "ash: syntax error near unexpected token `%s'\n",
                t->kind == T_WORD || t->kind == T_IO_NUMBER
                    ? t->text : tok_spelling(t->kind));
    return PARSE_ERROR;
}

/* Expect the reserved word w and step over it. */
static enum parse_status expect(struct parser *p, const char *w) {
    if (!is_word(p, w))
        return unexpected(p);
    p->pos++;
    return PARSE_OK;
}

/* Words that end a compound list, and words that can never start a
 * command. */
static int is_terminator(struct parser *p) {
    static const char *const words[] = {
        "then", "else", "elif", "fi", "do", "done", "esac", "}", NULL
    };
    const struct token *t = cur(p);
    if (t->kind == T_RPAREN || t->kind == T_DSEMI || t->kind == T_EOF)
        return 1;
    if (t->kind != T_WORD)
        return 0;
    for (const char *const *w = words; *w; w++)
        if (strcmp(t->text, *w) == 0)
            return 1;
    return 0;
}

/* ---- the rules ---------------------------------------------------------- */

static enum parse_status parse_and_or(struct parser *p, struct node **out);

static int is_redir_op(enum tok_kind k) {
    switch (k) {
    case T_LESS: case T_GREAT: case T_DGREAT: case T_LESSGREAT:
    case T_CLOBBER: case T_LESSAND: case T_GREATAND:
    case T_DLESS: case T_DLESSDASH:
        return 1;
    default:
        return 0;
    }
}

/* Try to parse one redirection into n. Returns PARSE_OK with *got = 1 if
 * there was one, PARSE_OK with *got = 0 if the current token does not
 * start one. */
static enum parse_status parse_redirect(struct parser *p, struct node *n, int *got) {
    *got = 0;
    int fd = -1;
    size_t start = p->pos;
    if (cur(p)->kind == T_IO_NUMBER) {
        errno = 0;
        long v = strtol(cur(p)->text, NULL, 10);
        if (errno != 0 || v > INT_MAX) {
            if (!p->quiet)
                fprintf(stderr, "ash: %s: bad file descriptor\n", cur(p)->text);
            return PARSE_ERROR;
        }
        fd = (int)v;
        p->pos++;
    }
    enum tok_kind op = cur(p)->kind;
    if (!is_redir_op(op)) {
        p->pos = start;
        return PARSE_OK;
    }
    p->pos++;
    if (cur(p)->kind != T_WORD)
        return unexpected(p);
    int input = op == T_LESS || op == T_LESSGREAT || op == T_LESSAND ||
                op == T_DLESS || op == T_DLESSDASH;
    if (fd < 0)
        fd = input ? 0 : 1;
    const struct token *w = cur(p);
    int heredoc = op == T_DLESS || op == T_DLESSDASH;
    n->redirs = xrealloc(n->redirs, (n->nredir + 1) * sizeof *n->redirs);
    n->redirs[n->nredir++] = (struct redir){
        fd, op, xstrdup(w->text),
        heredoc ? xstrdup(w->heredoc ? w->heredoc : "") : NULL,
        w->heredoc_quoted,
    };
    p->pos++;
    *got = 1;
    return PARSE_OK;
}

/* A list inside a compound command: commands separated by ; & or
 * newlines, ending at a terminator word. Must hold at least one command
 * unless allow_empty (a case item's `a) ;;`). */
static enum parse_status parse_compound_list(struct parser *p, struct node **out,
                                             int allow_empty) {
    struct node *list = new_node(N_LIST);
    *out = list;
    skip_newlines(p);
    while (!is_terminator(p)) {
        struct node *ao;
        enum parse_status st = parse_and_or(p, &ao);
        if (st != PARSE_OK) {
            add_kid(list, ao, 0);       /* so node_free reaches the partial tree */
            return st;
        }
        int bg = 0;
        if (cur(p)->kind == T_SEMI || cur(p)->kind == T_AMP) {
            bg = cur(p)->kind == T_AMP;
            p->pos++;
            add_kid(list, ao, bg);
            skip_newlines(p);
            continue;
        }
        add_kid(list, ao, bg);
        if (cur(p)->kind == T_NEWLINE) {
            skip_newlines(p);
            continue;
        }
        break;
    }
    if (list->nkids == 0 && !allow_empty)
        return unexpected(p);
    return PARSE_OK;
}

/* Parse `then`-style keyword, then a non-empty compound list. */
static enum parse_status keyword_list(struct parser *p, const char *kw, struct node **out) {
    enum parse_status st = expect(p, kw);
    if (st != PARSE_OK)
        return st;
    return parse_compound_list(p, out, 0);
}

static enum parse_status parse_if(struct parser *p, struct node **out) {
    /* `if` or `elif` has been consumed. */
    struct node *n = new_node(N_IF);
    *out = n;
    enum parse_status st = parse_compound_list(p, &n->cond, 0);
    if (st == PARSE_OK)
        st = keyword_list(p, "then", &n->body);
    if (st != PARSE_OK)
        return st;
    if (is_word(p, "elif")) {
        p->pos++;
        return parse_if(p, &n->alt);    /* elif shares the outer fi */
    }
    if (is_word(p, "else")) {
        p->pos++;
        st = parse_compound_list(p, &n->alt, 0);
        if (st != PARSE_OK)
            return st;
    }
    return expect(p, "fi");
}

static enum parse_status parse_loop(struct parser *p, enum node_kind kind, struct node **out) {
    struct node *n = new_node(kind);
    *out = n;
    enum parse_status st = parse_compound_list(p, &n->cond, 0);
    if (st == PARSE_OK)
        st = keyword_list(p, "do", &n->body);
    if (st == PARSE_OK)
        st = expect(p, "done");
    return st;
}

static enum parse_status parse_for(struct parser *p, struct node **out) {
    struct node *n = new_node(N_FOR);
    *out = n;
    const struct token *t = cur(p);
    if (t->kind != T_WORD || name_len(t->text, SIZE_MAX) != strlen(t->text)) {
        if (t->kind == T_WORD) {
            if (!p->quiet)
                fprintf(stderr, "ash: `%s': not a valid identifier\n", t->text);
            parse_error_status = 1;
            return PARSE_ERROR;
        }
        return unexpected(p);
    }
    n->name = xstrdup(t->text);
    p->pos++;
    skip_newlines(p);
    if (is_word(p, "in")) {
        n->has_in = 1;
        p->pos++;
        while (cur(p)->kind == T_WORD) {
            add_word(&n->words, &n->nwords, cur(p)->text);
            p->pos++;
        }
        if (cur(p)->kind != T_SEMI && cur(p)->kind != T_NEWLINE)
            return unexpected(p);
        p->pos++;
    } else if (cur(p)->kind == T_SEMI) {
        p->pos++;
    }
    skip_newlines(p);
    enum parse_status st = keyword_list(p, "do", &n->body);
    if (st == PARSE_OK)
        st = expect(p, "done");
    return st;
}

static enum parse_status parse_case(struct parser *p, struct node **out) {
    struct node *n = new_node(N_CASE);
    *out = n;
    if (cur(p)->kind != T_WORD)
        return unexpected(p);
    add_word(&n->words, &n->nwords, cur(p)->text);
    p->pos++;
    skip_newlines(p);
    enum parse_status st = expect(p, "in");
    if (st != PARSE_OK)
        return st;
    skip_newlines(p);
    while (!is_word(p, "esac")) {
        n->items = xrealloc(n->items, (n->nitems + 1) * sizeof *n->items);
        struct case_item *item = &n->items[n->nitems++];
        memset(item, 0, sizeof *item);
        if (cur(p)->kind == T_LPAREN)
            p->pos++;
        for (;;) {
            if (cur(p)->kind != T_WORD)
                return unexpected(p);
            add_word(&item->patterns, &item->npat, cur(p)->text);
            p->pos++;
            if (cur(p)->kind != T_PIPE)
                break;
            p->pos++;
        }
        if (cur(p)->kind != T_RPAREN)
            return unexpected(p);
        p->pos++;
        st = parse_compound_list(p, &item->body, 1);
        if (st != PARSE_OK)
            return st;
        if (item->body->nkids == 0) {
            node_free(item->body);
            item->body = NULL;
        }
        if (cur(p)->kind == T_DSEMI) {
            p->pos++;
            skip_newlines(p);
            continue;
        }
        if (!is_word(p, "esac"))
            return unexpected(p);
    }
    p->pos++;                           /* esac */
    return PARSE_OK;
}

static enum parse_status parse_command_at_depth(struct parser *p, struct node **out);

/* One command: compound (with trailing redirections) or simple. */
static enum parse_status parse_command(struct parser *p, struct node **out) {
    *out = NULL;
    if (p->depth >= MAX_DEPTH) {
        if (!p->quiet)
            fprintf(stderr, "ash: syntax error: nested too deeply\n");
        return PARSE_ERROR;
    }
    p->depth++;
    enum parse_status st = parse_command_at_depth(p, out);
    p->depth--;
    return st;
}

static enum parse_status parse_command_at_depth(struct parser *p, struct node **out) {
    enum parse_status st;
    const struct token *t = cur(p);

    struct node *n = NULL;
    if (t->kind == T_LPAREN) {
        p->pos++;
        n = new_node(N_SUBSHELL);
        *out = n;
        st = parse_compound_list(p, &n->body, 0);
        if (st != PARSE_OK)
            return st;
        if (cur(p)->kind != T_RPAREN)
            return unexpected(p);
        p->pos++;
    } else if (t->kind == T_WORD && strcmp(t->text, "{") == 0) {
        p->pos++;
        n = new_node(N_GROUP);
        *out = n;
        st = parse_compound_list(p, &n->body, 0);
        if (st == PARSE_OK)
            st = expect(p, "}");
        if (st != PARSE_OK)
            return st;
    } else if (t->kind == T_WORD && strcmp(t->text, "if") == 0) {
        p->pos++;
        st = parse_if(p, out);
        n = *out;
        if (st != PARSE_OK)
            return st;
    } else if (t->kind == T_WORD &&
               (strcmp(t->text, "while") == 0 || strcmp(t->text, "until") == 0)) {
        enum node_kind k = t->text[0] == 'w' ? N_WHILE : N_UNTIL;
        p->pos++;
        st = parse_loop(p, k, out);
        n = *out;
        if (st != PARSE_OK)
            return st;
    } else if (t->kind == T_WORD && strcmp(t->text, "for") == 0) {
        p->pos++;
        st = parse_for(p, out);
        n = *out;
        if (st != PARSE_OK)
            return st;
    } else if (t->kind == T_WORD && strcmp(t->text, "case") == 0) {
        p->pos++;
        st = parse_case(p, out);
        n = *out;
        if (st != PARSE_OK)
            return st;
    }

    if (n != NULL) {
        /* Redirections may follow a compound command; words may not. */
        for (;;) {
            int got;
            st = parse_redirect(p, n, &got);
            if (st != PARSE_OK)
                return st;
            if (!got)
                break;
        }
        if (cur(p)->kind == T_WORD)
            return unexpected(p);
        return PARSE_OK;
    }

    /* name() body, or bash's `function name [()] body`. */
    int keyword = t->kind == T_WORD && strcmp(t->text, "function") == 0 &&
                  p->t[p->pos + 1].kind == T_WORD;
    if (keyword ||
        (t->kind == T_WORD && p->t[p->pos + 1].kind == T_LPAREN &&
         p->t[p->pos + 2].kind == T_RPAREN)) {
        if (keyword)
            p->pos++;
        const char *fname = cur(p)->text;
        if (!is_valid_name(fname)) {
            if (!p->quiet)
                fprintf(stderr, "ash: `%s': not a valid identifier\n", fname);
            return PARSE_ERROR;
        }
        n = new_node(N_FUNCDEF);
        *out = n;
        n->name = xstrdup(fname);
        p->pos++;
        if (cur(p)->kind == T_LPAREN) {
            if (p->t[p->pos + 1].kind != T_RPAREN) {
                p->pos++;
                return unexpected(p);
            }
            p->pos += 2;
        }
        skip_newlines(p);
        st = parse_command(p, &n->body);
        if (st != PARSE_OK)
            return st;
        if (n->body->kind == N_SIMPLE || n->body->kind == N_FUNCDEF) {
            /* POSIX: the body must be a compound command. */
            if (!p->quiet)
                fprintf(stderr, "ash: syntax error: a function body must be a compound "
                                "command, e.g. { ...; }\n");
            return PARSE_ERROR;
        }
        return PARSE_OK;
    }

    /* A reserved word that closes something cannot start a command. */
    if (is_terminator(p) && t->kind == T_WORD)
        return unexpected(p);

    n = new_node(N_SIMPLE);
    *out = n;
    for (;;) {
        if (cur(p)->kind == T_WORD) {
            add_word(&n->words, &n->nwords, cur(p)->text);
            p->pos++;
            continue;
        }
        int got;
        st = parse_redirect(p, n, &got);
        if (st != PARSE_OK)
            return st;
        if (!got)
            break;
    }
    if (n->nwords == 0 && n->nredir == 0)
        return unexpected(p);
    if (cur(p)->kind == T_LPAREN)
        return unexpected(p);
    return PARSE_OK;
}

static enum parse_status parse_pipeline(struct parser *p, struct node **out) {
    struct node *pl = new_node(N_PIPELINE);
    *out = pl;
    while (is_word(p, "!")) {
        pl->bang = !pl->bang;
        p->pos++;
    }
    /* A lone `!` negates an empty command: status 1, as in bash. */
    enum tok_kind k = cur(p)->kind;
    if (pl->bang && (k == T_NEWLINE || k == T_EOF || k == T_SEMI || k == T_AMP))
        return PARSE_OK;
    for (;;) {
        struct node *cmd;
        enum parse_status st = parse_command(p, &cmd);
        if (cmd != NULL)
            add_kid(pl, cmd, 0);
        if (st != PARSE_OK)
            return st;
        if (cur(p)->kind != T_PIPE)
            return PARSE_OK;
        p->pos++;
        skip_newlines(p);               /* `a |<newline> b` continues */
    }
}

static enum parse_status parse_and_or(struct parser *p, struct node **out) {
    struct node *ao = new_node(N_AND_OR);
    *out = ao;
    int op = T_EOF;
    for (;;) {
        struct node *pl;
        enum parse_status st = parse_pipeline(p, &pl);
        add_kid(ao, pl, op);
        if (st != PARSE_OK)
            return st;
        enum tok_kind k = cur(p)->kind;
        if (k != T_AND_IF && k != T_OR_IF)
            return PARSE_OK;
        op = k;
        p->pos++;
        skip_newlines(p);               /* `a &&<newline> b` continues */
    }
}

enum parse_status parse_complete_command(const struct token *t, size_t *pos,
                                         struct node **out, int quiet) {
    struct parser p = { .t = t, .pos = *pos, .quiet = quiet };
    parse_error_status = 2;
    struct node *list = new_node(N_LIST);
    *out = list;
    enum parse_status st = PARSE_OK;
    for (;;) {
        struct node *ao;
        st = parse_and_or(&p, &ao);
        int bg = cur(&p)->kind == T_AMP;
        add_kid(list, ao, bg);
        if (st != PARSE_OK)
            break;
        if (cur(&p)->kind == T_SEMI || cur(&p)->kind == T_AMP)
            p.pos++;
        enum tok_kind k = cur(&p)->kind;
        if (k == T_NEWLINE || k == T_EOF) {
            if (k == T_NEWLINE)
                p.pos++;
            break;
        }
        if (p.t[p.pos - 1].kind != T_SEMI && p.t[p.pos - 1].kind != T_AMP) {
            st = unexpected(&p);        /* two commands with no separator, e.g. `a )` */
            break;
        }
    }
    *pos = p.pos;
    return st;
}
