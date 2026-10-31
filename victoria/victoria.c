/*
 * Victoria - Athenadria's init system.  Companion to Minerva.
 *
 * Milestone 2: a real service supervisor.
 *   - reads service definitions from /etc/victoria/sv/<name>.conf
 *   - starts them, each in its own process group
 *   - tracks state, respawns crashers with a backoff, reaps orphans
 *   - exposes live state over a control socket (/run/victoria/control.sock),
 *     including a `json` verb that the minerva3d overlay will later read
 *   - stops everything cleanly and powers off
 *   - per-service user/groups/env/rlimits/tty + ExecStartPre; the mutating
 *     control-socket verbs (start/stop/restart) are root-only
 *
 * Built static, so it carries no library baggage into early boot.
 * The whole thing runs off one signalfd + poll() loop - no threads.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/resource.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>

#define SV_DIR    "/etc/victoria/sv"
#define SOCK_PATH "/run/victoria/control.sock"
#define PROOF_RC  "/etc/rc.proof"
#define SHELL     "/bin/bash"
#define MAX_SVC   64
#define RESPAWN_BACKOFF 1   /* seconds between respawns */
#define KILL_GRACE      3   /* seconds from SIGTERM to SIGKILL */

enum state { ST_STOPPED, ST_RUNNING, ST_FINISHED, ST_FAILED, ST_RESTARTING };

typedef struct {
    char   name[64];
    char   command[512];
    int    respawn;         /* respawn on exit? */
    pid_t  pid;
    enum   state state;
    int    restarts;
    int    last_rc;         /* exit code, or 128+signo */
    int    want_down;       /* operator stopped it; do not respawn */
    time_t restart_at;      /* when to respawn (ST_RESTARTING) */
    time_t kill_at;         /* SIGKILL deadline after a SIGTERM (0 = none) */
    char   needs[8][64];    /* services that must start before this one */
    int    nneeds;
    char   user[64];        /* drop to this user before exec (empty = root) */
    char   group[64];       /* primary group override (empty = the user's own) */
    char   groups[8][64];   /* supplementary groups */
    int    ngroups;
    char   envv[16][256];   /* KEY=VALUE pairs to set in the child */
    int    nenvv;
    char   pre[8][512];     /* ExecStartPre commands, run as root */
    int    npre;
    char   tty[64];         /* controlling tty (empty = /dev/console) */
    int    have_rtprio, rtprio;
    int    have_memlock;
    long   memlock;         /* bytes, or -1 for RLIM_INFINITY */
} service;

static service svc[MAX_SVC];
static int     nsvc = 0;
static int     shutting_down = 0;
static pid_t   console_pid = -1;   /* the proof/login shell, if any */

/* ---- small helpers ------------------------------------------------------ */

static double julian_date(void) { return 2440587.5 + (double)time(NULL) / 86400.0; }

static const char *state_name(const service *s) {
    switch (s->state) {
        case ST_STOPPED:    return "stopped";
        case ST_RUNNING:    return "running";
        case ST_FINISHED:   return "finished";
        case ST_FAILED:     return "failed";
        case ST_RESTARTING: return "restarting";
    }
    return "?";
}

static void mount_one(const char *src, const char *tgt, const char *fs,
                      unsigned long flags, const char *data) {
    mkdir(tgt, 0755);
    if (mount(src, tgt, fs, flags, data) != 0 && errno != EBUSY)
        fprintf(stderr, "victoria: mount %s on %s: %s\n", fs, tgt, strerror(errno));
}

static void take_console(void) {
    int fd = open("/dev/console", O_RDWR | O_NOCTTY);
    if (fd < 0) return;
    dup2(fd, 0); dup2(fd, 1); dup2(fd, 2);
    if (fd > 2) close(fd);
}

/* Children must not inherit Victoria's blocked signal mask (SIGTERM etc.
 * stay blocked across execve, which would make services unkillable). */
