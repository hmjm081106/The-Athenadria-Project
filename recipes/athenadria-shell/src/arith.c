/*
 * arith.c -- shell arithmetic. See arith.h for the language.
 *
 * A recursive-descent parser that evaluates as it parses, one function per
 * C precedence level, lowest first. `noeval` counts how deep we are inside
 * a branch that && || ?: decided not to take: there the expression is
 * still parsed (so syntax errors are still found) but nothing is assigned
 * and nothing can fail at run time.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include "arith.h"
#include "vars.h"

#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Variables whose values are expressions recurse; cap it (x=x would
 * otherwise never end). */
#define MAX_DEPTH 64

struct ar {
    const char *s;
    size_t i;
    int noeval;
    int depth;
    int failed;
    char *err;
    size_t errlen;
};

static long fail(struct ar *a, const char *msg) {
    if (!a->failed && a->err != NULL && a->errlen > 0)
        snprintf(a->err, a->errlen, "%s", msg);
    a->failed = 1;
    return 0;
}

static void skip_blanks(struct ar *a) {
    while (a->s[a->i] == ' ' || a->s[a->i] == '\t' || a->s[a->i] == '\n')
        a->i++;
}

/* Is the next operator exactly op (and not the start of a longer one,
 * e.g. `<` when the text is `<<` or `<=`)? Consumes it if so. */
static int accept(struct ar *a, const char *op) {
    skip_blanks(a);
    size_t n = strlen(op);
    if (strncmp(a->s + a->i, op, n) != 0)
        return 0;
    /* Longer operators that share a prefix with a shorter one. */
    static const char *const longer[] = {
        "**", "<<=", ">>=", "<=", ">=", "==", "!=", "&&", "||", "<<", ">>",
        "+=", "-=", "*=", "/=", "%=", "&=", "^=", "|=", "++", "--", NULL
    };
    for (const char *const *l = longer; *l; l++) {
        size_t ln = strlen(*l);
        if (ln > n && strncmp(*l, op, n) == 0 && strncmp(a->s + a->i, *l, ln) == 0)
            return 0;
    }
    a->i += n;
    return 1;
}

static int is_name_char(char c) {
    return is_name_start(c) || (c >= '0' && c <= '9');
}

/* Wrapping arithmetic: do it in unsigned, where overflow is defined. */
static long wrap_add(long x, long y) { return (long)((unsigned long)x + (unsigned long)y); }
static long wrap_sub(long x, long y) { return (long)((unsigned long)x - (unsigned long)y); }
static long wrap_mul(long x, long y) { return (long)((unsigned long)x * (unsigned long)y); }

static long eval_comma(struct ar *a);
static long eval_assign(struct ar *a);

/* The value of a variable, evaluated as an expression in its own right. */
static long var_value(struct ar *a, const char *name) {
    const char *v = var_get(name);
    if (v == NULL && opt_nounset && !a->noeval) {
        char msg[300];
        snprintf(msg, sizeof msg, "%s: unbound variable", name);
        return fail(a, msg);
    }
    if (v == NULL || *v == '\0')
        return 0;
    if (a->depth >= MAX_DEPTH)
        return fail(a, "expression recursion level exceeded");
    struct ar sub = { .s = v, .i = 0, .noeval = a->noeval, .depth = a->depth + 1,
                      .err = a->err, .errlen = a->errlen };
    long r = eval_comma(&sub);
    skip_blanks(&sub);
    if (!sub.failed && sub.s[sub.i] != '\0')
        fail(&sub, "syntax error in expression");
    if (sub.failed)
        a->failed = 1;
    return r;
}

static void store(struct ar *a, const char *name, long v) {
    if (a->noeval)
        return;
    char buf[32];
    snprintf(buf, sizeof buf, "%ld", v);
    var_set(name, buf);
}

