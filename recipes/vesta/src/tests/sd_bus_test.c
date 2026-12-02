/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* sd-bus the way gamemoded uses it, as a server and as a client.
 *   sd_bus_test server   serve /org/athenadria/Test until Quit is called
 *   sd_bus_test client   call it, print what came back
 * tests/sd_bus_test.sh runs both on a private bus, with systemd's
 * libsystemd and with Athenadria's, and compares what was said. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
#include <unistd.h>
#include <pthread.h>
#include <time.h>
#include <systemd/sd-bus.h>
#include <systemd/sd-daemon.h>

#define PATH "/org/athenadria/Test"
#define IFACE "org.athenadria.Test"
#define ITEMS "/org/athenadria/Test/Items"

struct state { int count; const char *name; int quit; };
static struct state st = { 0, "athena", 0 };
static sd_bus *bus;

static int m_add(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)e; struct state *s = u; int a, b;
    int r = sd_bus_message_read(m, "ii", &a, &b);
    if (r < 0) return r;
    s->count++;
    sd_bus_emit_signal(bus, PATH, IFACE, "Added", "is", a + b, "sum");
    sd_bus_emit_properties_changed(bus, PATH, IFACE, "Count", NULL);
    return sd_bus_reply_method_return(m, "i", a + b);
}
static int m_echo(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e; const char *t;
    int r = sd_bus_message_read(m, "s", &t);
    if (r < 0) return r;
    char buf[300]; snprintf(buf, sizeof buf, "echo:%s", t);
    return sd_bus_reply_method_return(m, "s", buf);
}
static int m_fail(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)m; (void)u;
    return sd_bus_error_setf(e, "org.athenadria.Error.Nope", "no %d %s %u %x %5s|%-4d|", 42, "way", 7u, 255, "ab", 3);
}
static int m_errno(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)m; (void)u; (void)e; return -ENOENT;
}
static int m_list(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e; sd_bus_message *reply = NULL;
    int r = sd_bus_message_new_method_return(m, &reply);
    if (r < 0) return r;
    r = sd_bus_message_open_container(reply, 'a', "(io)");
    for (int i = 1; i <= 3 && r >= 0; i++) {
        char p[100]; snprintf(p, sizeof p, ITEMS "/%d", i);
        r = sd_bus_message_append(reply, "(io)", (int32_t)i * 10, p);
    }
    if (r >= 0) r = sd_bus_message_close_container(reply);
    if (r >= 0) r = sd_bus_send(NULL, reply, NULL);
    sd_bus_message_unref(reply);
    return r;
}
static int m_types(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e;
    uint8_t y; int16_t n; uint16_t q; int32_t i; uint32_t uu; int64_t x; uint64_t t; int b; double d; const char *s, *o, *g;
    int r = sd_bus_message_read(m, "ynqiuxtbdsog", &y, &n, &q, &i, &uu, &x, &t, &b, &d, &s, &o, &g);
    if (r < 0) return r;
    return sd_bus_reply_method_return(m, "ynqiuxtbdsog", y, n, q, i, uu, x, t, b, d, s, o, g);
}
static int m_struct(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e; int32_t a; const char *s; const char *vs; int32_t vi;
    int r = sd_bus_message_read(m, "(is)v", &a, &s, "s", &vs);
    if (r < 0) return r;
    (void)vi;
    char buf[300]; snprintf(buf, sizeof buf, "%d/%s/%s", a, s, vs);
    return sd_bus_reply_method_return(m, "sa{sv}", buf, 2, "one", "i", 1, "two", "s", "zwei");
}
/* Ticks: another thread sends three signals while the main one waits
   (gamemoded's reaper thread does this); each must go straight out. */
