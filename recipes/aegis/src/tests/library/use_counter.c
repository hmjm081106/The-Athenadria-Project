/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* Calls libcounter.so.1 (made by Aegis) the C way, linked normally and
   through dlvsym, from several threads at once. */
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include <dlfcn.h>
long counter_add(long, long);
int counter_bump(int);
int counter_is_even(int, int);
const char *counter_hello(void);
long counter_length(const char *);
long counter_six(long, long, long, long, long, long);
long counter_call_back(long (*)(long, long), long, long);
long counter_call_six(long (*)(long, long, long, long, long, long));
long counter_sum(int, ...);
long counter_call_eight(long (*)(long, long, long, long, long, long, long, long));
long counter_call_seven(long (*)(long, long, long, long, long, long, long));
static long eight_cb(long a, long b, long c, long d, long e, long f, long g, long h) {
    /* also checks the stack is on 16 bytes, as SSE code in callbacks needs */
    double x[2] __attribute__((aligned(16))) = {1, 2};
    __asm__ volatile("movaps %0, %%xmm0" :: "m"(x));
    return a * 10000000 + b * 1000000 + c * 100000 + d * 10000 + e * 1000 + f * 100 + g * 10 + h;
}
static long seven_cb(long a, long b, long c, long d, long e, long f, long g) {
    double x[2] __attribute__((aligned(16))) = {1, 2};
    __asm__ volatile("movaps %0, %%xmm0" :: "m"(x));
    long base = a * 1000000 + b * 100000 + c * 10000 + d * 1000 + e * 100 + f * 10 + g;
    void *sp; __asm__ volatile("mov %%rsp, %0" : "=r"(sp));
    return base;
}
const char *counter_mixed(const char *, ...);
int counter_format(void *, char *, long, const char *, ...);
extern const unsigned counter_format_number;
extern const int counter_minus;

/* C functions the library calls back */
static long sub_cb(long a, long b) { return a - b; }
static long reenter_cb(long a, long b) { return counter_add(a, b) * 2; }  /* into the library again */
static long six_cb(long a, long b, long c, long d, long e, long f) {
    return a * 100000 + b * 10000 + c * 1000 + d * 100 + e * 10 + f;
}
static long nested_cb(long a, long b) { return counter_call_back(sub_cb, a, b) + 1; }
static void *cb_worker(void *p) {
    for (int i = 0; i < 20000; i++) counter_call_back(reenter_cb, 1, 0);  /* bump inside */
    return p;
}
static long bump_cb(long a, long b) { (void)b; return counter_bump((int)a); }
static void *bump_worker(void *p) {
    for (int i = 0; i < 20000; i++) counter_call_back(bump_cb, 1, 0);
    return p;
}
static unsigned long bits(double d) { unsigned long u; memcpy(&u, &d, 8); return u; }

static void *worker(void *p) {
    for (int i = 0; i < 100000; i++) counter_bump(1);
    return p;
}
int main(void) {
    int bad = 0;
#define CHECK(c) do { if (!(c)) { printf("FAIL %s\n", #c); bad++; } else printf("ok   %s\n", #c); } while (0)
    CHECK(counter_add(2, 40) == 42);
    CHECK(counter_add(-5, 3) == -2);
    CHECK(counter_bump(1) == 101);          /* Count started at 100: DT_INIT ran */
    CHECK(counter_bump(-2) == 99);          /* a negative C int arrives as negative */
    CHECK(counter_is_even(4, 1) == 1);
    CHECK(counter_is_even(4, 0x100) == 1);  /* any non-zero int is true */
    CHECK(counter_is_even(3, 1) == 0);
    CHECK(strcmp(counter_hello(), "hello from Aegis") == 0);
    CHECK(counter_length("Athenadria") == 10);
    CHECK(counter_length(NULL) == 0);
    CHECK(counter_six(1, 2, 3, 4, 5, 6) == 123456);
    void *h = dlopen("libcounter.so.1", RTLD_NOW);
    CHECK(h != NULL);
    if (h) {
        CHECK(dlvsym(h, "counter_add", "COUNTER_1") != NULL);
        CHECK(dlvsym(h, "counter_six", "COUNTER_2") != NULL);
        CHECK(dlvsym(h, "counter_add", "COUNTER_2") == NULL);  /* wrong version */
    }
    /* Calling C back */
    CHECK(counter_call_back(sub_cb, 50, 8) == 42);
    CHECK(counter_call_back(reenter_cb, 20, 1) == 42);     /* C calls the library while in it */
    CHECK(counter_call_back(nested_cb, 50, 9) == 42);      /* two deep */
    CHECK(counter_call_six(six_cb) == 123456);
    CHECK(counter_call_eight(eight_cb) == 12345678);
    CHECK(counter_call_seven(seven_cb) == 1234567);
    /* Variadic */
    CHECK(counter_sum(0) == 0);
    CHECK(counter_sum(3, 10L, 20L, 12L) == 42);
    CHECK(counter_sum(9, 1L, 2L, 3L, 4L, 5L, 6L, 7L, 8L, 9L) == 45);   /* past the registers */
    CHECK(counter_sum(2, -50L, 8L) == -42);
    {
        char want[300];
        snprintf(want, sizeof want, "i-7 l1234567890123 d%ld i5 ", (long)bits(2.5));
        CHECK(strcmp(counter_mixed("ildi", -7, 1234567890123L, 2.5, 5), want) == 0);
        /* ten doubles: two past the xmm registers, mixed with stack ints */
        char got[1000]; snprintf(got, sizeof got, "%s",
            counter_mixed("ddddddddddiiiiii", 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 1, 2, 3, 4, 5, 6));
        char w2[1000] = "";
        for (int i = 1; i <= 10; i++) { char b[64]; snprintf(b, sizeof b, "d%ld ", (long)bits((double)i)); strcat(w2, b); }
        strcat(w2, "i1 i2 i3 i4 i5 i6 ");
        CHECK(strcmp(got, w2) == 0);
        char buf[100];
        int n = counter_format((void *)vsnprintf, buf, sizeof buf, "%s=%d %.1f %ld", "x", 42, 1.5, 7L);
        CHECK(n == 10 && strcmp(buf, "x=42 1.5 7") == 0);
        printf("     format gave %d \"%s\"\n", n, buf);
    }
    /* Exported numbers */
    CHECK(counter_format_number == 242);
    CHECK(counter_minus == -5);
    CHECK(&counter_format_number != NULL);
    if (h) CHECK(*(const unsigned *)dlvsym(h, "counter_format_number", "COUNTER_3") == 242);
    /* Eight threads at once: the lock keeps the count right. */
    int before = counter_bump(0);
    pthread_t t[8];
    for (int i = 0; i < 8; i++) pthread_create(&t[i], NULL, worker, NULL);
    for (int i = 0; i < 8; i++) pthread_join(t[i], NULL);
    CHECK(counter_bump(0) == before + 800000);
    /* Eight threads, each calling C back that calls the library again */
    before = counter_bump(0);
    for (int i = 0; i < 8; i++) pthread_create(&t[i], NULL, bump_worker, NULL);
    pthread_t t2[4];
    for (int i = 0; i < 4; i++) pthread_create(&t2[i], NULL, cb_worker, NULL);
    for (int i = 0; i < 8; i++) pthread_join(t[i], NULL);
    for (int i = 0; i < 4; i++) pthread_join(t2[i], NULL);
    CHECK(counter_bump(0) == before + 160000);
    printf("%s\n", bad ? "SOME FAILED" : "ALL PASSED");
    return bad != 0;
}
