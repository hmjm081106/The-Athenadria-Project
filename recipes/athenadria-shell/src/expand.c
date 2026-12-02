/*
 * expand.c -- word expansion. See expand.h for what is covered.
 *
 * One pass over the raw word builds the output fields directly. The two
 * facts that decide everything are whether a character was quoted and
 * whether it came from an expansion:
 *
 *   - literal text and quoted text are copied as they are;
 *   - an UNQUOTED expansion result is field-split on $IFS, so x='a b'
 *     makes `touch $x` see two arguments (the rules: split_char);
 *   - a field that holds nothing but an unquoted empty expansion is dropped
 *     (`echo $unset x` passes one argument), while any quoting keeps it
 *     (`echo "" x` passes two). `exists` records that a field must be
 *     kept even when it is empty.
 *
 * Pattern words (${x#p}, ${x/p/r}) go through the same walker in "pattern
 * mode", where quoted glob characters get a backslash so fnmatch(3) takes
 * them literally: ${x%"*"} removes a literal star, ${x%*} anything.
 *
 * Globbing (stage 7) works the same way. Next to each field the walker
 * keeps a second copy, `pat`, with the quoted glob characters escaped, and
 * notes whether any UNQUOTED * ? [ went in. Only such a field is handed to
 * glob(3): "a*" and a\* stay literal, $x holding a* expands. A pattern
 * that matches nothing stays as it is, as in bash.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include "expand.h"
#include "arith.h"
#include "lex.h"
#include "vars.h"

#include <fnmatch.h>
#include <glob.h>
#include <pwd.h>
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

static void sb_putn(struct sbuf *b, const char *s, size_t n) {
    for (size_t k = 0; k < n; k++)
        sb_putc(b, s[k]);
}

static char *sb_take(struct sbuf *b) {
    char *s = b->s ? b->s : strdup("");
    if (s == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    b->s = NULL;
    b->len = b->cap = 0;
    return s;
}

static char *xstrndup(const char *s, size_t n) {
    char *d = strndup(s, n);
    if (d == NULL) {
        perror("ash: strndup");
        exit(2);
    }
    return d;
}

/* ---- the expansion state ------------------------------------------------ */

struct exp {
    struct sbuf cur;    /* the field being built */
    int exists;         /* cur must be emitted even if empty */
    int split;          /* 1: a word -> fields; 0: one string (assignments, patterns) */
    int pattern;        /* escape quoted glob characters for fnmatch */
    int rhs;            /* > 0 inside the word of ${x-word}: its unquoted text splits too */
    int here;           /* a here-document body: " is an ordinary character */
    /* "$@" with no parameters must vanish, but "" must not. While a
     * double-quoted section is walked these say whether it held only $@. */
    int dq_only_at, dq_saw_at;
    char ifs[256];      /* $IFS when the expansion started */
    int after_blank;    /* IFS blanks just ended a field (split_char) */
    struct sbuf pat;    /* cur as a glob pattern: quoted * ? [ ] \ escaped */
    int glob_meta;      /* an unquoted * ? [ went into cur */
    char **v;           /* finished fields */
    char **pv;          /* their glob patterns, or NULL if not to be globbed */
    size_t n, cap;
    int err;            /* 0, or the exit status of an expansion error */
};

static void exp_init(struct exp *e, int split, int pattern) {
    memset(e, 0, sizeof *e);
    e->split = split;
    e->pattern = pattern;
    const char *ifs = var_get("IFS");
    snprintf(e->ifs, sizeof e->ifs, "%s", ifs == NULL ? " \t\n" : ifs);
}

static int is_ifs(const struct exp *e, char c) {
    return c != '\0' && strchr(e->ifs, c) != NULL;
}

static int is_ifs_blank(const struct exp *e, char c) {
    return is_ifs(e, c) && strchr(" \t\n", c) != NULL;
}