static int slow_ticks;
static long now_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static void *ticker(void *p) {
    (void)p;
    for (int i = 1; i <= 3; i++) {
        usleep(100000);
        long t0 = now_ms();
        sd_bus_emit_signal(bus, PATH, IFACE, "Tick", "i", i);
        if (now_ms() - t0 > 50) slow_ticks++;
    }
    return NULL;
}
static int m_ticks(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)u; (void)e; pthread_t t;
    pthread_create(&t, NULL, ticker, NULL); pthread_detach(t);
    return sd_bus_reply_method_return(m, "");
}
static int m_quit(sd_bus_message *m, void *u, sd_bus_error *e) {
    (void)e; ((struct state *)u)->quit = 1; return sd_bus_reply_method_return(m, "");
}
static int p_count(sd_bus *b, const char *path, const char *iface, const char *prop,
                   sd_bus_message *reply, void *u, sd_bus_error *e) {
    (void)b; (void)path; (void)iface; (void)prop; (void)e;
    int32_t c = ((struct state *)u)->count;
    return sd_bus_message_append_basic(reply, 'i', &c);
}
static const sd_bus_vtable test_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("Count", "i", p_count, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
    SD_BUS_PROPERTY("Name", "s", NULL, offsetof(struct state, name), SD_BUS_VTABLE_PROPERTY_CONST),
    SD_BUS_METHOD("Add", "ii", "i", m_add, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Echo", "s", "s", m_echo, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Fail", "", "", m_fail, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("ErrnoFail", "", "", m_errno, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("List", "", "a(io)", m_list, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Types", "ynqiuxtbdsog", "ynqiuxtbdsog", m_types, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Struct", "(is)v", "sa{sv}", m_struct, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Ticks", "", "", m_ticks, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_METHOD("Quit", "", "", m_quit, SD_BUS_VTABLE_UNPRIVILEGED),
    SD_BUS_SIGNAL("Added", "is", 0),
    SD_BUS_SIGNAL("Tick", "i", 0),
    SD_BUS_VTABLE_END
};
/* Items: a fallback object under ITEMS, found by number */
static int item_ids[4] = { 0, 10, 20, 30 };
static int item_find(sd_bus *b, const char *path, const char *iface, void *u, void **found, sd_bus_error *e) {
    (void)b; (void)iface; (void)u; (void)e;
    int n = atoi(path + strlen(ITEMS "/"));
    if (n < 1 || n > 3) return 0;
    *found = &item_ids[n];
    return 1;
}
static int p_id(sd_bus *b, const char *path, const char *iface, const char *prop,
                sd_bus_message *reply, void *u, sd_bus_error *e) {
    (void)b; (void)iface; (void)prop;
    int n = atoi(path + strlen(ITEMS "/"));
    if (n == 2) return sd_bus_error_setf(e, SD_BUS_ERROR_UNKNOWN_OBJECT, "No item %d", n);
    return sd_bus_message_append_basic(reply, 'i', (int32_t *)u);
}
static const sd_bus_vtable item_vtable[] = {
    SD_BUS_VTABLE_START(0),
    SD_BUS_PROPERTY("Id", "i", p_id, 0, SD_BUS_VTABLE_PROPERTY_EMITS_CHANGE),
    SD_BUS_VTABLE_END
};
static int item_nodes(sd_bus *b, const char *path, void *u, char ***nodes, sd_bus_error *e) {
    (void)b; (void)path; (void)u; (void)e;
    char **l = calloc(4, sizeof(char *));
    for (int i = 0; i < 3; i++) { l[i] = malloc(100); snprintf(l[i], 100, ITEMS "/%d", i + 1); }
    *nodes = l;
    return 0;
}

static int server(void) {
    sd_bus_slot *slot = NULL;
    int r = sd_bus_open_user(&bus);
    printf("open_user %d\n", r);
    if (r < 0) return 1;
    printf("add_object_vtable %d\n", sd_bus_add_object_vtable(bus, &slot, PATH, IFACE, test_vtable, &st));
    printf("add_fallback_vtable %d\n", sd_bus_add_fallback_vtable(bus, &slot, ITEMS, "org.athenadria.Item", item_vtable, item_find, NULL));
    printf("add_node_enumerator %d\n", sd_bus_add_node_enumerator(bus, &slot, ITEMS, item_nodes, NULL));
    printf("request_name %d\n", sd_bus_request_name(bus, "org.athenadria.Test", 0));
    printf("request_name again %d\n", sd_bus_request_name(bus, "org.athenadria.Test", 0));
    sd_notifyf(0, "STATUS=%sready %d%s", "<", 1, ">");
    fflush(stdout);
    while (!st.quit) {
        r = sd_bus_process(bus, NULL);
        if (r < 0) { printf("process %d\n", r); return 1; }
        if (r > 0) continue;
        r = sd_bus_wait(bus, (uint64_t)-1);
        if (r < 0) { printf("wait %d\n", r); return 1; }
    }
    /* answer the Quit before going */
    while (sd_bus_process(bus, NULL) > 0) ;
    sd_bus_flush(bus);
    printf("quit, count %d, ticks held up %d\n", st.count, slow_ticks);
    sd_bus_close(bus);
    sd_bus_unref(bus);
    return 0;
}

static void show_error(const char *what, int r, sd_bus_error *e) {
    printf("%s: %d %s | %s\n", what, r, e->name ? e->name : "(no name)", e->message ? e->message : "(no message)");
    sd_bus_error_free(e);
}
static int client(void) {
    sd_bus *c = NULL; sd_bus_error e = SD_BUS_ERROR_NULL; sd_bus_message *reply = NULL;
    int r = sd_bus_open_user(&c);
    printf("client open_user %d\n", r);
    if (r < 0) return 1;
    int32_t sum = 0;
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Add", &e, &reply, "ii", 40, 2);
    printf("Add: %d\n", r);
    if (r >= 0) { r = sd_bus_message_read(reply, "i", &sum); printf("  read %d sum %d\n", r, sum); reply = sd_bus_message_unref(reply); }
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Echo", &e, &reply, "s", "Athenadria");
    if (r >= 0) { const char *t; sd_bus_message_read(reply, "s", &t); printf("Echo: %d %s\n", r, t); reply = sd_bus_message_unref(reply); }
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Fail", &e, &reply, "");
    show_error("Fail", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "ErrnoFail", &e, &reply, "");
    show_error("ErrnoFail", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Nothing", &e, &reply, "");
    show_error("Nothing", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.Test", "/nowhere", IFACE, "Add", &e, &reply, "ii", 1, 2);
    show_error("nowhere", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Add", &e, &reply, "s", "wrong");
    show_error("wrong args", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.NoSuch", PATH, IFACE, "Add", &e, &reply, "ii", 1, 2);
    show_error("no such service", r, &e);
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "List", &e, &reply, "");
    printf("List: %d\n", r);
    if (r >= 0) {
        r = sd_bus_message_enter_container(reply, 'a', "(io)");
        printf("  enter %d\n", r);
        int32_t n; const char *p;
        while ((r = sd_bus_message_read(reply, "(io)", &n, &p)) > 0) printf("  item %d %s\n", n, p);
        printf("  end %d exit %d\n", r, sd_bus_message_exit_container(reply));
        reply = sd_bus_message_unref(reply);
    }
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Types", &e, &reply, "ynqiuxtbdsog",
                           (uint8_t)200, (int16_t)-300, (uint16_t)60000, (int32_t)-70000, (uint32_t)4000000000u,
                           (int64_t)-5000000000LL, (uint64_t)18000000000000000000ULL, 1, 2.5, "str", "/obj/path", "a(is)");
    printf("Types: %d\n", r);
    if (r >= 0) {
        uint8_t y; int16_t n; uint16_t q; int32_t i; uint32_t u; int64_t x; uint64_t t; int b; double d; const char *s, *o, *g;
        r = sd_bus_message_read(reply, "ynqiuxtbdsog", &y, &n, &q, &i, &u, &x, &t, &b, &d, &s, &o, &g);
        printf("  %d: %u %d %u %d %u %lld %llu %d %.2f %s %s %s\n", r, y, n, q, i, u, (long long)x, (unsigned long long)t, b, d, s, o, g);
        r = sd_bus_message_read_basic(reply, 'i', &i);
        printf("  past the end: %d\n", r);
        reply = sd_bus_message_unref(reply);
    }
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Struct", &e, &reply, "(is)v", 7, "seven", "s", "variant");
    printf("Struct: %d\n", r);
    if (r >= 0) {
        const char *s; r = sd_bus_message_read(reply, "s", &s); printf("  %d %s\n", r, s);
        r = sd_bus_message_enter_container(reply, 'a', "{sv}");
        printf("  enter %d\n", r);
        while ((r = sd_bus_message_enter_container(reply, 'e', "sv")) > 0) {
            const char *k; sd_bus_message_read(reply, "s", &k);
            if (strcmp(k, "one") == 0) { int32_t v; sd_bus_message_read(reply, "v", "i", &v); printf("  %s=%d\n", k, v); }
            else { const char *v; sd_bus_message_read(reply, "v", "s", &v); printf("  %s=%s\n", k, v); }
            sd_bus_message_exit_container(reply);
        }
        printf("  end %d\n", r);
        sd_bus_message_exit_container(reply);
        reply = sd_bus_message_unref(reply);
    }
    r = sd_bus_call_method(c, "org.athenadria.Test", PATH, IFACE, "Quit", &e, &reply, "");
    printf("Quit: %d\n", r);
    reply = sd_bus_message_unref(reply);
    sd_bus_unref(c);
    return 0;
}

int main(int argc, char **argv) {
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc > 1 && strcmp(argv[1], "server") == 0) return server();
    return client();
}