static long number(struct ar *a) {
    const char *p = a->s + a->i;
    unsigned long v = 0;
    int base = 10;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
        base = 16;
        p += 2;
        if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'f') || (*p >= 'A' && *p <= 'F')))
            return fail(a, "invalid number");
    } else if (p[0] == '0') {
        base = 8;
    }
    for (;; p++) {
        int d;
        if (*p >= '0' && *p <= '9')
            d = *p - '0';
        else if (base == 16 && *p >= 'a' && *p <= 'f')
            d = *p - 'a' + 10;
        else if (base == 16 && *p >= 'A' && *p <= 'F')
            d = *p - 'A' + 10;
        else
            break;
        if (d >= base)
            return fail(a, "value too great for base");
        v = v * (unsigned long)base + (unsigned long)d;
    }
    if (is_name_char(*p))
        return fail(a, "invalid number");
    a->i = (size_t)(p - a->s);
    return (long)v;
}

/* Read a variable name at the current position into buf; 0 if none. */
static size_t read_name(struct ar *a, char *buf, size_t buflen) {
    skip_blanks(a);
    size_t n = name_len(a->s + a->i, SIZE_MAX);
    if (n == 0)
        return 0;
    if (n >= buflen) {
        fail(a, "variable name too long");
        return 0;
    }
    memcpy(buf, a->s + a->i, n);
    buf[n] = '\0';
    a->i += n;
    return n;
}

static long primary(struct ar *a) {
    skip_blanks(a);
    char c = a->s[a->i];
    if (c == '(') {
        a->i++;
        long v = eval_comma(a);
        if (!accept(a, ")"))
            return fail(a, "missing `)'");
        return v;
    }
    if (c >= '0' && c <= '9')
        return number(a);
    char name[256];
    if (read_name(a, name, sizeof name)) {
        long v = var_value(a, name);
        if (accept(a, "++")) {
            store(a, name, wrap_add(v, 1));
            return v;
        }
        if (accept(a, "--")) {
            store(a, name, wrap_sub(v, 1));
            return v;
        }
        return v;
    }
    if (c == '\0' || c == ')')
        return fail(a, "operand expected");
    return fail(a, "syntax error: operand expected");
}

static long unary(struct ar *a) {
    if (accept(a, "++") || accept(a, "--")) {
        int inc = a->s[a->i - 1] == '+';
        char name[256];
        if (!read_name(a, name, sizeof name))
            return fail(a, "++/-- need a variable");
        long v = var_value(a, name);
        v = inc ? wrap_add(v, 1) : wrap_sub(v, 1);
        store(a, name, v);
        return v;
    }
    if (accept(a, "!"))
        return !unary(a);
    if (accept(a, "~"))
        return ~unary(a);
    if (accept(a, "-"))
        return wrap_sub(0, unary(a));
    if (accept(a, "+"))
        return unary(a);
    return primary(a);
}

static long power(struct ar *a) {
    long base = unary(a);
    if (!accept(a, "**"))
        return base;
    long exp = power(a);                /* right-associative */
    if (exp < 0) {
        if (a->noeval)
            return 0;
        return fail(a, "exponent less than 0");
    }
    long r = 1;
    while (exp-- > 0)
        r = wrap_mul(r, base);
    return r;
}

static long divide(struct ar *a, long x, long y, int mod) {
    if (y == 0) {
        if (a->noeval)
            return 0;
        return fail(a, "division by 0");
    }
    if (x == LONG_MIN && y == -1)       /* the one overflowing case */
        return mod ? 0 : LONG_MIN;
    return mod ? x % y : x / y;
}

static long mul(struct ar *a) {
    long v = power(a);
    for (;;) {
        if (accept(a, "*"))
            v = wrap_mul(v, power(a));
        else if (accept(a, "/"))
            v = divide(a, v, power(a), 0);
        else if (accept(a, "%"))
            v = divide(a, v, power(a), 1);
        else
            return v;
    }
}

static long add(struct ar *a) {
    long v = mul(a);
    for (;;) {
        if (accept(a, "+"))
            v = wrap_add(v, mul(a));
        else if (accept(a, "-"))
            v = wrap_sub(v, mul(a));
        else
            return v;
    }
}

static long shift(struct ar *a) {
    long v = add(a);
    for (;;) {
        if (accept(a, "<<"))
            v = (long)((unsigned long)v << (add(a) & 63));
        else if (accept(a, ">>"))
            v = v >> (add(a) & 63);
        else
            return v;
    }
}