static void push_field(struct exp *e) {
    if (e->n + 2 > e->cap) {
        e->cap = e->cap ? e->cap * 2 : 8;
        char **g = realloc(e->v, e->cap * sizeof *g);
        char **pg = g ? realloc(e->pv, e->cap * sizeof *pg) : NULL;
        if (g == NULL || pg == NULL) {
            perror("ash: realloc");
            exit(2);
        }
        e->v = g;
        e->pv = pg;
    }
    if (e->glob_meta) {
        e->pv[e->n] = sb_take(&e->pat);
    } else {
        e->pv[e->n] = NULL;
        free(e->pat.s);
        e->pat = (struct sbuf){ 0 };
    }
    e->glob_meta = 0;
    e->v[e->n++] = sb_take(&e->cur);
    e->exists = 0;
}

/* End the current field at a split point. In one-string mode there are no
 * fields, so the break becomes a single space ("$@" in x="$@" joins). */
static void field_break(struct exp *e) {
    if (!e->split) {
        sb_putc(&e->cur, ' ');
        return;
    }
    if (e->exists || e->cur.len > 0)
        push_field(e);
}

/* Split at an unquoted IFS character from an expansion. POSIX's rules,
 * which bash follows:
 *   - IFS blanks (space, tab, newline) end a field and run together, and
 *     leading or trailing ones make no field;
 *   - any other IFS character ends a field even if it is empty, so with
 *     IFS=: "a::b" is a, "", b and ":a" is "", a -- but a trailing one
 *     makes no field ("a:" is just a);
 *   - blanks next to such a character belong to it: "a : b" is a, b. */
static void split_char(struct exp *e, char c) {
    if (is_ifs_blank(e, c)) {
        if (e->exists || e->cur.len > 0) {
            push_field(e);
            e->after_blank = 1;
        }
        return;
    }
    if (e->exists || e->cur.len > 0) {
        push_field(e);
    } else if (!e->after_blank) {
        e->exists = 1;
        push_field(e);
    }
    e->after_blank = 0;
}

static void emit_lit(struct exp *e, char c, int quoted) {
    if (e->pattern && quoted && strchr("*?[]\\", c) != NULL)
        sb_putc(&e->cur, '\\');
    sb_putc(&e->cur, c);
    if (e->split) {
        if (quoted && strchr("*?[]\\", c) != NULL)
            sb_putc(&e->pat, '\\');
        sb_putc(&e->pat, c);
        if (!quoted && strchr("*?[", c) != NULL)
            e->glob_meta = 1;
    }
    e->exists = 1;
    e->dq_only_at = 0;
    e->after_blank = 0;
}

/* The result of an expansion. Quoted, it is copied whole and keeps the
 * field alive even when empty; unquoted, it is split on IFS blanks. */
static void emit_value(struct exp *e, const char *v, int quoted) {
    if (quoted || !e->split) {
        for (; *v; v++)
            emit_lit(e, *v, quoted);
        if (quoted) {
            e->exists = 1;
            e->dq_only_at = 0;
        }
        return;
    }
    for (; *v; v++) {
        if (is_ifs(e, *v))
            split_char(e, *v);
        else
            emit_lit(e, *v, 0);
    }
}

/* $@ and $*. Unquoted, both give each parameter split on its own. "$@"
 * gives exactly one field per parameter (none when there are none); "$*"
 * joins them into one field with the first character of IFS. */
static void emit_at(struct exp *e, int quoted, int star) {
    size_t n = pos_count();
    if (quoted && star) {
        const char *ifs = var_get("IFS");
        char sep = ifs == NULL ? ' ' : ifs[0];
        struct sbuf j = { 0 };
        for (size_t k = 1; k <= n; k++) {
            if (k > 1 && sep != '\0')
                sb_putc(&j, sep);
            sb_putn(&j, pos_get(k), strlen(pos_get(k)));
        }
        char *s = sb_take(&j);
        emit_value(e, s, 1);
        free(s);
        return;
    }
    if (quoted)
        e->dq_saw_at = 1;
    for (size_t k = 1; k <= n; k++) {
        if (k > 1) {
            if (quoted && e->split)
                push_field(e);
            else
                field_break(e);
        }
        emit_value(e, pos_get(k), quoted);
    }
}

/* ---- parameters --------------------------------------------------------- */

/* Length of the parameter at the start of b: a name, a run of digits (only
 * inside ${ }), or one special character. 0 if there is none. */
