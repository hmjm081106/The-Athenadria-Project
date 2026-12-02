/*
 * vars.c -- shell variables and parameters. See vars.h for the model.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#include "vars.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern char **environ;

static char *xstrdup(const char *s) {
    char *d = strdup(s);
    if (d == NULL) {
        perror("ash: strdup");
        exit(2);
    }
    return d;
}

static void *xrealloc(void *p, size_t n) {
    void *q = realloc(p, n);
    if (q == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    return q;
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

int is_valid_name(const char *s) {
    size_t n = name_len(s, (size_t)-1);
    return n > 0 && s[n] == '\0';
}

/* ---- a small set of names ----------------------------------------------- */

struct nameset {
    char **v;
    size_t n;
};

static int set_has(const struct nameset *s, const char *name) {
    for (size_t k = 0; k < s->n; k++)
        if (strcmp(s->v[k], name) == 0)
            return 1;
    return 0;
}

static void set_add(struct nameset *s, const char *name) {
    if (set_has(s, name))
        return;
    s->v = xrealloc(s->v, (s->n + 1) * sizeof *s->v);
    s->v[s->n++] = xstrdup(name);
}

static void set_del(struct nameset *s, const char *name) {
    for (size_t k = 0; k < s->n; k++) {
        if (strcmp(s->v[k], name) == 0) {
            free(s->v[k]);
            s->v[k] = s->v[--s->n];
            return;
        }
    }
}

static struct nameset readonly_names;
/* `export X` while X is unset: X goes to the environment when it is set. */
static struct nameset export_pending;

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

static void table_del(const char *name) {
    struct var *v = find(name);
    if (v == NULL)
        return;
    free(v->name);
    free(v->value);
    *v = table[--ntable];
}

