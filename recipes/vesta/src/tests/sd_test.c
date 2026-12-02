/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* Ask libsystemd what Athenadria's programs ask it. Part 1 (printed with
   "same") must match systemd's own library; part 2 ("vesta") is what a
   system without systemd's parts must answer.
       cc -o sd_test sd_test.c -lsystemd    (then run with each library) */
#define _GNU_SOURCE
#include <systemd/sd-daemon.h>
#include <systemd/sd-device.h>
#include <systemd/sd-hwdb.h>
#include <systemd/sd-id128.h>
#include <systemd/sd-journal.h>
#include <systemd/sd-login.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define SAME(fmt, ...) printf("same  " fmt "\n", __VA_ARGS__)
#define VESTA(fmt, ...) printf("vesta " fmt "\n", __VA_ARGS__)
static const char *or(const char *s) { return s ? s : "(null)"; }

int main(void) {
    int listen_n = sd_listen_fds(0);   /* first, before anything opens fds */
    printf("same  listen_fds at start %d\n", listen_n);
    /* the machine's ID for an application */
    sd_id128_t app = SD_ID128_MAKE(a1,b2,c3,d4,e5,f6,07,18,29,3a,4b,5c,6d,7e,8f,90), id;
    int r = sd_id128_get_machine_app_specific(app, &id);
    SAME("app-specific %d %s", r, SD_ID128_TO_STRING(id));
    app = SD_ID128_MAKE(00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,01);
    r = sd_id128_get_machine_app_specific(app, &id);
    SAME("app-specific %d %s", r, SD_ID128_TO_STRING(id));

    /* devices */
    sd_device *d = NULL;
    const char *devs[] = { "/sys/class/net/lo", "/sys/class/sound/card0", "/sys/class/input/event0", "/sys/nothing", NULL };
    for (int i = 0; devs[i]; i++) {
        r = sd_device_new_from_syspath(&d, devs[i]);
        SAME("syspath %s %d", devs[i], r);
        if (r < 0) continue;
        const char *v = NULL, *k;
        r = sd_device_get_devname(d, &v);
        SAME("  devname %d %s", r, r < 0 ? "-" : v);
        SAME("  initialized %d", sd_device_get_is_initialized(d));
        r = sd_device_get_property_value(d, "SUBSYSTEM", &v);
        SAME("  SUBSYSTEM %d %s", r, r < 0 ? "-" : v);
        int n = 0; for (k = sd_device_get_property_first(d, &v); k; k = sd_device_get_property_next(d, &v)) n++;
        SAME("  properties %d", n);
        sd_device_unref(d);
    }
    r = sd_device_new_from_devname(&d, "/dev/null");
    SAME("devname /dev/null %d", r);
    if (r >= 0) { const char *v; sd_device_get_property_value(d, "DEVPATH", &v); SAME("  DEVPATH %s", v); sd_device_unref(d); }
    sd_device_enumerator *e;
    sd_device_enumerator_new(&e);
    sd_device_enumerator_add_match_property(e, "ID_INPUT_KEYBOARD", "1");
    d = sd_device_enumerator_get_device_first(e);
    const char *dn = NULL;
    if (d) sd_device_get_devname(d, &dn);
    SAME("first keyboard %s", or(dn));
    sd_device_enumerator_unref(e);

    /* hwdb */
    sd_hwdb *hw;
    r = sd_hwdb_new(&hw);
    SAME("hwdb %d", r);
    if (r >= 0) {
        const char *v = NULL;
        r = sd_hwdb_get(hw, "usb:v1D6Bp0002", "ID_VENDOR_FROM_DATABASE", &v);
        SAME("  usb 1d6b %d %s", r, r < 0 ? "-" : v);
        r = sd_hwdb_get(hw, "pci:v00008086d00002723*", "ID_MODEL_FROM_DATABASE", &v);
        SAME("  pci 8086:2723 %d %s", r, r < 0 ? "-" : v);
        sd_hwdb_unref(hw);
    }

    /* sockets, and being told about them */
    int s = socket(AF_UNIX, SOCK_DGRAM, 0), t = socket(AF_INET, SOCK_STREAM, 0);
    struct sockaddr_in in = { .sin_family = AF_INET, .sin_port = htons(39123), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    bind(t, (void *)&in, sizeof in); listen(t, 1);
    SAME("is_socket %d %d %d %d", sd_is_socket(s, AF_UNIX, SOCK_DGRAM, -1), sd_is_socket(s, AF_INET, 0, -1),
         sd_is_socket(0, 0, 0, -1), sd_is_socket(t, 0, SOCK_STREAM, 1));
    SAME("is_socket_inet %d %d %d", sd_is_socket_inet(t, AF_INET, SOCK_STREAM, 1, 39123),
         sd_is_socket_inet(t, AF_INET, SOCK_STREAM, 1, 80), sd_is_socket_inet(s, 0, 0, -1, 0));
    struct sockaddr_un un = { .sun_family = AF_UNIX };
    snprintf(un.sun_path, sizeof un.sun_path, "/tmp/sd-test-%d", getpid());
    unlink(un.sun_path); bind(s, (void *)&un, sizeof un);
    SAME("is_socket_unix %d %d", sd_is_socket_unix(s, SOCK_DGRAM, -1, un.sun_path, 0),
         sd_is_socket_unix(s, SOCK_DGRAM, -1, "/tmp/elsewhere", 0));
    /* (the environment is given when the program starts, as the
       service manager gives it: see tests/sd_test.sh) */
    const char *ns = getenv("NOTIFY_SOCKET");
    SAME("notify %d (socket %s)", sd_notify(0, "READY=1\nSTATUS=testing"), ns ? "given" : "none");
    SAME("listen_fds %d", sd_listen_fds(0));

    /* what a system without logind and journald says */
    char **list = (char **)1;
    r = sd_get_sessions(&list);
    VESTA("get_sessions %d %p", r, (void *)list);
    char *str = NULL;
    VESTA("pid_get_session %d", sd_pid_get_session(0, &str));
    VESTA("pid_get_user_unit %d", sd_pid_get_user_unit(0, &str));
    uid_t uid;
    VESTA("pid_get_owner_uid %d", sd_pid_get_owner_uid(0, &uid));
    VESTA("session_is_active %d", sd_session_is_active("c1"));
    VESTA("uid_get_display %d", sd_uid_get_display(1001, &str));
    sd_login_monitor *m;
    r = sd_login_monitor_new("session", &m);
    VESTA("login_monitor %d fd>=0 %d events %d", r, sd_login_monitor_get_fd(m) >= 0, sd_login_monitor_get_events(m));
    struct pollfd lp = { sd_login_monitor_get_fd(m), POLLIN, 0 };
    VESTA("login_monitor quiet %d", poll(&lp, 1, 100));
    sd_login_monitor_unref(m);
    VESTA("booted %d", sd_booted());
    VESTA("journal_print %d", sd_journal_print(6, "hello"));
    sd_journal *j;
    r = sd_journal_open(&j, 0);
    VESTA("journal_open %d next %d", r, sd_journal_next(j));
    sd_journal_close(j);
    return 0;
}