static size_t param_len(const char *b, size_t blen) {
    if (blen == 0)
        return 0;
    if (is_name_start(b[0]))
        return name_len(b, blen);
    if (b[0] >= '0' && b[0] <= '9') {
        size_t n = 1;
        while (n < blen && b[n] >= '0' && b[n] <= '9')
            n++;
        return n;
    }
    return strchr("@*#?$!-", b[0]) != NULL ? 1 : 0;
}

/* The value of parameter p (p[0..plen)), or NULL if it is unset. Values
 * that have to be formatted are malloc'd and handed back in *tofree. $@ and
 * $* give their parameters joined by spaces here; plain $@ / $* never come
 * through this path (emit_at handles them). */
static const char *param_value(const char *p, size_t plen, char **tofree) {
    char buf[32];
    *tofree = NULL;
    if (plen == 1 && strchr("?#$!-@*", p[0]) != NULL) {
        switch (p[0]) {
        case '?': snprintf(buf, sizeof buf, "%d", last_status); break;
        case '#': snprintf(buf, sizeof buf, "%zu", pos_count()); break;
        case '$': snprintf(buf, sizeof buf, "%ld", (long)shell_pid); break;
        case '!':
            if (last_bg_pid == 0)
                return NULL;
            snprintf(buf, sizeof buf, "%ld", (long)last_bg_pid);
            break;
        case '-': {                         /* the set options, as letters */
            size_t k = 0;
            if (opt_errexit) buf[k++] = 'e';
            if (opt_noglob)  buf[k++] = 'f';
            if (opt_noexec)  buf[k++] = 'n';
            if (opt_nounset) buf[k++] = 'u';
            if (opt_xtrace)  buf[k++] = 'x';
            if (shell_interactive()) buf[k++] = 'i';
            buf[k] = '\0';
            break;
        }
        default: {                          /* @ and * */
            size_t n = pos_count();
            if (n == 0)
                return NULL;
            struct sbuf j = { 0 };
            for (size_t k = 1; k <= n; k++) {
                if (k > 1)
                    sb_putc(&j, ' ');
                sb_putn(&j, pos_get(k), strlen(pos_get(k)));
            }
            return *tofree = sb_take(&j);
        }
        }
        return *tofree = xstrndup(buf, strlen(buf));
    }
    if (p[0] >= '0' && p[0] <= '9') {
        size_t i = 0;
        for (size_t k = 0; k < plen; k++) {
            if (i > 100000000)              /* ${99999999999}: just unset */
                return NULL;
            i = i * 10 + (size_t)(p[k] - '0');
        }
        return pos_get(i);
    }
    char *name = xstrndup(p, plen);
    const char *v = var_get(name);
    free(name);
    return v;
}

/* ---- pattern matching (for # % /) --------------------------------------- */

static int match_n(const char *pat, const char *s, size_t n) {
    char *t = xstrndup(s, n);
    int r = fnmatch(pat, t, 0) == 0;
    free(t);
    return r;
}

/* ${v#pat} ${v##pat} ${v%pat} ${v%%pat}: remove the shortest / longest
 * matching prefix or suffix. */
static char *remove_affix(const char *v, const char *pat, char op, int longest) {
    size_t len = strlen(v);
    if (op == '#') {
        for (size_t step = 0; step <= len; step++) {
            size_t k = longest ? len - step : step;
            if (match_n(pat, v, k))
                return xstrndup(v + k, len - k);
        }
    } else {
        for (size_t step = 0; step <= len; step++) {
            size_t k = longest ? step : len - step;
            if (fnmatch(pat, v + k, 0) == 0)
                return xstrndup(v, k);
        }
    }
    return xstrndup(v, len);
}

/* ${v/pat/rep} (first match), ${v//pat/rep} (every match), ${v/#pat/rep}
 * (anchored at the start), ${v/%pat/rep} (at the end). Each match is the
 * longest one at its position, as in bash. An empty pattern changes
 * nothing. */