static void table_set(const char *name, const char *value) {
    struct var *v = find(name);
    if (v != NULL) {
        char *nv = xstrdup(value);
        free(v->value);
        v->value = nv;
        return;
    }
    table = xrealloc(table, (ntable + 1) * sizeof *table);
    table[ntable].name = xstrdup(name);
    table[ntable].value = xstrdup(value);
    ntable++;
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

int var_is_readonly(const char *name) {
    return set_has(&readonly_names, name);
}

int var_set(const char *name, const char *value) {
    if (var_is_readonly(name)) {
        fprintf(stderr, "ash: %s: readonly variable\n", name);
        return -1;
    }
    if (getenv(name) != NULL || set_has(&export_pending, name)) {
        set_del(&export_pending, name);
        table_del(name);
        setenv(name, value, 1);
        return 0;
    }
    table_set(name, value);
    return 0;
}

int var_unset(const char *name) {
    if (var_is_readonly(name)) {
        fprintf(stderr, "ash: unset: %s: cannot unset: readonly variable\n", name);
        return -1;
    }
    unsetenv(name);
    table_del(name);
    set_del(&export_pending, name);
    return 0;
}

void var_export(const char *name) {
    struct var *v = find(name);
    if (v != NULL) {
        setenv(name, v->value, 1);
        table_del(name);
    } else if (getenv(name) == NULL) {
        set_add(&export_pending, name);
    }
}

void var_unexport(const char *name) {
    set_del(&export_pending, name);
    const char *e = getenv(name);
    if (e == NULL)
        return;
    char *value = xstrdup(e);
    unsetenv(name);
    table_set(name, value);
    free(value);
}

void var_set_readonly(const char *name) {
    set_add(&readonly_names, name);
}

/* POSIX single-quoting, so the output can be read back in: ' becomes '\''. */
static void print_quoted(const char *v) {
    putchar('\'');
    for (; *v; v++) {
        if (*v == '\'')
            fputs("'\\''", stdout);
        else
            putchar(*v);
    }
    putchar('\'');
}

static int by_name(const void *a, const void *b) {
    return strcmp(*(char *const *)a, *(char *const *)b);
}

/* Names of every variable, sorted; exported_only limits it to the
 * environment. Caller frees the array (not the strings: they point into
 * environ or the table and are only valid until the next change). */
static char **sorted_names(int exported_only, size_t *count) {
    size_t n = 0, cap = 64;
    char **names = xrealloc(NULL, cap * sizeof *names);
    for (char **e = environ; *e; e++) {
        if (n == cap)
            names = xrealloc(names, (cap *= 2) * sizeof *names);
        names[n++] = *e;
    }
    if (!exported_only) {
        for (size_t k = 0; k < ntable; k++) {
            if (n == cap)
                names = xrealloc(names, (cap *= 2) * sizeof *names);
            names[n++] = table[k].name;
        }
    }
    qsort(names, n, sizeof *names, by_name);
    *count = n;
    return names;
}

static void print_names(int exported_only, const char *prefix) {
    size_t n;
    char **names = sorted_names(exported_only, &n);
    for (size_t k = 0; k < n; k++) {
        const char *eq = strchr(names[k], '=');
        size_t len = eq ? (size_t)(eq - names[k]) : strlen(names[k]);
        char *name = xstrdup(names[k]);
        name[len] = '\0';
        if (!is_valid_name(name)) {
            free(name);
            continue;
        }
        const char *v = var_get(name);
        fputs(prefix, stdout);
        fputs(name, stdout);
        putchar('=');
        print_quoted(v ? v : "");
        putchar('\n');
        free(name);
    }
    free(names);
}

void var_print_all(void) {
    print_names(0, "");
}

void var_print_exported(void) {
    print_names(1, "export ");
}

/* ---- function scopes ---------------------------------------------------- */

/* How a variable was before `local` touched it. */
struct saved_var {
    char *name;
    char *env_value;        /* it was exported with this value */
    char *table_value;      /* it was unexported with this value */
    int pending_export;
};

struct frame {
    struct saved_var *v;
    size_t n;
};

static struct frame *frames;
static size_t nframes;

void var_push_frame(void) {
    frames = xrealloc(frames, (nframes + 1) * sizeof *frames);
    frames[nframes].v = NULL;
    frames[nframes].n = 0;
    nframes++;
}

void var_pop_frame(void) {
    if (nframes == 0)
        return;
    struct frame *f = &frames[--nframes];
    for (size_t k = f->n; k-- > 0; ) {
        struct saved_var *s = &f->v[k];
        unsetenv(s->name);
        table_del(s->name);
        set_del(&export_pending, s->name);
        if (s->env_value != NULL)
            setenv(s->name, s->env_value, 1);
        else if (s->table_value != NULL)
            table_set(s->name, s->table_value);
        if (s->pending_export)
            set_add(&export_pending, s->name);
        free(s->name);
        free(s->env_value);
        free(s->table_value);
    }
    free(f->v);
}

int var_make_local(const char *name) {
    if (nframes == 0)
        return -1;
    struct frame *f = &frames[nframes - 1];
    for (size_t k = 0; k < f->n; k++)
        if (strcmp(f->v[k].name, name) == 0)
            return 0;                   /* already local here */
    f->v = xrealloc(f->v, (f->n + 1) * sizeof *f->v);
    struct saved_var *s = &f->v[f->n++];
    const char *e = getenv(name);
    struct var *t = find(name);
    s->name = xstrdup(name);
    s->env_value = e ? xstrdup(e) : NULL;
    s->table_value = t ? xstrdup(t->value) : NULL;
    s->pending_export = set_has(&export_pending, name);
    /* An exported variable stays exported inside the function (bash: the
     * local copy inherits the attribute), so remember that in a way
     * var_set will honour, then clear the value. */
    unsetenv(name);
    table_del(name);
    if (e != NULL)
        set_add(&export_pending, name);
    return 0;
}

/* ---- positional parameters ---------------------------------------------- */

static char *dollar0;
static char **params;
static size_t nparams;

static void free_params(void) {
    for (size_t k = 0; k < nparams; k++)
        free(params[k]);
    free(params);
    params = NULL;
    nparams = 0;
}

void pos_set_params(size_t n, char *const *p) {
    /* Copy first: p may point into the current params (set -- "$@"). */
    char **copy = n ? xrealloc(NULL, n * sizeof *copy) : NULL;
    for (size_t k = 0; k < n; k++)
        copy[k] = xstrdup(p[k]);
    free_params();
    params = copy;
    nparams = n;
}

void pos_set(const char *zero, size_t n, char *const *p) {
    char *z = xstrdup(zero);
    free(dollar0);
    dollar0 = z;
    pos_set_params(n, p);
}

size_t pos_count(void) {
    return nparams;
}

const char *pos_get(size_t i) {
    if (i == 0)
        return dollar0 ? dollar0 : "ash";
    return i <= nparams ? params[i - 1] : NULL;
}

int pos_shift(size_t n) {
    if (n > nparams)
        return -1;
    for (size_t k = 0; k < n; k++)
        free(params[k]);
    memmove(params, params + n, (nparams - n) * sizeof *params);
    nparams -= n;
    return 0;
}

struct pos_saved {
    char **params;
    size_t n;
};

struct pos_saved *pos_save(void) {
    struct pos_saved *s = xrealloc(NULL, sizeof *s);
    s->params = params;
    s->n = nparams;
    params = NULL;
    nparams = 0;
    return s;
}

void pos_restore(struct pos_saved *s) {
    free_params();
    params = s->params;
    nparams = s->n;
    free(s);
}
