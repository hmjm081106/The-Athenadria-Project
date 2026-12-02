/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* Listen for devices with libudev (both udev's messages and the kernel's),
   print what arrives in a fixed form, for comparing two libudevs.
   Usage: udev_monitor SUBSYSTEM SECONDS   (prints READY when listening) */
#include <libudev.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static int cmp(const void *a, const void *b) { return strcmp(*(char **)a, *(char **)b); }
static const char *or(const char *s) { return s ? s : "(null)"; }

static void show(const char *from, struct udev_device *d) {
    printf("%s %s %s subsystem=%s devtype=%s devnode=%s initialized=%d seqnum>0=%d\n", from,
           or(udev_device_get_action(d)), or(udev_device_get_syspath(d)), or(udev_device_get_subsystem(d)),
           or(udev_device_get_devtype(d)), or(udev_device_get_devnode(d)),
           udev_device_get_is_initialized(d), udev_device_get_seqnum(d) > 0);
    char *items[512]; int n = 0;
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, udev_device_get_properties_list_entry(d)) {
        const char *k = udev_list_entry_get_name(e);
        if (!strcmp(k, "SEQNUM") || !strcmp(k, "USEC_INITIALIZED") || n == 512) continue;
        char *s; if (asprintf(&s, "%s=%s", k, or(udev_list_entry_get_value(e))) < 0) exit(1);
        items[n++] = s;
    }
    qsort(items, n, sizeof *items, cmp);
    for (int i = 0; i < n; i++) { printf("  %s\n", items[i]); free(items[i]); }
    udev_list_entry_foreach(e, udev_device_get_tags_list_entry(d)) printf("  tag %s\n", udev_list_entry_get_name(e));
}

int main(int argc, char **argv) {
    struct udev *udev = udev_new();
    struct udev_monitor *m[2];
    const char *names[2] = { "udev", "kernel" };
    for (int i = 0; i < 2; i++) {
        m[i] = udev_monitor_new_from_netlink(udev, names[i]);
        udev_monitor_filter_add_match_subsystem_devtype(m[i], argv[1], NULL);
        udev_monitor_filter_update(m[i]);
        udev_monitor_set_receive_buffer_size(m[i], 1 << 20);
        if (udev_monitor_enable_receiving(m[i]) < 0) { printf("cannot listen (%s)\n", names[i]); return 1; }
    }
    printf("READY\n"); fflush(stdout);
    time_t end = time(NULL) + atoi(argv[2]);
    while (time(NULL) < end) {
        struct pollfd p[2] = { { udev_monitor_get_fd(m[0]), POLLIN, 0 }, { udev_monitor_get_fd(m[1]), POLLIN, 0 } };
        if (poll(p, 2, 500) <= 0) continue;
        for (int i = 0; i < 2; i++) {
            if (!(p[i].revents & POLLIN)) continue;
            struct udev_device *d;
            while ((d = udev_monitor_receive_device(m[i]))) { show(names[i], d); udev_device_unref(d); }
        }
        fflush(stdout);
    }
    for (int i = 0; i < 2; i++) udev_monitor_unref(m[i]);
    udev_unref(udev);
    return 0;
}