static long rel(struct ar *a) {
    long v = shift(a);
    for (;;) {
        if (accept(a, "<="))
            v = v <= shift(a);
        else if (accept(a, ">="))
            v = v >= shift(a);
        else if (accept(a, "<"))
            v = v < shift(a);
        else if (accept(a, ">"))
            v = v > shift(a);
        else
            return v;
    }
}

static long eq(struct ar *a) {
    long v = rel(a);
    for (;;) {
        if (accept(a, "=="))
            v = v == rel(a);
        else if (accept(a, "!="))
            v = v != rel(a);
        else
            return v;
    }
}

static long band(struct ar *a) {
    long v = eq(a);
    while (accept(a, "&"))
        v &= eq(a);
    return v;
}

static long bxor(struct ar *a) {
    long v = band(a);
    while (accept(a, "^"))
        v ^= band(a);
    return v;
}

static long bor(struct ar *a) {
    long v = bxor(a);
    while (accept(a, "|"))
        v |= bxor(a);
    return v;
}

static long land(struct ar *a) {
    long v = bor(a);
    while (accept(a, "&&")) {
        if (!v)
            a->noeval++;
        long r = bor(a);
        if (!v)
            a->noeval--;
        v = v && r;
    }
    return v;
}

static long lor(struct ar *a) {
    long v = land(a);
    while (accept(a, "||")) {
        if (v)
            a->noeval++;
        long r = land(a);
        if (v)
            a->noeval--;
        v = v || r;
    }
    return v;
}

static long cond(struct ar *a) {
    long c = lor(a);
    if (!accept(a, "?"))
        return c;
    if (!c)
        a->noeval++;
    long t = eval_assign(a);
    if (!c)
        a->noeval--;
    if (!accept(a, ":"))
        return fail(a, "`:' expected for conditional expression");
    if (c)
        a->noeval++;
    long f = cond(a);
    if (c)
        a->noeval--;
    return c ? t : f;
}

/* NAME op= expr, else a conditional expression. */
static long eval_assign(struct ar *a) {
    skip_blanks(a);
    size_t save = a->i;
    char name[256];
    if (read_name(a, name, sizeof name)) {
        static const char *const ops[] = {
            "<<=", ">>=", "+=", "-=", "*=", "/=", "%=", "&=", "^=", "|=", "=", NULL
        };
        for (const char *const *op = ops; *op; op++) {
            if (!accept(a, *op))
                continue;
            long r = eval_assign(a);
            long v = 0;
            if (strcmp(*op, "=") != 0) {
                long cur = var_value(a, name);
                switch ((*op)[0]) {
                case '+': v = wrap_add(cur, r); break;
                case '-': v = wrap_sub(cur, r); break;
                case '*': v = wrap_mul(cur, r); break;
                case '/': v = divide(a, cur, r, 0); break;
                case '%': v = divide(a, cur, r, 1); break;
                case '&': v = cur & r; break;
                case '^': v = cur ^ r; break;
                case '|': v = cur | r; break;
                case '<': v = (long)((unsigned long)cur << (r & 63)); break;
                case '>': v = cur >> (r & 63); break;
                }
            } else {
                v = r;
            }
            if (!a->failed)
                store(a, name, v);
            return v;
        }
        a->i = save;                    /* just a name in an expression */
    }
    return cond(a);
}

static long eval_comma(struct ar *a) {
    long v = eval_assign(a);
    while (!a->failed && accept(a, ","))
        v = eval_assign(a);
    return v;
}

int arith_eval(const char *expr, long *out, char *err, size_t errlen) {
    struct ar a = { .s = expr, .i = 0, .err = err, .errlen = errlen };
    skip_blanks(&a);
    if (a.s[a.i] == '\0') {
        *out = 0;
        return 0;
    }
    long v = eval_comma(&a);
    skip_blanks(&a);
    if (!a.failed && a.s[a.i] != '\0')
        fail(&a, "syntax error in expression");
    if (a.failed)
        return -1;
    *out = v;
    return 0;
}