static void child_default_signals(void) {
    sigset_t empty;
    sigemptyset(&empty);
    sigprocmask(SIG_SETMASK, &empty, NULL);
}

static void banner(int is_pid1) {
    printf("\n  ================================================\n");
    printf("    VICTORIA  -  Athenadria init%s\n",
           is_pid1 ? " (pid 1)" : " (TEST, not pid 1)");
    printf("    companion to Minerva\n");
    printf("    JD %.5f\n", julian_date());
    printf("  ================================================\n\n");
    fflush(stdout);
}

static service *find_svc(const char *name) {
    for (int i = 0; i < nsvc; i++)
        if (strcmp(svc[i].name, name) == 0) return &svc[i];
    return NULL;
}

/* ---- service definitions ------------------------------------------------ */

static void trim(char *s) {
    char *e = s + strlen(s);
    while (e > s && (e[-1] == '\n' || e[-1] == '\r' || e[-1] == ' ' || e[-1] == '\t')) *--e = 0;
    while (*s == ' ' || *s == '\t') memmove(s, s + 1, strlen(s));
}

static void load_one(const char *path, const char *name) {
    if (nsvc >= MAX_SVC) return;
    FILE *f = fopen(path, "r");
    if (!f) return;
    service *s = &svc[nsvc];
    memset(s, 0, sizeof(*s));
    snprintf(s->name, sizeof(s->name), "%s", name);
    s->pid = -1;
    s->state = ST_STOPPED;
    s->respawn = 0;
    char line[600];
    while (fgets(line, sizeof(line), f)) {
        trim(line);
        if (line[0] == '#' || line[0] == 0) continue;
        char *eq = strchr(line, '=');
        if (!eq) continue;
        *eq = 0;
        char *key = line, *val = eq + 1;
        trim(key); trim(val);
        if (strcmp(key, "command") == 0)
            snprintf(s->command, sizeof(s->command), "%s", val);
        else if (strcmp(key, "respawn") == 0)
            s->respawn = (strcmp(val, "yes") == 0 || strcmp(val, "1") == 0);
        else if (strcmp(key, "needs") == 0) {
            char *tok = strtok(val, " ,");          /* space- or comma-separated */
            while (tok && s->nneeds < 8) {
                snprintf(s->needs[s->nneeds++], 64, "%s", tok);
                tok = strtok(NULL, " ,");
            }
        }
        else if (strcmp(key, "user") == 0)
            snprintf(s->user, sizeof(s->user), "%s", val);
        else if (strcmp(key, "group") == 0)
            snprintf(s->group, sizeof(s->group), "%s", val);
        else if (strcmp(key, "groups") == 0) {
            char *tok = strtok(val, " ,");
            while (tok && s->ngroups < 8) {
                snprintf(s->groups[s->ngroups++], 64, "%s", tok);
                tok = strtok(NULL, " ,");
            }
        }
        else if (strcmp(key, "env") == 0) {
            if (s->nenvv < 16) snprintf(s->envv[s->nenvv++], 256, "%s", val);
        }
        else if (strcmp(key, "pre") == 0) {
            if (s->npre < 8) snprintf(s->pre[s->npre++], 512, "%s", val);
        }
        else if (strcmp(key, "tty") == 0)
            snprintf(s->tty, sizeof(s->tty), "%s", val);
        else if (strcmp(key, "rlimit_rtprio") == 0) {
            s->have_rtprio = 1; s->rtprio = atoi(val);
        }
        else if (strcmp(key, "rlimit_memlock") == 0) {
            s->have_memlock = 1;
            s->memlock = (strcmp(val, "infinity") == 0) ? -1 : atol(val);
        }
    }
    fclose(f);
    if (s->command[0]) nsvc++;
}

static int ends_with(const char *s, const char *suf) {
    size_t a = strlen(s), b = strlen(suf);
    return a >= b && strcmp(s + a - b, suf) == 0;
}

