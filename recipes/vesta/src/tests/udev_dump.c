/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* Ask libudev everything Athenadria's programs ask it, and print the
   answers in a fixed order, so two libudevs can be compared:
       cc -o udev_dump udev_dump.c -ludev
       ./udev_dump > systemd.txt
       LD_LIBRARY_PATH=DIR ./udev_dump > aegis.txt; diff systemd.txt aegis.txt */
#include <libudev.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysmacros.h>

static int cmp(const void *a, const void *b) { return strcmp(*(char **)a, *(char **)b); }

/* A list, sorted (systemd keeps properties in its own order). */
static void list(const char *what, struct udev_list_entry *first, int values) {
    char *items[1024]; int n = 0;
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, first) {
        if (n == 1024) break;
        const char *v = udev_list_entry_get_value(e);
        char *s; if (asprintf(&s, "%s=%s", udev_list_entry_get_name(e), values && v ? v : "") < 0) exit(1);
        items[n++] = s;
    }
    qsort(items, n, sizeof *items, cmp);
    for (int i = 0; i < n; i++) { printf("  %s %s\n", what, items[i]); free(items[i]); }
}

static const char *or(const char *s) { return s ? s : "(null)"; }

/* Properties that change from one moment to the next. */
static int skip_property(const char *name) {
    return !strncmp(name, "USEC_INITIALIZED", 16) || !strcmp(name, "SEQNUM") || !strcmp(name, "ACTION");
}

static void device(struct udev_device *d, int full) {
    printf("%s\n", or(udev_device_get_syspath(d)));
    printf("  devpath %s\n  subsystem %s\n  devtype %s\n  sysname %s\n  sysnum %s\n  devnode %s\n  driver %s\n",
           or(udev_device_get_devpath(d)), or(udev_device_get_subsystem(d)), or(udev_device_get_devtype(d)),
           or(udev_device_get_sysname(d)), or(udev_device_get_sysnum(d)), or(udev_device_get_devnode(d)),
           or(udev_device_get_driver(d)));
    dev_t n = udev_device_get_devnum(d);
    printf("  devnum %u:%u\n  initialized %d\n", major(n), minor(n), udev_device_get_is_initialized(d));
    struct udev_device *p = udev_device_get_parent(d);
    printf("  parent %s\n", p ? or(udev_device_get_syspath(p)) : "(none)");
    if (!full) return;
    char *items[1024]; int k = 0;
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, udev_device_get_properties_list_entry(d)) {
        const char *name = udev_list_entry_get_name(e);
        if (skip_property(name) || k == 1024) continue;
        const char *v = or(udev_list_entry_get_value(e));
        char sorted[8192];
        /* DEVLINKS and the tag lists are sets: udev's order is its hash table's */
        if (!strcmp(name, "DEVLINKS") || !strcmp(name, "TAGS") || !strcmp(name, "CURRENT_TAGS")) {
            char copy[8192], *words[256]; int w = 0;
            snprintf(copy, sizeof copy, "%s", v);
            for (char *t = strtok(copy, " :"); t && w < 256; t = strtok(NULL, " :")) words[w++] = t;
            qsort(words, w, sizeof *words, cmp);
            sorted[0] = 0;
            for (int j = 0; j < w; j++) { strncat(sorted, words[j], sizeof sorted - strlen(sorted) - 2); strcat(sorted, " "); }
            v = sorted;
        }
        char *s; if (asprintf(&s, "%s=%s", name, v) < 0) exit(1);
        items[k++] = s;
    }
    qsort(items, k, sizeof *items, cmp);
    for (int i = 0; i < k; i++) { printf("  property %s\n", items[i]); free(items[i]); }
    /* a property asked for by name, as most programs do */
    printf("  ID_PATH %s\n", or(udev_device_get_property_value(d, "ID_PATH")));
    list("link", udev_device_get_devlinks_list_entry(d), 0);
    list("tag", udev_device_get_tags_list_entry(d), 0);
    list("current-tag", udev_device_get_current_tags_list_entry(d), 0);
    printf("  has-tag-seat %d\n", udev_device_has_tag(d, "seat"));
    const char *attrs[] = { "dev", "size", "name", "idVendor", "removable", "driver", "subsystem", "uevent_nope", NULL };
    for (int i = 0; attrs[i]; i++) printf("  attr %s=%s\n", attrs[i], or(udev_device_get_sysattr_value(d, attrs[i])));
    struct udev_device *u = udev_device_get_parent_with_subsystem_devtype(d, "usb", "usb_device");
    printf("  usb-parent %s\n", u ? or(udev_device_get_syspath(u)) : "(none)");
}

