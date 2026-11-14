/*
 * vars.c -- shell variables and parameters. See vars.h for the model.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). All Rights Reserved.
 * No licence is granted; see LICENSE at the repository root.
 */
#include "vars.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *xstrdup(const char *s) {
    char *d = strdup(s);
    if (d == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    return d;
}

/* ---- names -------------------------------------------------------------- */

int is_name_start(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

static int is_name_char(char c) {
    return is_name_start(c) || (c >= '0' && c <= '9');
}

size_t name_len(const char *s, size_t max) {
    if (max == 0 || !is_name_start(s[0]))
        return 0;
    size_t n = 1;
    while (n < max && is_name_char(s[n]))
        n++;
    return n;
}

/* ---- the unexported table ----------------------------------------------- */

struct var {
    char *name;
    char *value;
};

static struct var *table;
static size_t ntable;

static struct var *find(const char *name) {
    for (size_t k = 0; k < ntable; k++)
        if (strcmp(table[k].name, name) == 0)
            return &table[k];
    return NULL;
}

/* The environment wins: a name is only ever in one of the two layers, except
 * for the moment a prefix assignment (`x=1 cmd`) puts a temporary copy in the
 * environment -- and then the temporary value is the one cmd must see. */
const char *var_get(const char *name) {
    const char *e = getenv(name);
    if (e != NULL)
        return e;
    struct var *v = find(name);
    return v ? v->value : NULL;
}

void var_set(const char *name, const char *value) {
    if (getenv(name) != NULL) {
        setenv(name, value, 1);
        return;
    }
    struct var *v = find(name);
    if (v != NULL) {
        char *nv = xstrdup(value);
        free(v->value);
        v->value = nv;
        return;
    }
    struct var *grown = realloc(table, (ntable + 1) * sizeof *grown);
    if (grown == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    table = grown;
    table[ntable].name = xstrdup(name);
    table[ntable].value = xstrdup(value);
    ntable++;
}

/* ---- positional parameters ---------------------------------------------- */

static char *dollar0;
static char **params;
static size_t nparams;

void pos_set(const char *zero, size_t n, char *const *p) {
    free(dollar0);
    for (size_t k = 0; k < nparams; k++)
        free(params[k]);
    free(params);

    dollar0 = xstrdup(zero);
    params = n ? malloc(n * sizeof *params) : NULL;
    if (n && params == NULL) {
        perror("ash: malloc");
        exit(2);
    }
    for (size_t k = 0; k < n; k++)
        params[k] = xstrdup(p[k]);
    nparams = n;
}

size_t pos_count(void) {
    return nparams;
}

const char *pos_get(size_t i) {
    if (i == 0)
        return dollar0 ? dollar0 : "ash";
    return i <= nparams ? params[i - 1] : NULL;
}