static void load_services(void) {
    const char *dir = getenv("VICTORIA_SV");
    if (!dir || !*dir) dir = SV_DIR;
    DIR *d = opendir(dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (!ends_with(e->d_name, ".conf")) continue;
        char path[512], name[64];
        snprintf(path, sizeof(path), "%s/%s", dir, e->d_name);
        snprintf(name, sizeof(name), "%.*s", (int)(strlen(e->d_name) - 5), e->d_name);
        load_one(path, name);
    }
    closedir(d);
}

/* ---- privilege, environment, tty for a service's child ------------------ */

/* Resolve a user name to uid/gid/home by reading /etc/passwd directly.
 * Victoria is static; getpwnam() would pull in NSS (a dlopen of libnss_files),
 * which has no business in a static PID 1. This box is files-only NSS, so a
 * direct parse is both correct and self-contained. strsep (not strtok) so an
 * empty field - a blank GECOS written `::` - is NOT collapsed; strtok would
 * shift every later field and we'd read the wrong home or uid. */
static int lookup_user(const char *name, uid_t *uid, gid_t *gid,
                       char *home, size_t hcap) {
    FILE *f = fopen("/etc/passwd", "r");
    if (!f) return -1;
    char line[512];
    int found = -1;
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\n")] = 0;
        char *p = line, *fld[7]; int n = 0;
        while (n < 7 && (fld[n] = strsep(&p, ":")) != NULL) n++;
        if (n < 7 || strcmp(fld[0], name) != 0) continue;
        *uid = (uid_t)strtoul(fld[2], NULL, 10);
        *gid = (gid_t)strtoul(fld[3], NULL, 10);
        snprintf(home, hcap, "%s", fld[5]);
        found = 0;
        break;
    }
    fclose(f);
    return found;
}

static int lookup_group(const char *name, gid_t *gid) {
    FILE *f = fopen("/etc/group", "r");
    if (!f) return -1;
    char line[512];
    int found = -1;
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\n")] = 0;
        char *p = line, *fld[4]; int n = 0;
        while (n < 4 && (fld[n] = strsep(&p, ":")) != NULL) n++;
        if (n < 3 || strcmp(fld[0], name) != 0) continue;
        *gid = (gid_t)strtoul(fld[2], NULL, 10);
        found = 0;
        break;
    }
    fclose(f);
    return found;
}

/* Make `tty` the child's controlling terminal. The child has already setsid'd,
 * so it is a session leader with no ctty and TIOCSCTTY takes. Falls back to the
 * console if the tty will not open. */
static void attach_tty(const char *tty) {
    int fd = open(tty, O_RDWR | O_NOCTTY);
    if (fd < 0) { take_console(); return; }
    ioctl(fd, TIOCSCTTY, 1);
    dup2(fd, 0); dup2(fd, 1); dup2(fd, 2);
    if (fd > 2) close(fd);
}

static void set_env_kv(const char *kv) {
    char tmp[256];
    snprintf(tmp, sizeof(tmp), "%s", kv);
    char *eq = strchr(tmp, '=');
    if (!eq) return;
    *eq = 0;
    setenv(tmp, eq + 1, 1);
}

/* RTPRIO/MEMLOCK must be raised while still root, before privileges drop. */
static void apply_rlimits(const service *s) {
    if (s->have_rtprio) {
        struct rlimit r = { (rlim_t)s->rtprio, (rlim_t)s->rtprio };
        if (setrlimit(RLIMIT_RTPRIO, &r) != 0) perror("victoria: rlimit rtprio");
    }
    if (s->have_memlock) {
        struct rlimit r;
        r.rlim_cur = r.rlim_max = (s->memlock < 0) ? RLIM_INFINITY : (rlim_t)s->memlock;
        if (setrlimit(RLIMIT_MEMLOCK, &r) != 0) perror("victoria: rlimit memlock");
    }
}

/* An ExecStartPre step: runs as root, synchronously, before the main command
 * and before any privilege drop. Failures are logged, not fatal. */