static char *substitute(const char *v, const char *pat, const char *rep,
                        int global, char anchor) {
    size_t len = strlen(v);
    struct sbuf out = { 0 };
    if (anchor == '#') {
        for (size_t end = len + 1; end-- > 0; ) {
            if (match_n(pat, v, end)) {
                sb_putn(&out, rep, strlen(rep));
                sb_putn(&out, v + end, len - end);
                return sb_take(&out);
            }
        }
        return xstrndup(v, len);
    }
    if (anchor == '%') {
        for (size_t start = 0; start <= len; start++) {
            if (fnmatch(pat, v + start, 0) == 0) {
                sb_putn(&out, v, start);
                sb_putn(&out, rep, strlen(rep));
                return sb_take(&out);
            }
        }
        return xstrndup(v, len);
    }
    if (*pat == '\0')
        return xstrndup(v, len);
    size_t pos = 0;
    while (pos < len) {
        size_t end = len;
        while (end > pos && !match_n(pat, v + pos, end - pos))
            end--;
        if (end > pos) {
            sb_putn(&out, rep, strlen(rep));
            pos = end;
            if (!global)
                break;
            continue;
        }
        sb_putc(&out, v[pos++]);
    }
    sb_putn(&out, v + pos, len - pos);
    return sb_take(&out);
}

/* ---- the walker --------------------------------------------------------- */

static void expand_text(struct exp *e, const char *s, size_t len, int dq, int tilde);

/* Expand text into a single string (no splitting), for an assignment value,
 * a pattern, a replacement or an error message. */
static char *expand_string(struct exp *parent, const char *s, size_t len,
                           int dq, int pattern, int tilde) {
    struct exp sub;
    exp_init(&sub, 0, pattern);
    expand_text(&sub, s, len, dq, tilde);
    if (sub.err) {
        parent->err = sub.err;
        free(sub.cur.s);
        return NULL;
    }
    return sb_take(&sub.cur);
}

/* The extent of $( ), ${ }, $(( )) or ` ` at s[i], bounded by len. 0 if
 * there is none (cannot happen in text that lexed cleanly). */
static size_t construct_len(const char *s, size_t i, size_t len) {
    size_t n = lex_construct_len(s + i);
    return n > len - i ? 0 : n;
}

/* Index of the " that closes the double-quoted section opened at s[i]. */
static size_t dq_end(const char *s, size_t i, size_t len) {
    size_t j = i + 1;
    while (j < len && s[j] != '"') {
        if (s[j] == '\\' && j + 1 < len) {
            j += 2;
        } else if (s[j] == '`' ||
                   (s[j] == '$' && j + 1 < len && (s[j + 1] == '(' || s[j + 1] == '{'))) {
            size_t n = construct_len(s, j, len);
            j += n ? n : 1;
        } else {
            j++;
        }
    }
    return j;
}

/* Index of the first top-level unquoted '/' in s[0..len), or len. Splits
 * ${x/pattern/replacement}. */
static size_t find_slash(const char *s, size_t len) {
    size_t j = 0;
    while (j < len && s[j] != '/') {
        if (s[j] == '\\' && j + 1 < len) {
            j += 2;
        } else if (s[j] == '\'') {
            const char *q = memchr(s + j + 1, '\'', len - j - 1);
            j = q ? (size_t)(q - s) + 1 : len;
        } else if (s[j] == '"') {
            j = dq_end(s, j, len) + 1;
        } else if (s[j] == '`' ||
                   (s[j] == '$' && j + 1 < len && (s[j + 1] == '(' || s[j + 1] == '{'))) {
            size_t n = construct_len(s, j, len);
            j += n ? n : 1;
        } else {
            j++;
        }
    }
    return j < len ? j : len;
}

/* ~, ~/dir, ~user at s[i]. Returns how much was consumed, 0 to leave the ~
 * literal (quoted characters in the login name, an unknown user, no HOME). */
static size_t try_tilde(struct exp *e, const char *s, size_t i, size_t len, int colon) {
    size_t j = i + 1;
    while (j < len && s[j] != '/' && !(colon && s[j] == ':')) {
        if (strchr("'\"\\$`", s[j]) != NULL)
            return 0;
        j++;
    }
    const char *dir;
    if (j == i + 1) {
        dir = var_get("HOME");
    } else {
        char *login = xstrndup(s + i + 1, j - i - 1);
        struct passwd *pw = getpwnam(login);
        free(login);
        dir = pw ? pw->pw_dir : NULL;
    }
    if (dir == NULL)
        return 0;
    emit_value(e, dir, 1);              /* never split, never a pattern */
    return j - i;
}