/* An enumeration with some filters; Full: every device in detail. */
static void scan(struct udev *udev, const char *title, struct udev_enumerate *en, int full) {
    printf("== %s\n", title);
    udev_enumerate_scan_devices(en);
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, udev_enumerate_get_list_entry(en)) {
        const char *path = udev_list_entry_get_name(e);
        if (!full) { printf("%s\n", path); continue; }
        struct udev_device *d = udev_device_new_from_syspath(udev, path);
        if (!d) { printf("%s: cannot open\n", path); continue; }
        device(d, 1);
        udev_device_unref(d);
    }
    udev_enumerate_unref(en);
}

int main(int argc, char **argv) {
    struct udev *udev = udev_new();
    struct udev_enumerate *en;

    en = udev_enumerate_new(udev);
    scan(udev, "every device", en, 1);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_subsystem(en, "input");
    scan(udev, "subsystem input", en, 0);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_subsystem(en, "input");
    udev_enumerate_add_match_property(en, "ID_INPUT_KEYBOARD", "1");
    scan(udev, "keyboards", en, 0);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_subsystem(en, "sound");
    udev_enumerate_add_match_is_initialized(en);
    scan(udev, "sound, initialized", en, 0);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_tag(en, "power-switch");
    scan(udev, "tag power-switch", en, 0);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_subsystem(en, "block");
    udev_enumerate_add_match_sysattr(en, "removable", "0");
    udev_enumerate_add_nomatch_sysattr(en, "ro", "1");
    scan(udev, "block, not removable, not read-only", en, 0);

    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_sysname(en, "card*");
    udev_enumerate_add_nomatch_subsystem(en, "sound");
    scan(udev, "card*, not sound", en, 0);

    en = udev_enumerate_new(udev);
    struct udev_device *pci = udev_device_new_from_subsystem_sysname(udev, "pci", "0000:00:00.0");
    if (pci) {
        udev_enumerate_add_match_parent(en, pci);
        scan(udev, "below pci 0000:00:00.0", en, 0);
        udev_device_unref(pci);
    } else udev_enumerate_unref(en);

    printf("== by number, name and id\n");
    const char *ids[] = { "c1:3", "b259:0", "n1", "+sound:card0", "+pci:0000:00:00.0", "c13:64", NULL };
    for (int i = 0; ids[i]; i++) {
        struct udev_device *d = udev_device_new_from_device_id(udev, ids[i]);
        printf("id %s -> %s\n", ids[i], d ? or(udev_device_get_syspath(d)) : "(none)");
        if (d) udev_device_unref(d);
    }
    struct udev_device *d = udev_device_new_from_devnum(udev, 'c', makedev(1, 3));
    printf("devnum c1:3 -> %s\n", d ? or(udev_device_get_syspath(d)) : "(none)"); if (d) udev_device_unref(d);
    d = udev_device_new_from_subsystem_sysname(udev, "net", "lo");
    printf("net lo -> %s\n", d ? or(udev_device_get_syspath(d)) : "(none)"); if (d) udev_device_unref(d);
    d = udev_device_new_from_syspath(udev, "/sys/class/net/lo");
    printf("/sys/class/net/lo -> %s\n", d ? or(udev_device_get_syspath(d)) : "(none)"); if (d) udev_device_unref(d);
    d = udev_device_new_from_syspath(udev, "/sys/nothing/here");
    printf("/sys/nothing/here -> %s\n", d ? "found" : "(none)"); if (d) udev_device_unref(d);

    printf("== hwdb\n");
    struct udev_hwdb *hw = udev_hwdb_new(udev);
    printf("hwdb %s\n", hw ? "opened" : "(none)");
    en = udev_enumerate_new(udev);
    udev_enumerate_add_match_subsystem(en, "usb");
    udev_enumerate_add_match_subsystem(en, "pci");
    udev_enumerate_scan_devices(en);
    struct udev_list_entry *e;
    udev_list_entry_foreach(e, udev_enumerate_get_list_entry(en)) {
        struct udev_device *x = udev_device_new_from_syspath(udev, udev_list_entry_get_name(e));
        const char *alias = x ? udev_device_get_sysattr_value(x, "modalias") : NULL;
        if (alias && hw) {
            printf("%s\n", alias);
            list("hwdb", udev_hwdb_get_properties_list_entry(hw, alias, 0), 1);
        }
        if (x) udev_device_unref(x);
    }
    udev_enumerate_unref(en);
    if (hw) udev_hwdb_unref(hw);

    printf("== queue\n");
    struct udev_queue *q = udev_queue_new(udev);
    printf("active %d empty %d\n", udev_queue_get_udev_is_active(q), udev_queue_get_queue_is_empty(q));
    udev_queue_unref(q);

    char buf[64];
    printf("== encode\n%d ", udev_util_encode_string("a b/c\\d", buf, sizeof buf));
    printf("%s\n", buf);
    udev_unref(udev);
    return 0;
}