static void run_pre(const char *cmd) {
    pid_t p = fork();
    if (p < 0) { perror("victoria: fork pre"); return; }
    if (p == 0) {
        child_default_signals();
        execl(SHELL, "sh", "-c", cmd, (char *)NULL);
        _exit(127);
    }
    int st;
    waitpid(p, &st, 0);
    int rc = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
    if (rc != 0) fprintf(stderr, "victoria: pre exited %d: %s\n", rc, cmd);
}

/* Drop to the service's user: supplementary groups, then gid, then uid - in
 * that order, because setgroups/setgid need the privilege setuid gives away.
 * Returns -1 if the user or primary group is unknown, so the caller refuses
 * the exec rather than silently running a service as root. */
static int drop_privs(const service *s) {
    if (!s->user[0]) return 0;                 /* no user= : stay root */
    uid_t uid; gid_t gid; char home[256];
    if (lookup_user(s->user, &uid, &gid, home, sizeof(home)) != 0) {
        fprintf(stderr, "victoria: %s: unknown user '%s'\n", s->name, s->user);
        return -1;
    }
    if (s->group[0]) {
        gid_t g;
        if (lookup_group(s->group, &g) == 0) gid = g;
        else fprintf(stderr, "victoria: %s: unknown group '%s'\n", s->name, s->group);
    }
    gid_t supp[9];
    int n = 0;
    supp[n++] = gid;
    for (int i = 0; i < s->ngroups && n < 9; i++) {
        gid_t g;
        if (lookup_group(s->groups[i], &g) == 0) supp[n++] = g;
        else fprintf(stderr, "victoria: %s: unknown group '%s'\n", s->name, s->groups[i]);
    }
    /* Fatal: if we cannot replace root's supplementary groups we must NOT go
     * on to drop uid, or the service would run as the user yet keep root's
     * groups. Refuse the exec instead. */
    if (setgroups(n, supp) != 0) { perror("victoria: setgroups"); return -1; }
    if (setgid(gid) != 0) { perror("victoria: setgid"); return -1; }
    if (setuid(uid) != 0) { perror("victoria: setuid"); return -1; }
    setenv("HOME", home, 1);
    setenv("USER", s->user, 1);
    setenv("LOGNAME", s->user, 1);
    return 0;
}

/* ---- starting / stopping ------------------------------------------------ */

static void start_service(service *s) {
    s->want_down = 0;
    s->kill_at = 0;
    pid_t pid = fork();
    if (pid < 0) { fprintf(stderr, "victoria: fork %s: %s\n", s->name, strerror(errno)); return; }
    if (pid == 0) {
        setsid();                 /* own session + process group (pgid == pid) */
        child_default_signals();
        if (s->tty[0]) attach_tty(s->tty);   /* desktop/getty: a real VT */
        else           take_console();       /* default: output -> console */
        for (int i = 0; i < s->nenvv; i++) set_env_kv(s->envv[i]);
        apply_rlimits(s);                     /* raise rlimits while still root */
        for (int i = 0; i < s->npre; i++) run_pre(s->pre[i]);  /* ExecStartPre, root */
        if (drop_privs(s) != 0) _exit(126);   /* unknown user/group: refuse */
        execl(SHELL, "sh", "-c", s->command, (char *)NULL);
        _exit(127);
    }
    s->pid = pid;
    s->state = ST_RUNNING;
    s->restart_at = 0;
    printf("victoria: started %-12s pid %d\n", s->name, pid);
    fflush(stdout);
}

/* SIGTERM the whole process group, arm the SIGKILL deadline. */
static void stop_service(service *s) {
    s->want_down = 1;
    if (s->pid > 0 && (s->state == ST_RUNNING || s->state == ST_RESTARTING)) {
        kill(-s->pid, SIGTERM);
        s->kill_at = time(NULL) + KILL_GRACE;
    } else {
        s->state = ST_STOPPED;
    }
}

static int running_count(void) {
    int n = 0;
    for (int i = 0; i < nsvc; i++)
        if (svc[i].state == ST_RUNNING || svc[i].state == ST_RESTARTING) n++;
    return n;
}

