/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* sd-event as zramctl uses it: a device monitor's loop, timers, exit.
   Prints what happened; run against systemd's libsystemd and
   Athenadria's, the output should be the same. */
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <systemd/sd-device.h>
#include <systemd/sd-event.h>

static long ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static int ticks;
static int on_tick(sd_event_source *s, uint64_t usec, void *data) { (void)s; (void)usec; ticks += (int)(intptr_t)data; return 0; }
static int on_done(sd_event_source *s, uint64_t usec, void *data) {
    (void)usec; (void)s; return sd_event_exit((sd_event *)data, 7);
}
static int on_device(sd_device_monitor *m, sd_device *d, void *data) { (void)m; (void)d; (void)data; return 0; }

static sd_event *fresh(sd_device_monitor **m, int say) {
    int r = sd_device_monitor_new(m);
    if (say) printf("monitor_new %d\n", r);
    r = sd_device_monitor_filter_add_match_subsystem_devtype(*m, "block", "disk");
    if (say) printf("filter %d\n", r);
    if (say) printf("event before start %s\n", sd_device_monitor_get_event(*m) ? "set" : "none");
    r = sd_device_monitor_start(*m, on_device, NULL);
    if (say) printf("start %d\n", r);
    sd_event *e = sd_device_monitor_get_event(*m);
    if (say) printf("event after start %s\n", e ? "set" : "none");
    return e;
}

int main(void) {
    sd_device_monitor *m = NULL;
    sd_event *e = fresh(&m, 1);
    if (!e) return 1;
    /* 1: a timer that ends the loop with 7, after ~200 ms */
    long t0 = ms();
    int r = sd_event_add_time_relative(e, NULL, CLOCK_MONOTONIC, 200000, 0, on_done, e);
    printf("add_time %d\n", r);
    r = sd_event_loop(e);
    long took = ms() - t0;
    printf("loop 1 gave %d after %s\n", r, took >= 195 && took < 500 ? "200-450ms" : "WRONG TIME");
    printf("finished: add_time %d, exit %d, loop %d\n",
           sd_event_add_time_relative(e, NULL, CLOCK_MONOTONIC, 1000, 0, NULL, NULL),
           sd_event_exit(e, 1), sd_event_loop(e));
    sd_device_monitor_unref(m);

    /* 2: no callback: the loop ends with userdata as its code */
    e = fresh(&m, 0);
    printf("add_time %d\n", sd_event_add_time_relative(e, NULL, CLOCK_MONOTONIC, 50000, 0, NULL, (void *)(intptr_t)5));
    printf("loop 2 gave %d\n", sd_event_loop(e));
    sd_device_monitor_unref(m);

    /* 3: two ticks first (each adds its userdata), then the end */
    e = fresh(&m, 0);
    ticks = 0;
    sd_event_source *s1 = NULL;
    r = sd_event_add_time_relative(e, &s1, CLOCK_MONOTONIC, 20000, 1, on_tick, (void *)(intptr_t)10);
    printf("add_time %d, source %s\n", r, s1 ? "given" : "none");
    sd_event_add_time_relative(e, NULL, CLOCK_MONOTONIC, 40000, 1, on_tick, (void *)(intptr_t)32);
    sd_event_add_time_relative(e, NULL, CLOCK_MONOTONIC, 150000, 1, on_done, e);
    r = sd_event_loop(e);
    printf("loop 3 gave %d, ticks %d\n", r, ticks);
    sd_device_monitor_unref(m);
    return 0;
}