/* set -u: expanding an unset parameter is an error ($@ and $* never are).
 * Returns 1 (after saying so) if v is such a value. */
static int unbound(struct exp *e, const char *p, size_t plen, const char *v) {
    if (v != NULL || !opt_nounset)
        return 0;
    if (plen == 1 && (p[0] == '@' || p[0] == '*'))
        return 0;
    fprintf(stderr, "ash: %.*s: unbound variable\n", (int)plen, p);
    e->err = 127;                       /* what bash -c exits with */
    return 1;
}

static void bad_substitution(struct exp *e, const char *b, size_t blen) {
    fprintf(stderr, "ash: ${%.*s}: bad substitution\n", (int)blen, b);
    e->err = 1;
}

/* The word part of ${x-word}: expanded into the current fields. Unquoted,
 * even its literal text is split (bash: ${u:-a b} gives two fields). */
static void expand_rhs(struct exp *e, const char *r, size_t rlen, int dq) {
    e->rhs++;
    expand_text(e, r, rlen, dq, dq ? 0 : 1);
    e->rhs--;
}

/* ${...}; b[0..blen) is the text between the braces. */
static void expand_brace(struct exp *e, const char *b, size_t blen, int dq) {
    /* ${#x}: the length (for ${#@} / ${#*}, the parameter count). */
    if (blen > 1 && b[0] == '#' && param_len(b + 1, blen - 1) == blen - 1) {
        char buf[32];
        if (blen == 2 && (b[1] == '@' || b[1] == '*')) {
            snprintf(buf, sizeof buf, "%zu", pos_count());
        } else {
            char *tofree;
            const char *v = param_value(b + 1, blen - 1, &tofree);
            if (unbound(e, b + 1, blen - 1, v)) {
                free(tofree);
                return;
            }
            snprintf(buf, sizeof buf, "%zu", v ? strlen(v) : (size_t)0);
            free(tofree);
        }
        emit_value(e, buf, dq);
        return;
    }

    size_t p = param_len(b, blen);
    if (p == 0) {
        bad_substitution(e, b, blen);
        return;
    }
    if (p == blen) {                    /* ${x}, ${10}, ${@} */
        if (p == 1 && (b[0] == '@' || b[0] == '*')) {
            emit_at(e, dq, b[0] == '*');
            return;
        }
        char *tofree;
        const char *v = param_value(b, p, &tofree);
        if (!unbound(e, b, p, v))
            emit_value(e, v ? v : "", dq);
        free(tofree);
        return;
    }

    const char *o = b + p;
    size_t olen = blen - p;
    int colon = 0;
    char op = o[0];
    const char *r;
    if (op == ':' && olen > 1 && strchr("-=+?", o[1]) != NULL) {
        colon = 1;
        op = o[1];
        r = o + 2;
    } else if (strchr("-=+?#%/", op) != NULL) {
        r = o + 1;
    } else {
        bad_substitution(e, b, blen);
        return;
    }
    size_t rlen = blen - (size_t)(r - b);

    char *tofree;
    const char *v = param_value(b, p, &tofree);
    int null = v == NULL || (colon && *v == '\0');
    if (dq)
        e->dq_only_at = 0;
    if ((op == '#' || op == '%' || op == '/') && unbound(e, b, p, v)) {
        free(tofree);
        return;
    }

    switch (op) {
    case '-':
        if (null)
            expand_rhs(e, r, rlen, dq);
        else
            emit_value(e, v, dq);
        break;
    case '+':
        if (!null)
            expand_rhs(e, r, rlen, dq);
        else
            emit_value(e, "", dq);
        break;
    case '=':
        if (!null) {
            emit_value(e, v, dq);
            break;
        }
        if (!is_name_start(b[0])) {
            fprintf(stderr, "ash: $%.*s: cannot assign in this way\n", (int)p, b);
            e->err = 1;
            break;
        }
        {
            char *val = expand_string(e, r, rlen, dq, 0, dq ? 0 : 1);
            if (val == NULL)
                break;
            char *name = xstrndup(b, p);
            var_set(name, val);
            free(name);
            emit_value(e, val, dq);
            free(val);
        }
        break;
    case '?':
        if (!null) {
            emit_value(e, v, dq);
            break;
        }
        {
            char *msg = rlen ? expand_string(e, r, rlen, dq, 0, 0) : NULL;
            if (e->err)
                break;
            fprintf(stderr, "ash: %.*s: %s\n", (int)p, b,
                    msg ? msg : "parameter null or not set");
            free(msg);
            e->err = 127;               /* what bash -c exits with */
        }
        break;
    case '#':
    case '%': {
        int longest = rlen > 0 && r[0] == op;
        if (longest) {
            r++;
            rlen--;
        }
        char *pat = expand_string(e, r, rlen, 0, 1, 1);
        if (pat == NULL)
            break;
        char *res = remove_affix(v ? v : "", pat, op, longest);
        emit_value(e, res, dq);
        free(res);
        free(pat);
        break;
    }
    case '/': {
        int global = 0;
        char anchor = 0;
        if (rlen > 0 && r[0] == '/') {
            global = 1;
            r++;
            rlen--;
        } else if (rlen > 0 && (r[0] == '#' || r[0] == '%')) {
            anchor = r[0];
            r++;
            rlen--;
        }
        size_t slash = find_slash(r, rlen);
        char *pat = expand_string(e, r, slash, 0, 1, 1);
        char *rep = pat && slash < rlen
                  ? expand_string(e, r + slash + 1, rlen - slash - 1, 0, 0, 1)
                  : NULL;
        if (e->err) {
            free(pat);
            free(rep);
            break;
        }
        char *res = substitute(v ? v : "", pat, rep ? rep : "", global, anchor);
        emit_value(e, res, dq);
        free(res);
        free(pat);
        free(rep);
        break;
    }
    }
    free(tofree);
}