/* ---- reaping ------------------------------------------------------------ */

static void on_child_exit(pid_t pid, int status) {
    int rc = WIFEXITED(status) ? WEXITSTATUS(status)
           : WIFSIGNALED(status) ? 128 + WTERMSIG(status) : -1;

    if (pid == console_pid) {
        console_pid = -1;
        return;   /* handled by caller: triggers shutdown */
    }
    for (int i = 0; i < nsvc; i++) {
        service *s = &svc[i];
        if (s->pid != pid) continue;
        s->last_rc = rc;
        s->pid = -1;
        s->kill_at = 0;
        if (s->want_down) {
            s->state = ST_STOPPED;
        } else if (s->respawn) {
            s->restarts++;
            s->state = ST_RESTARTING;
            s->restart_at = time(NULL) + RESPAWN_BACKOFF;
        } else {
            s->state = (rc == 0) ? ST_FINISHED : ST_FAILED;
        }
        return;
    }
    /* unknown pid == reparented orphan; already reaped, nothing to do */
}

/* returns 1 if the console/proof shell died */
static int reap_all(void) {
    int console_died = 0;
    for (;;) {
        int status;
        pid_t w = waitpid(-1, &status, WNOHANG);
        if (w <= 0) break;
        if (w == console_pid) console_died = 1;
        on_child_exit(w, status);
    }
    return console_died;
}

/* ---- shutdown ----------------------------------------------------------- */

static void begin_shutdown(void) {
    if (shutting_down) return;
    shutting_down = 1;
    printf("\nvictoria: shutting down - stopping services.\n");
    fflush(stdout);
    for (int i = 0; i < nsvc; i++)
        if (svc[i].state == ST_RUNNING || svc[i].state == ST_RESTARTING)
            stop_service(&svc[i]);
}

static void power_off(void) {
    printf("victoria: all services down - powering off.\n");
    fflush(stdout);
    sync();
    reboot(RB_POWER_OFF);
}

/* ---- control socket ----------------------------------------------------- */

/* The control socket path. Overridable with VICTORIA_SOCK so an unprivileged
 * instance can put it somewhere writable. */
static const char *sock_path(void) {
    const char *s = getenv("VICTORIA_SOCK");
    return (s && *s) ? s : SOCK_PATH;
}

static int make_control_socket(void) {
    const char *path = sock_path();
    char dir[256];
    snprintf(dir, sizeof(dir), "%s", path);
    char *slash = strrchr(dir, '/');
    if (slash) { *slash = 0; mkdir(dir, 0755); }
    unlink(path);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) { perror("victoria: socket"); return -1; }
    struct sockaddr_un a;
    memset(&a, 0, sizeof(a));
    a.sun_family = AF_UNIX;
    snprintf(a.sun_path, sizeof(a.sun_path), "%s", path);
    if (bind(fd, (struct sockaddr *)&a, sizeof(a)) < 0) { perror("victoria: bind"); close(fd); return -1; }
    if (listen(fd, 8) < 0) { perror("victoria: listen"); close(fd); return -1; }
    /* Who may connect at all. Default perms are 0755 from umask, and a unix
     * connect() needs write, so that would lock out every non-root reader -
     * including the minerva3d overlay and victoria-online, which run as the
     * desktop user. Give the socket to root:wheel 0660: root and admins can
     * read status/json; nobody else can even connect. The mutating verbs stay
     * SO_PEERCRED root-only on top (handle_control). If we are not root (a
     * dev/overlay instance) the chown fails and we fall back to an open socket,
     * which is fine - that instance only supervises its own services. */
    gid_t wheel;
    if (lookup_group("wheel", &wheel) == 0 && chown(path, 0, wheel) == 0)
        chmod(path, 0660);
    else
        chmod(path, 0666);
    return fd;
}

static void json_escape(const char *in, char *out, size_t cap) {
    size_t j = 0;
    for (size_t i = 0; in[i] && j + 2 < cap; i++) {
        char c = in[i];
        if (c == '"' || c == '\\') { out[j++] = '\\'; out[j++] = c; }
        else if (c == '\n') { out[j++] = '\\'; out[j++] = 'n'; }
        else out[j++] = c;
    }
    out[j] = 0;
}

static void write_status(int fd) {
    char buf[8192];
    int n = snprintf(buf, sizeof(buf),
                     "%-14s %-11s %-6s %-8s %s\n",
                     "NAME", "STATE", "PID", "RESTARTS", "COMMAND");
    for (int i = 0; i < nsvc && n < (int)sizeof(buf) - 256; i++) {
        service *s = &svc[i];
        char pids[16];
        if (s->pid > 0) snprintf(pids, sizeof(pids), "%d", s->pid);
        else            snprintf(pids, sizeof(pids), "-");
        n += snprintf(buf + n, sizeof(buf) - n, "%-14s %-11s %-6s %-8d %s\n",
                      s->name, state_name(s), pids, s->restarts, s->command);
    }
    (void)write(fd, buf, n);
}

static void write_json(int fd) {
    char buf[8192];
    int n = snprintf(buf, sizeof(buf), "[");
    for (int i = 0; i < nsvc && n < (int)sizeof(buf) - 512; i++) {
        service *s = &svc[i];
        char esc[1024];
        json_escape(s->command, esc, sizeof(esc));
        n += snprintf(buf + n, sizeof(buf) - n,
            "%s{\"name\":\"%s\",\"state\":\"%s\",\"pid\":%d,\"restarts\":%d,\"command\":\"%s\"}",
            i ? "," : "", s->name, state_name(s), s->pid > 0 ? s->pid : 0, s->restarts, esc);
    }
    n += snprintf(buf + n, sizeof(buf) - n, "]\n");
    (void)write(fd, buf, n);
}

static void handle_control(int lfd) {
    int fd = accept(lfd, NULL, NULL);
    if (fd < 0) return;
    /* Short, so a peer that connects and never sends cannot stall the PID 1
     * event loop (reaping, respawns). Real clients send the command at once. */
    struct timeval tv = { .tv_sec = 0, .tv_usec = 500000 };
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    /* Who is on the other end? Mutating verbs are gated on this below. */
    struct ucred peer;
    socklen_t plen = sizeof(peer);
    int have_peer = (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &plen) == 0);
    uid_t owner = getuid();   /* 0 when Victoria is PID 1 */

    char line[256];
    ssize_t r = recv(fd, line, sizeof(line) - 1, 0);
    if (r <= 0) { close(fd); return; }
    line[r] = 0;
    char *nl = strchr(line, '\n'); if (nl) *nl = 0;

    char *cmd = strtok(line, " ");
    char *arg = cmd ? strtok(NULL, " ") : NULL;
    if (!cmd) { close(fd); return; }

    /* start/stop/restart actually drive the init, so they are root-only - or
     * the user Victoria itself runs as, so a dev/overlay instance can still
     * control its own services. status and json stay open: the minerva3d
     * overlay and victoria-online read them unprivileged. */
    int mutator = (strcmp(cmd, "stop") == 0 || strcmp(cmd, "start") == 0 ||
                   strcmp(cmd, "restart") == 0);
    if (mutator && !(have_peer && (peer.uid == 0 || peer.uid == owner))) {
        const char *m = "err: permission denied (root only)\n";
        (void)write(fd, m, strlen(m));
        close(fd);
        return;
    }

    if (strcmp(cmd, "status") == 0) {
        write_status(fd);
    } else if (strcmp(cmd, "json") == 0) {
        write_json(fd);
    } else if (strcmp(cmd, "stop") == 0 && arg) {
        service *s = find_svc(arg);
        if (!s) { (void)write(fd, "err: no such service\n", 21); }
        else { stop_service(s); (void)write(fd, "ok\n", 3); }
    } else if (strcmp(cmd, "start") == 0 && arg) {
        service *s = find_svc(arg);
        if (!s) { (void)write(fd, "err: no such service\n", 21); }
        else if (s->state == ST_RUNNING) { (void)write(fd, "ok (already running)\n", 21); }
        else { start_service(s); (void)write(fd, "ok\n", 3); }
    } else if (strcmp(cmd, "restart") == 0 && arg) {
        service *s = find_svc(arg);
        if (!s) { (void)write(fd, "err: no such service\n", 21); }
        else { s->respawn = s->respawn; stop_service(s); s->want_down = 0; start_service(s); (void)write(fd, "ok\n", 3); }
    } else {
        (void)write(fd, "err: unknown command\n", 21);
    }
    close(fd);
}