/* $(cmd) and `cmd`: run cmd, and its output, minus trailing newlines, is
 * the value. Inside backquotes a backslash still quotes $ ` \ (and " when
 * the backquotes are themselves in double quotes); that is undone first. */
static void expand_command(struct exp *e, const char *s, size_t len, int dq, int backquoted) {
    char *src;
    if (backquoted) {
        struct sbuf b = { 0 };
        for (size_t k = 0; k < len; k++) {
            if (s[k] == '\\' && k + 1 < len &&
                (strchr("$`\\", s[k + 1]) != NULL || (dq && s[k + 1] == '"')))
                k++;
            sb_putc(&b, s[k]);
        }
        src = sb_take(&b);
    } else {
        src = xstrndup(s, len);
    }
    char *out = shell_capture(src);
    free(src);
    if (out == NULL) {
        e->err = 1;
        return;
    }
    size_t n = strlen(out);
    while (n > 0 && out[n - 1] == '\n')
        out[--n] = '\0';
    emit_value(e, out, dq);
    free(out);
}

/* $((expr)): the text is expanded as if in double quotes ($x, $(cmd) work
 * inside), then evaluated. */
static void expand_arith(struct exp *e, const char *s, size_t len, int dq) {
    char *expr = expand_string(e, s, len, 1, 0, 0);
    if (expr == NULL)
        return;
    long v;
    char err[128];
    if (arith_eval(expr, &v, err, sizeof err) < 0) {
        fprintf(stderr, "ash: %s: %s\n", expr, err);
        /* set -u's error exits 127 everywhere, as in bash. */
        e->err = strstr(err, "unbound variable") ? 127 : 1;
    } else {
        char buf[32];
        snprintf(buf, sizeof buf, "%ld", v);
        emit_value(e, buf, dq);
    }
    free(expr);
}

/* Walk s[0..len). dq: inside double quotes. tilde: 0 none, 1 a ~ at the
 * start, 2 also after every ':' (assignment values). */