/* ---- the proof / console shell ------------------------------------------ */

/* Is `flag` present on the kernel command line as a whitespace-delimited token? */
static int cmdline_has(const char *flag) {
    FILE *f = fopen("/proc/cmdline", "r");
    if (!f) return 0;
    char buf[1024];
    size_t n = fread(buf, 1, sizeof(buf) - 1, f);
    fclose(f);
    buf[n] = 0;
    size_t fl = strlen(flag);
    for (char *p = strstr(buf, flag); p; p = strstr(p + 1, flag)) {
        char before = (p == buf) ? ' ' : p[-1];
        char after = p[fl];
        if ((before == ' ' || before == '\t') &&
            (after == ' ' || after == '\t' || after == '\n' || after == 0))
            return 1;
    }
    return 0;
}

static void spawn_console(int proof_mode) {
    pid_t pid = fork();
    if (pid < 0) { perror("victoria: fork console"); return; }
    if (pid == 0) {
        setsid();
        child_default_signals();
        take_console();
        ioctl(0, TIOCSCTTY, 1);
        if (proof_mode) execl(SHELL, "bash", PROOF_RC, (char *)NULL);
        else            execl(SHELL, "-bash", (char *)NULL);
        _exit(127);
    }
    console_pid = pid;
}

static int svc_index(const char *name) {
    for (int i = 0; i < nsvc; i++)
        if (strcmp(svc[i].name, name) == 0) return i;
    return -1;
}

/* Start services so each starts after the services named in its `needs`.
 * This controls ORDER (dbus before elogind); readiness of a started process
 * is the service's own concern. A cycle or dangling need starts the rest as-is
 * rather than hanging. */
static void start_in_order(void) {
    int started[MAX_SVC] = {0};
    int left = nsvc;
    while (left > 0) {
        int progress = 0;
        for (int i = 0; i < nsvc; i++) {
            if (started[i]) continue;
            int ready = 1;
            for (int k = 0; k < svc[i].nneeds; k++) {
                int j = svc_index(svc[i].needs[k]);
                if (j >= 0 && !started[j]) { ready = 0; break; }
            }
            if (ready) { start_service(&svc[i]); started[i] = 1; left--; progress = 1; }
        }
        if (!progress) {   /* a cycle or a dangling need: start the rest as-is */
            for (int i = 0; i < nsvc; i++)
                if (!started[i]) { start_service(&svc[i]); started[i] = 1; left--; }
        }
    }
}

/* ---- main --------------------------------------------------------------- */

int main(void) {
    int is_pid1 = (getpid() == 1);
    prctl(PR_SET_NAME, "victoria", 0, 0, 0);

    setenv("PATH", "/bin:/sbin:/usr/bin:/usr/sbin", 1);
    setenv("HOME", "/", 0);
    setenv("TERM", "linux", 0);

    /* Only a real PID 1 mounts the early filesystems and owns the console.
     * Run as an ordinary process (for development, or to drive the overlay),
     * these would just fail with EPERM, so skip them. */
    if (is_pid1) {
        mount_one("proc", "/proc", "proc", MS_NOSUID | MS_NOEXEC | MS_NODEV, NULL);
        mount_one("sys",  "/sys",  "sysfs", MS_NOSUID | MS_NOEXEC | MS_NODEV, NULL);
        mount_one("cgroup2", "/sys/fs/cgroup", "cgroup2", MS_NOSUID | MS_NOEXEC | MS_NODEV, NULL);
        mount_one("dev",  "/dev",  "devtmpfs", MS_NOSUID, "mode=0755");
        take_console();
        mount_one("run",  "/run",  "tmpfs", MS_NOSUID | MS_NODEV, "mode=0755");
        mount_one("tmp",  "/tmp",  "tmpfs", MS_NOSUID | MS_NODEV, "mode=1777");
    }

    banner(is_pid1);

    /* Block the signals we want to receive via signalfd. */
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGCHLD);
    sigaddset(&mask, SIGTERM);
    sigaddset(&mask, SIGINT);
    sigprocmask(SIG_BLOCK, &mask, NULL);
    int sfd = signalfd(-1, &mask, SFD_CLOEXEC | SFD_NONBLOCK);

    int lfd = make_control_socket();

    load_services();
    printf("victoria: %d service(s) defined; starting them (in needs order).\n", nsvc);
    start_in_order();

    /* The console shell is for a real boot; an unprivileged/overlay instance
     * sets VICTORIA_NO_CONSOLE and just supervises + serves its socket. */
    if (getenv("VICTORIA_NO_CONSOLE") == NULL) {
        int proof_mode = (access(PROOF_RC, R_OK) == 0);
        /* A real PID 1 must NOT drop a passwordless root shell on the console.
         * Spawn the interactive console only for the proof harness, a non-PID-1
         * dev run, or an explicit `victoria.rescue` boot. A normal boot reaches
         * a shell through the desktop (tty1) and the login getty (tty2). */
        if (proof_mode || !is_pid1 || cmdline_has("victoria.rescue"))
            spawn_console(proof_mode);
    }

    /* Event loop: signals + control socket, with a timeout for the soonest
     * pending respawn or SIGKILL deadline. */
    for (;;) {
        time_t now = time(NULL);
        time_t next = 0;  /* 0 == no deadline */
        for (int i = 0; i < nsvc; i++) {
            if (svc[i].state == ST_RESTARTING && svc[i].restart_at)
                if (!next || svc[i].restart_at < next) next = svc[i].restart_at;
            if (svc[i].kill_at)
                if (!next || svc[i].kill_at < next) next = svc[i].kill_at;
        }
        int timeout = -1;
        if (next) { timeout = (int)((next - now) * 1000); if (timeout < 0) timeout = 0; }

        struct pollfd pfd[2] = {
            { .fd = sfd, .events = POLLIN },
            { .fd = lfd, .events = POLLIN },
        };
        int np = (lfd >= 0) ? 2 : 1;
        int r = poll(pfd, np, timeout);

        if (r > 0) {
            if (pfd[0].revents & POLLIN) {
                struct signalfd_siginfo si;
                while (read(sfd, &si, sizeof(si)) == (ssize_t)sizeof(si)) {
                    if (si.ssi_signo == SIGCHLD) {
                        if (reap_all() && !shutting_down) begin_shutdown();
                    } else if (si.ssi_signo == SIGTERM || si.ssi_signo == SIGINT) {
                        begin_shutdown();
                    }
                }
            }
            if (np > 1 && (pfd[1].revents & POLLIN)) handle_control(lfd);
        }

        /* timers: respawn due services, enforce SIGKILL deadlines */
        now = time(NULL);
        for (int i = 0; i < nsvc; i++) {
            service *s = &svc[i];
            if (s->kill_at && now >= s->kill_at && s->pid > 0) {
                kill(-s->pid, SIGKILL);
                s->kill_at = 0;
            }
            if (!shutting_down && s->state == ST_RESTARTING && s->restart_at && now >= s->restart_at)
                start_service(s);
        }

        if (shutting_down && running_count() == 0 && console_pid < 0) {
            power_off();
            sleep(2);  /* if poweroff didn't take, loop keeps us as a sane pid1 */
        }
    }
    return 0;
}