static void expand_text(struct exp *e, const char *s, size_t len, int dq, int tilde) {
    size_t i = 0;
    while (i < len && !e->err) {
        char c = s[i];

        if (c == '~' && !dq && tilde && (i == 0 || (tilde == 2 && s[i - 1] == ':'))) {
            size_t used = try_tilde(e, s, i, len, tilde == 2);
            if (used) {
                i += used;
                continue;
            }
        }

        if (c == '\\' && e->here && i + 1 < len && s[i + 1] == '\n') {
            i += 2;                     /* line continuation inside the body */
            continue;
        }
        if (c == '\\') {
            if (i + 1 >= len) {         /* a lone trailing backslash stays */
                emit_lit(e, c, 1);
                i++;
            } else if (!dq || strchr(e->here ? "$`\\" : "$`\"\\", s[i + 1]) != NULL ||
                       (e->rhs && s[i + 1] == '}')) {
                emit_lit(e, s[i + 1], 1);
                i += 2;
            } else {                    /* "\a" keeps its backslash */
                emit_lit(e, c, 1);
                i++;
            }
            continue;
        }

        if (c == '\'' && !dq) {
            const char *q = memchr(s + i + 1, '\'', len - i - 1);
            size_t end = q ? (size_t)(q - s) : len;
            for (size_t k = i + 1; k < end; k++)
                emit_lit(e, s[k], 1);
            e->exists = 1;
            i = end + 1;
            continue;
        }

        if (c == '"' && !e->here) {
            size_t end = dq_end(s, i, len);
            int only = e->dq_only_at, saw = e->dq_saw_at;
            e->dq_only_at = 1;
            e->dq_saw_at = 0;
            expand_text(e, s + i + 1, end - i - 1, 1, 0);
            if (!(e->dq_saw_at && e->dq_only_at))
                e->exists = 1;
            e->dq_only_at = only && e->dq_only_at;
            e->dq_saw_at = saw || e->dq_saw_at;
            i = end + 1;
            continue;
        }

        if (c == '$' && i + 1 < len) {
            char n = s[i + 1];
            if (n == '{') {
                size_t cl = construct_len(s, i, len);
                if (cl >= 3) {
                    expand_brace(e, s + i + 2, cl - 3, dq);
                    i += cl;
                    continue;
                }
            } else if (n != '(' &&
                       (strchr("@*#?$!-", n) != NULL || (n >= '0' && n <= '9'))) {
                if (n == '@' || n == '*') {
                    emit_at(e, dq, n == '*');
                } else {
                    char *tofree;
                    const char *v = param_value(s + i + 1, 1, &tofree);
                    if (!unbound(e, s + i + 1, 1, v))
                        emit_value(e, v ? v : "", dq);
                    free(tofree);
                }
                i += 2;
                continue;
            } else if (is_name_start(n)) {
                size_t k = name_len(s + i + 1, len - i - 1);
                char *tofree;
                const char *v = param_value(s + i + 1, k, &tofree);
                if (!unbound(e, s + i + 1, k, v))
                    emit_value(e, v ? v : "", dq);
                free(tofree);
                i += 1 + k;
                continue;
            }
        }

        if (c == '$' && i + 1 < len && s[i + 1] == '(') {
            size_t cl = construct_len(s, i, len);
            if (cl >= 5 && s[i + 2] == '(' && s[i + cl - 2] == ')')
                expand_arith(e, s + i + 3, cl - 5, dq);         /* $(( expr )) */
            else if (cl >= 3)
                expand_command(e, s + i + 2, cl - 3, dq, 0);    /* $( cmd ) */
            if (cl >= 3) {
                i += cl;
                continue;
            }
        }
        if (c == '`') {
            size_t cl = construct_len(s, i, len);
            if (cl >= 2) {
                expand_command(e, s + i + 1, cl - 2, dq, 1);
                i += cl;
                continue;
            }
        }

        if (!dq && e->rhs && e->split && is_ifs(e, c))
            split_char(e, c);
        else
            emit_lit(e, c, dq);
        i++;
    }
}

/* ---- public ------------------------------------------------------------- */

/* Pathname expansion of the finished fields: each one that had an unquoted
 * * ? [ is replaced by the sorted names it matches, or left alone if it
 * matches none. Takes ownership of e's arrays. */
static char **glob_fields(struct exp *e, size_t *n) {
    size_t out_n = 0, out_cap = e->n + 1;
    char **out = malloc(out_cap * sizeof *out);
    if (out == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    for (size_t k = 0; k < e->n; k++) {
        glob_t g;
        if (e->pv[k] != NULL && !opt_noglob &&
            glob(e->pv[k], 0, NULL, &g) == 0 && g.gl_pathc > 0) {
            if (out_n + g.gl_pathc + 1 > out_cap) {
                out_cap = out_n + g.gl_pathc + 1 + (e->n - k);
                char **grown = realloc(out, out_cap * sizeof *out);
                if (grown == NULL) {
                    perror("ash: realloc");
                    exit(2);
                }
                out = grown;
            }
            size_t before = out_n;
            for (size_t m = 0; m < g.gl_pathc; m++) {
                /* Never . or .. (bash's globskipdots): `.*` means the
                 * hidden files, not the directory and its parent. */
                const char *slash = strrchr(g.gl_pathv[m], '/');
                const char *base = slash ? slash + 1 : g.gl_pathv[m];
                if (strcmp(base, ".") == 0 || strcmp(base, "..") == 0)
                    continue;
                out[out_n] = strdup(g.gl_pathv[m]);
                if (out[out_n] == NULL) {
                    perror("ash: strdup");
                    exit(2);
                }
                out_n++;
            }
            globfree(&g);
            if (out_n == before)        /* only . and .. matched: as if nothing */
                out[out_n++] = e->v[k];
            else
                free(e->v[k]);
        } else {
            if (e->pv[k] != NULL && !opt_noglob)
                globfree(&g);
            out[out_n++] = e->v[k];
        }
        free(e->pv[k]);
    }
    free(e->v);
    free(e->pv);
    out[out_n] = NULL;
    *n = out_n;
    return out;
}

char **expand_word(const char *raw, size_t *n, int *status) {
    struct exp e;
    exp_init(&e, 1, 0);
    expand_text(&e, raw, strlen(raw), 0, 1);
    if (e.err) {
        *status = e.err;
        free(e.cur.s);
        free(e.pat.s);
        for (size_t k = 0; k < e.n; k++) {
            free(e.v[k]);
            free(e.pv[k]);
        }
        free(e.v);
        free(e.pv);
        return NULL;
    }
    if (e.exists || e.cur.len > 0)
        push_field(&e);
    free(e.cur.s);
    free(e.pat.s);
    return glob_fields(&e, n);
}

char *expand_heredoc(const char *body, int *status) {
    struct exp e;
    exp_init(&e, 0, 0);
    e.here = 1;
    expand_text(&e, body, strlen(body), 1, 0);
    if (e.err) {
        *status = e.err;
        free(e.cur.s);
        return NULL;
    }
    return sb_take(&e.cur);
}

/* One string, no splitting, ~ only at the start: the word after `case`. */
char *expand_case_word(const char *raw, int *status) {
    struct exp e;
    exp_init(&e, 0, 0);
    expand_text(&e, raw, strlen(raw), 0, 1);
    if (e.err) {
        *status = e.err;
        free(e.cur.s);
        return NULL;
    }
    return sb_take(&e.cur);
}

/* A case pattern for fnmatch: quoted characters match themselves. */
char *expand_pattern(const char *raw, int *status) {
    struct exp e;
    exp_init(&e, 0, 1);
    expand_text(&e, raw, strlen(raw), 0, 1);
    if (e.err) {
        *status = e.err;
        free(e.cur.s);
        return NULL;
    }
    return sb_take(&e.cur);
}

char *expand_assign_value(const char *raw, int *status) {
    struct exp e;
    exp_init(&e, 0, 0);
    expand_text(&e, raw, strlen(raw), 0, 2);
    if (e.err) {
        *status = e.err;
        free(e.cur.s);
        return NULL;
    }
    return sb_take(&e.cur);
}

void fields_free(char **fields) {
    if (fields == NULL)
        return;
    for (char **f = fields; *f != NULL; f++)
        free(*f);
    free(fields);
}
