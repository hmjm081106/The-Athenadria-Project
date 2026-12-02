/*
 * lineedit.c -- Athenadria's own line editor. See lineedit.h for the keys.
 *
 * HOW IT WORKS
 *
 * The terminal normally works a line at a time: it collects what you type,
 * echoes it, handles Backspace itself, and only hands the program a whole
 * line after Enter. A line editor turns that off ("raw mode") and gets every
 * key the moment it is pressed. From then on it owns the line: it keeps the
 * text in a buffer, decides what each key does, and redraws the prompt and
 * text itself after every change.
 *
 * Arrow keys and friends arrive as escape sequences, not single bytes: Left
 * is ESC [ D, Delete is ESC [ 3 ~, Ctrl-Left is ESC [ 1 ; 5 D. read_key()
 * turns those into one key code each.
 *
 * Redrawing a line that may wrap over several rows (refresh) works in
 * relative moves only, because the editor never knows its absolute place
 * on the screen: go down to the last row it drew, clear rows on the way
 * back up, print prompt + text, then step back to the cursor's row and
 * column. That is the method of the small "linenoise" editors, written
 * fresh here.
 *
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
#define _DEFAULT_SOURCE
#include "lineedit.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

/* ---- key codes ---------------------------------------------------------- */

/* Plain bytes (letters, Ctrl-letters 1..26, 127) keep their own value;
 * multi-byte keys get codes above 255. */
enum {
    K_NONE = -2,
    K_EOF = -1,
    K_CTRL_A = 1, K_CTRL_B = 2, K_CTRL_C = 3, K_CTRL_D = 4, K_CTRL_E = 5,
    K_CTRL_F = 6, K_CTRL_G = 7, K_CTRL_H = 8, K_TAB = 9, K_LF = 10,
    K_CTRL_K = 11, K_CTRL_L = 12, K_CR = 13, K_CTRL_N = 14, K_CTRL_P = 16,
    K_CTRL_R = 18, K_CTRL_U = 21, K_CTRL_W = 23, K_CTRL_Y = 25, K_ESC = 27,
    K_BACKSPACE = 127,
    K_UP = 1000, K_DOWN, K_LEFT, K_RIGHT, K_HOME, K_END, K_DELETE,
    K_PGUP, K_PGDN, K_WORD_LEFT, K_WORD_RIGHT
};

/* ---- the terminal ------------------------------------------------------- */

static struct termios saved_tio;
static int raw_active = 0;
static int raw_fd = -1;

static void raw_disable(void) {
    if (raw_active) {
        /* TCSADRAIN, never TCSAFLUSH: FLUSH throws away input that has
         * arrived but not been read, which would eat the rest of a
         * multi-line paste. */
        tcsetattr(raw_fd, TCSADRAIN, &saved_tio);
        raw_active = 0;
    }
}

static int raw_enable(int fd) {
    static int registered = 0;
    if (!registered) {
        atexit(raw_disable);            /* never leave the terminal raw */
        registered = 1;
    }
    if (tcgetattr(fd, &saved_tio) < 0)
        return -1;
    struct termios t = saved_tio;
    /* No CR->NL translation, no Ctrl-S/Ctrl-Q flow control, 8-bit clean. */
    t.c_iflag &= ~(tcflag_t)(BRKINT | ICRNL | INPCK | ISTRIP | IXON);
    t.c_cflag |= CS8;
    /* No echo, no line buffering, no Ctrl-V, and no signals from Ctrl-C,
     * Ctrl-\ or Ctrl-Z: at the prompt those are just keys. Output
     * processing stays on, so "\n" still moves to the start of a new row. */
    t.c_lflag &= ~(tcflag_t)(ECHO | ICANON | IEXTEN | ISIG);
    t.c_cc[VMIN] = 1;
    t.c_cc[VTIME] = 0;
    if (tcsetattr(fd, TCSADRAIN, &t) < 0)
        return -1;
    raw_fd = fd;
    raw_active = 1;
    return 0;
}

static int term_cols(int fd) {
    struct winsize ws;
    if (ioctl(fd, TIOCGWINSZ, &ws) == 0 && ws.ws_col > 0)
        return ws.ws_col;
    return 80;
}

/* Terminals that cannot move the cursor get a plain prompt instead. */
static int term_is_dumb(void) {
    const char *t = getenv("TERM");
    return t == NULL || *t == '\0' || strcmp(t, "dumb") == 0 ||
           strcmp(t, "cons25") == 0 || strcmp(t, "emacs") == 0;
}

/* ---- reading keys ------------------------------------------------------- */

/* Bytes read while asking the terminal for the cursor position that turned
 * out to be typed keys; they are handed out again before anything new. */
static unsigned char pushback[64];
static size_t pushback_n = 0;

static void push_back(unsigned char c) {
    if (pushback_n < sizeof pushback)
        pushback[pushback_n++] = c;
}

/* One byte from fd, raw. timeout_ms < 0 waits forever. Returns 1 for a
 * byte, 0 on timeout, -1 at end of input or error. */
static int read_raw(int fd, unsigned char *c, int timeout_ms) {
    if (timeout_ms >= 0) {
        struct pollfd p = { .fd = fd, .events = POLLIN };
        int r;
        do
            r = poll(&p, 1, timeout_ms);
        while (r < 0 && errno == EINTR);
        if (r <= 0)
            return r == 0 ? 0 : -1;
    }
    for (;;) {
        ssize_t n = read(fd, c, 1);
        if (n == 1)
            return 1;
        if (n == 0)
            return -1;
        if (errno != EINTR)
            return -1;
    }
}

static int read_byte(int fd, unsigned char *c, int timeout_ms) {
    if (pushback_n > 0) {
        *c = pushback[0];
        memmove(pushback, pushback + 1, --pushback_n);
        return 1;
    }
    return read_raw(fd, c, timeout_ms);
}

/* How long to wait for the rest of an escape sequence. Over ssh the bytes
 * of one key normally arrive together; a lone ESC times out and is
 * ignored. */
#define ESC_WAIT_MS 80

static int read_key(int fd) {
    unsigned char c;
    if (read_byte(fd, &c, -1) <= 0)
        return K_EOF;
    if (c != K_ESC)
        return c;

    unsigned char c1;
    if (read_byte(fd, &c1, ESC_WAIT_MS) <= 0)
        return K_ESC;

    if (c1 == '[') {
        /* CSI: parameter bytes, then one final byte in 0x40..0x7E. */
        char params[16];
        size_t n = 0;
        unsigned char f;
        for (;;) {
            if (read_byte(fd, &f, ESC_WAIT_MS) <= 0)
                return K_NONE;
            if (f >= 0x40 && f <= 0x7E)
                break;
            if (n < sizeof params - 1)
                params[n++] = (char)f;
        }
        params[n] = '\0';
        /* ";5" = Ctrl, ";3" = Alt held with the key. */
        int mod = strstr(params, ";5") != NULL || strstr(params, ";3") != NULL;
        switch (f) {
        case 'A': return K_UP;
        case 'B': return K_DOWN;
        case 'C': return mod ? K_WORD_RIGHT : K_RIGHT;
        case 'D': return mod ? K_WORD_LEFT : K_LEFT;
        case 'H': return K_HOME;
        case 'F': return K_END;
        case '~':
            switch (atoi(params)) {
            case 1: case 7: return K_HOME;
            case 4: case 8: return K_END;
            case 3:         return K_DELETE;
            case 5:         return K_PGUP;
            case 6:         return K_PGDN;
            default:        return K_NONE;   /* Insert, F-keys, paste marks */
            }
        default:
            return K_NONE;
        }
    }
    if (c1 == 'O') {                    /* SS3: some terminals' arrows/Home/End */
        unsigned char f;
        if (read_byte(fd, &f, ESC_WAIT_MS) <= 0)
            return K_NONE;
        switch (f) {
        case 'A': return K_UP;
        case 'B': return K_DOWN;
        case 'C': return K_RIGHT;
        case 'D': return K_LEFT;
        case 'H': return K_HOME;
        case 'F': return K_END;
        case 'c': return K_WORD_RIGHT;  /* rxvt Ctrl-Right */
        case 'd': return K_WORD_LEFT;   /* rxvt Ctrl-Left */
        default:  return K_NONE;
        }
    }
    if (c1 == 'b' || c1 == 'B')         /* Alt-B */
        return K_WORD_LEFT;
    if (c1 == 'f' || c1 == 'F')         /* Alt-F */
        return K_WORD_RIGHT;
    return K_NONE;                      /* any other Alt-key: ignored */
}

/* The column (1-based) the cursor is in, asked of the terminal, or -1 if it
 * cannot be learned. Only asked when no input is waiting: the answer comes
 * back through the keyboard stream, and pasted text queued in front of it
 * must not be mistaken for it. */
static int cursor_column(int ifd, int ofd) {
    struct pollfd p = { .fd = ifd, .events = POLLIN };
    if (poll(&p, 1, 0) != 0)
        return -1;
    if (write(ofd, "\x1b[6n", 4) != 4)
        return -1;

    unsigned char buf[32];
    size_t n = 0;
    unsigned char c;
    while (n < sizeof buf - 1 && read_raw(ifd, &c, 150) == 1) {
        if (n == 0 && c != K_ESC) {     /* a key typed in the meantime */
            push_back(c);
            continue;
        }
        buf[n++] = c;
        if (c == 'R')
            break;
    }
    buf[n] = '\0';
    int row, col;
    if (n > 0 && sscanf((char *)buf, "\x1b[%d;%dR", &row, &col) == 2)
        return col;
    for (size_t k = 0; k < n; k++)      /* not an answer after all */
        push_back(buf[k]);
    return -1;
}

/* ---- text: UTF-8 aware -------------------------------------------------- */

static int is_cont(unsigned char c) { return (c & 0xC0) == 0x80; }

static size_t prev_char(const char *b, size_t pos) {
    if (pos == 0)
        return 0;
    pos--;
    while (pos > 0 && is_cont((unsigned char)b[pos]))
        pos--;
    return pos;
}

static size_t next_char(const char *b, size_t len, size_t pos) {
    if (pos >= len)
        return len;
    pos++;
    while (pos < len && is_cont((unsigned char)b[pos]))
        pos++;
    return pos;
}

/* Columns taken by n bytes of text: one per character. Escape sequences
 * (colour codes in a prompt) take none. */
static size_t text_width(const char *s, size_t n) {
    size_t w = 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)s[i];
        if (c == K_ESC && i + 1 < n && s[i + 1] == '[') {
            i += 2;
            while (i < n && !((unsigned char)s[i] >= 0x40 && (unsigned char)s[i] <= 0x7E))
                i++;
            continue;
        }
        if (!is_cont(c))
            w++;
    }
    return w;
}

/* ---- growable buffers --------------------------------------------------- */

struct buf {
    char *s;
    size_t len, cap;
};

static void buf_reserve(struct buf *b, size_t extra) {
    if (b->len + extra + 1 <= b->cap)
        return;
    size_t cap = b->cap ? b->cap : 64;
    while (cap < b->len + extra + 1)
        cap *= 2;
    char *n = realloc(b->s, cap);
    if (n == NULL) {
        perror("ash: realloc");
        exit(2);
    }
    b->s = n;
    b->cap = cap;
}

static void buf_add(struct buf *b, const char *s, size_t n) {
    buf_reserve(b, n);
    memcpy(b->s + b->len, s, n);
    b->len += n;
    b->s[b->len] = '\0';
}

static void buf_str(struct buf *b, const char *s) { buf_add(b, s, strlen(s)); }

static void buf_fmt(struct buf *b, const char *fmt, ...) {
    char tmp[64];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(tmp, sizeof tmp, fmt, ap);
    va_end(ap);
    if (n > 0)
        buf_add(b, tmp, (size_t)n < sizeof tmp ? (size_t)n : sizeof tmp - 1);
}

static void write_all(int fd, const char *s, size_t n) {
    while (n > 0) {
        ssize_t w = write(fd, s, n);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return;
        }
        s += w;
        n -= (size_t)w;
    }
}

/* ---- history ------------------------------------------------------------ */

static char **hist = NULL;
static size_t hist_n = 0;
static size_t hist_max = 1000;

void le_history_set_max(size_t max) {
    hist_max = max ? max : 1;
    while (hist_n > hist_max) {
        free(hist[0]);
        memmove(hist, hist + 1, --hist_n * sizeof *hist);
    }
}

int le_history_add(const char *line) {
    if (line == NULL || *line == '\0')
        return 0;
    if (hist_n > 0 && strcmp(hist[hist_n - 1], line) == 0)
        return 0;
    if (hist_n == hist_max) {
        free(hist[0]);
        memmove(hist, hist + 1, --hist_n * sizeof *hist);
    }
    char **grown = realloc(hist, (hist_n + 1) * sizeof *hist);
    char *copy = strdup(line);
    if (grown == NULL || copy == NULL) {
        free(copy);
        if (grown != NULL)
            hist = grown;
        return 0;
    }
    hist = grown;
    hist[hist_n++] = copy;
    return 1;
}

int le_history_load(const char *path) {
    FILE *f = fopen(path, "r");
    if (f == NULL)
        return errno == ENOENT ? 0 : -1;
    char *line = NULL;
    size_t cap = 0;
    ssize_t n;
    size_t lines = 0;
    while ((n = getline(&line, &cap, f)) >= 0) {
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r'))
            line[--n] = '\0';
        lines++;
        le_history_add(line);
    }
    free(line);
    fclose(f);

    /* Over the limit: keep only the newest entries. Written beside the
     * file and renamed over it, so a crash halfway never leaves it cut. */
    if (lines > hist_max) {
        size_t plen = strlen(path);
        char *tmp = malloc(plen + 5);
        if (tmp == NULL)
            return -1;
        memcpy(tmp, path, plen);
        memcpy(tmp + plen, ".new", 5);
        int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd < 0) {
            free(tmp);
            return -1;
        }
        for (size_t i = 0; i < hist_n; i++) {
            write_all(fd, hist[i], strlen(hist[i]));
            write_all(fd, "\n", 1);
        }
        int ok = fsync(fd) == 0;
        close(fd);
        if (!ok || rename(tmp, path) != 0) {
            unlink(tmp);
            free(tmp);
            return -1;
        }
        free(tmp);
    }
    return 0;
}

int le_history_append(const char *path, const char *line) {
    int fd = open(path, O_WRONLY | O_APPEND | O_CREAT, 0600);
    if (fd < 0)
        return -1;
    struct buf b = { 0 };
    buf_str(&b, line);
    buf_add(&b, "\n", 1);
    write_all(fd, b.s, b.len);          /* one write: lines never interleave */
    free(b.s);
    close(fd);
    return 0;
}

/* ---- the editor --------------------------------------------------------- */

struct editor {
    int ifd, ofd;
    const char *prompt;
    size_t prompt_w;
    struct buf line;        /* the text being edited */
    size_t pos;             /* cursor, a byte offset on a character boundary */
    size_t old_cursor;      /* cursor's column count at the last redraw */
    size_t max_rows;        /* most rows this line has used on screen */
};

static char *kill_buf = NULL;

static void set_line(struct editor *e, const char *s) {
    e->line.len = 0;
    buf_reserve(&e->line, 0);
    e->line.s[0] = '\0';
    buf_str(&e->line, s);
    e->pos = e->line.len;
}

static void insert_text(struct editor *e, const char *s, size_t n) {
    buf_reserve(&e->line, n);
    memmove(e->line.s + e->pos + n, e->line.s + e->pos, e->line.len - e->pos + 1);
    memcpy(e->line.s + e->pos, s, n);
    e->line.len += n;
    e->pos += n;
}

static void delete_range(struct editor *e, size_t from, size_t to) {
    if (to <= from)
        return;
    memmove(e->line.s + from, e->line.s + to, e->line.len - to + 1);
    e->line.len -= to - from;
    if (e->pos > to)
        e->pos -= to - from;
    else if (e->pos > from)
        e->pos = from;
}

static void kill_range(struct editor *e, size_t from, size_t to) {
    if (to <= from)
        return;
    free(kill_buf);
    kill_buf = strndup(e->line.s + from, to - from);
    delete_range(e, from, to);
}

/* Redraw prompt + text, wrapping over as many rows as it needs, and leave
 * the cursor at byte `pos`. Used for the search display too, which passes
 * its own prompt and text. */
static void refresh_with(struct editor *e, const char *prompt, size_t prompt_w,
                         const char *text, size_t len, size_t pos) {
    size_t cols = (size_t)term_cols(e->ofd);
    size_t cur = prompt_w + text_width(text, pos);
    size_t end = prompt_w + text_width(text, len);
    size_t rows = (end + cols - 1) / cols;
    if (rows == 0)
        rows = 1;
    size_t old_rows = e->max_rows;
    size_t old_row = (e->old_cursor + cols) / cols;   /* 1-based row of old cursor */
    if (rows > e->max_rows)
        e->max_rows = rows;

    struct buf o = { 0 };
    /* Down to the last row drawn last time, then clear upwards. */
    if (old_rows > old_row)
        buf_fmt(&o, "\x1b[%zuB", old_rows - old_row);
    for (size_t r = 1; r < old_rows; r++)
        buf_str(&o, "\r\x1b[0K\x1b[1A");
    buf_str(&o, "\r\x1b[0K");

    buf_str(&o, prompt);
    buf_add(&o, text, len);

    /* Text that ends exactly at the right edge leaves the terminal's cursor
     * parked past the last column; step onto the next row explicitly. */
    if (pos == len && cur > 0 && cur % cols == 0) {
        buf_str(&o, "\n\r");
        rows++;
        if (rows > e->max_rows)
            e->max_rows = rows;
    }

    /* Back up to the cursor's row and column. */
    size_t cur_row = (cur + cols) / cols;
    if (rows > cur_row)
        buf_fmt(&o, "\x1b[%zuA", rows - cur_row);
    buf_str(&o, "\r");
    if (cur % cols > 0)
        buf_fmt(&o, "\x1b[%zuC", cur % cols);

    e->old_cursor = cur;
    write_all(e->ofd, o.s, o.len);
    free(o.s);
}

static void refresh(struct editor *e) {
    refresh_with(e, e->prompt, e->prompt_w, e->line.s, e->line.len, e->pos);
}

/* Forget where the last drawing was: the next refresh starts on the row the
 * cursor is on now. Used after printing something below the line. */
static void forget_screen(struct editor *e) {
    e->old_cursor = 0;
    e->max_rows = 0;
}

/* A "word" for Alt-B/F and Ctrl-arrows: letters, digits, and any non-ASCII
 * character, as readline counts it. */
static int is_word_char(unsigned char c) { return isalnum(c) || c >= 0x80; }

static size_t word_left(const char *b, size_t pos) {
    while (pos > 0 && !is_word_char((unsigned char)b[pos - 1]))
        pos--;
    while (pos > 0 && is_word_char((unsigned char)b[pos - 1]))
        pos--;
    return pos;
}

static size_t word_right(const char *b, size_t len, size_t pos) {
    while (pos < len && !is_word_char((unsigned char)b[pos]))
        pos++;
    while (pos < len && is_word_char((unsigned char)b[pos]))
        pos++;
    return pos;
}

/* ---- Tab completion: file names ------------------------------------------ */

static int is_break(char c) { return c == ' ' || c == '\t' || strchr(";|&<>()", c) != NULL; }

/* Characters a shell would read specially, so a completed name gets a
 * backslash in front of them: `My File` completes as `My\ File`. */
static int needs_escape(char c) { return strchr(" \t\\'\"$`&;|<>()*?[]#{}!", c) != NULL; }

static int cmp_str(const void *a, const void *b) {
    return strcmp(*(char *const *)a, *(char *const *)b);
}

static void list_matches(struct editor *e, char **m, size_t n) {
    struct buf o = { 0 };
    buf_str(&o, "\n");
    if (n > 300) {
        buf_fmt(&o, "(%zu possibilities - type more first)\n", n);
    } else {
        size_t cols = (size_t)term_cols(e->ofd);
        size_t widest = 0;
        for (size_t i = 0; i < n; i++) {
            size_t w = text_width(m[i], strlen(m[i]));
            if (w > widest)
                widest = w;
        }
        size_t colw = widest + 2;
        size_t ncols = cols / colw ? cols / colw : 1;
        size_t nrows = (n + ncols - 1) / ncols;
        for (size_t r = 0; r < nrows; r++) {
            for (size_t c = 0; c < ncols; c++) {
                size_t i = c * nrows + r;   /* down the columns, like ls */
                if (i >= n)
                    continue;
                buf_str(&o, m[i]);
                if (c + 1 < ncols && (c + 1) * nrows + r < n)
                    for (size_t pad = text_width(m[i], strlen(m[i])); pad < colw; pad++)
                        buf_add(&o, " ", 1);
            }
            buf_str(&o, "\n");
        }
    }
    write_all(e->ofd, o.s, o.len);
    free(o.s);
}

/* Complete the word before the cursor as a file name. `again` is set when
 * the previous key was also Tab: then an ambiguous word lists its choices. */
static void complete(struct editor *e, int again) {
    char *b = e->line.s;

    /* The word: back to the previous unescaped blank or operator. */
    size_t ws = e->pos;
    while (ws > 0) {
        size_t bs = 0;
        while (ws - 1 >= bs + 1 && b[ws - 2 - bs] == '\\')
            bs++;
        if (is_break(b[ws - 1]) && bs % 2 == 0)
            break;
        ws--;
    }

    /* What the word means, with quoting removed. */
    struct buf w = { 0 };
    char quote = 0;
    for (size_t i = ws; i < e->pos; i++) {
        char c = b[i];
        if (quote) {
            if (c == quote)
                quote = 0;
            else
                buf_add(&w, &c, 1);
        } else if (c == '\'' || c == '"') {
            quote = c;
        } else if (c == '\\' && i + 1 < e->pos) {
            buf_add(&w, &b[++i], 1);
        } else {
            buf_add(&w, &c, 1);
        }
    }
    buf_reserve(&w, 0);
    w.s[w.len] = '\0';

    /* ~/ looks in the home directory; the text keeps its ~. */
    struct buf look = { 0 };
    const char *home = getenv("HOME");
    if (w.s[0] == '~' && (w.s[1] == '/' || w.s[1] == '\0') && home != NULL) {
        buf_str(&look, home);
        buf_str(&look, w.s + 1);
    } else {
        buf_str(&look, w.s);
    }
    buf_reserve(&look, 0);

    char *slash = strrchr(look.s, '/');
    const char *base = slash ? slash + 1 : look.s;
    struct buf dir = { 0 };
    if (slash == NULL)
        buf_str(&dir, ".");
    else if (slash == look.s)
        buf_str(&dir, "/");
    else
        buf_add(&dir, look.s, (size_t)(slash - look.s));
    size_t blen = strlen(base);

    char **m = NULL;
    size_t n = 0;
    DIR *d = opendir(dir.s);
    if (d != NULL) {
        struct dirent *de;
        while ((de = readdir(d)) != NULL) {
            const char *name = de->d_name;
            if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0)
                continue;
            if (name[0] == '.' && base[0] != '.')
                continue;               /* hidden unless asked for */
            if (strncmp(name, base, blen) != 0)
                continue;
            char **grown = realloc(m, (n + 1) * sizeof *m);
            if (grown == NULL)
                break;
            m = grown;
            m[n++] = strdup(name);
        }
        closedir(d);
    }

    if (n > 0) {
        qsort(m, n, sizeof *m, cmp_str);
        /* The longest beginning every match shares. */
        size_t common = strlen(m[0]);
        for (size_t i = 1; i < n; i++) {
            size_t k = 0;
            while (k < common && m[i][k] == m[0][k])
                k++;
            common = k;
        }
        while (common > blen && is_cont((unsigned char)m[0][common]))
            common--;                   /* never split a character */

        struct buf add = { 0 };
        for (size_t k = blen; k < common; k++) {
            if (!quote && needs_escape(m[0][k]))
                buf_add(&add, "\\", 1);
            buf_add(&add, &m[0][k], 1);
        }
        if (n == 1) {
            struct buf full = { 0 };
            buf_str(&full, dir.s);
            buf_str(&full, "/");
            buf_str(&full, m[0]);
            struct stat st;
            int is_dir = stat(full.s, &st) == 0 && S_ISDIR(st.st_mode);
            free(full.s);
            if (is_dir) {
                buf_str(&add, "/");
            } else {
                if (quote)
                    buf_add(&add, &quote, 1);   /* close the quote */
                buf_str(&add, " ");
            }
        }
        if (add.len > 0) {
            insert_text(e, add.s, add.len);
            refresh(e);
        } else if (n > 1 && again) {
            /* Nothing more in common: show the choices under the line. */
            e->pos = e->line.len;
            refresh(e);
            list_matches(e, m, n);
            forget_screen(e);
            e->pos = e->line.len;
            refresh(e);
        }
        free(add.s);
    }

    for (size_t i = 0; i < n; i++)
        free(m[i]);
    free(m);
    free(w.s);
    free(look.s);
    free(dir.s);
}

/* ---- Ctrl-R: search history as you type --------------------------------- */

/* Returns the key that ended the search, for the main loop to act on:
 * K_CR to run the found line, K_NONE when there is nothing left to do. */
static int search(struct editor *e) {
    char *orig = strdup(e->line.s ? e->line.s : "");
    size_t orig_pos = e->pos;
    struct buf q = { 0 };
    buf_reserve(&q, 0);
    q.s[0] = '\0';
    size_t idx = hist_n;            /* hist index of the match; hist_n = none */
    size_t mpos = 0;
    int failed = 0;
    int result = K_NONE;

    for (;;) {
        const char *shown = idx < hist_n ? hist[idx] : orig;
        size_t shown_pos = idx < hist_n ? mpos : orig_pos;
        struct buf p = { 0 };
        buf_str(&p, failed ? "(failed reverse-i-search)`" : "(reverse-i-search)`");
        buf_str(&p, q.s);
        buf_str(&p, "': ");
        refresh_with(e, p.s, text_width(p.s, p.len), shown, strlen(shown), shown_pos);
        free(p.s);

        int k = read_key(e->ifd);
        size_t start;               /* search from this entry backwards */
        if (k == K_CTRL_R) {
            if (q.len == 0)
                continue;
            start = idx < hist_n ? idx : hist_n;   /* strictly older */
        } else if (k == K_BACKSPACE || k == K_CTRL_H) {
            if (q.len == 0)
                continue;
            q.len = prev_char(q.s, q.len);
            q.s[q.len] = '\0';
            start = hist_n;
        } else if (k == K_CTRL_G || k == K_CTRL_C) {
            set_line(e, orig);
            e->pos = orig_pos;
            break;
        } else if (k == K_EOF) {
            result = K_EOF;
            break;
        } else if (k >= 32 && k < 256 && k != K_BACKSPACE) {
            char ch = (char)k;
            buf_add(&q, &ch, 1);
            /* the rest of a multi-byte character */
            unsigned char lead = (unsigned char)k;
            int more = lead >= 0xF0 ? 3 : lead >= 0xE0 ? 2 : lead >= 0xC0 ? 1 : 0;
            for (int i = 0; i < more; i++) {
                unsigned char c;
                if (read_byte(e->ifd, &c, ESC_WAIT_MS) != 1)
                    break;
                buf_add(&q, (char *)&c, 1);
            }
            start = idx < hist_n ? idx + 1 : hist_n;   /* may stay on this entry */
        } else {
            /* Any other key ends the search, keeping the found line. */
            if (idx < hist_n) {
                set_line(e, hist[idx]);
                e->pos = mpos;
            }
            if (k == K_ESC)
                k = K_NONE;
            result = k;
            break;
        }

        if (q.len == 0) {
            idx = hist_n;
            failed = 0;
            continue;
        }
        failed = 1;
        for (size_t i = start; i-- > 0;) {
            const char *hit = strstr(hist[i], q.s);
            if (hit != NULL) {
                idx = i;
                mpos = (size_t)(hit - hist[i]);
                failed = 0;
                break;
            }
        }
    }
    free(q.s);
    free(orig);
    return result;
}

/* ---- the main loop ------------------------------------------------------ */

/* No cursor control available: print the prompt and read a line as the
 * terminal delivers it. */
static char *plain_readline(const char *prompt, int ofd) {
    write_all(ofd, prompt, strlen(prompt));
    struct buf b = { 0 };
    unsigned char c;
    int r;
    while ((r = read_raw(STDIN_FILENO, &c, -1)) == 1 && c != '\n')
        buf_add(&b, (char *)&c, 1);
    if (r != 1 && b.len == 0) {
        free(b.s);
        return NULL;
    }
    buf_reserve(&b, 0);
    b.s[b.len] = '\0';
    return b.s;
}

char *le_readline(const char *prompt) {
    int ifd = STDIN_FILENO;
    int ofd = isatty(STDOUT_FILENO) ? STDOUT_FILENO : STDERR_FILENO;
    if (!isatty(ifd) || term_is_dumb() || raw_enable(ifd) < 0)
        return plain_readline(prompt, ofd);

    struct editor e = { .ifd = ifd, .ofd = ofd, .prompt = prompt,
                        .prompt_w = text_width(prompt, strlen(prompt)) };
    set_line(&e, "");

    /* If the last command's output did not end with a newline, the cursor
     * is mid-row; start the prompt on a fresh row instead of drawing over
     * that output. */
    int col = cursor_column(ifd, ofd);
    if (col > 1)
        write_all(ofd, "\n", 1);

    size_t hidx = 0;            /* 0 = the line being typed; k = k-th newest */
    char *draft = NULL;         /* the typed line, kept while browsing history */
    int last_key = K_NONE;
    char *result = NULL;
    int done = 0;

    refresh(&e);
    while (!done) {
        int k = read_key(ifd);
        if (k == K_CTRL_R) {
            k = search(&e);
            refresh(&e);
            if (k == K_NONE) {
                last_key = K_CTRL_R;
                continue;
            }
        }

        switch (k) {
        case K_CR:
        case K_LF:
            e.pos = e.line.len;         /* leave the whole line on screen */
            refresh(&e);
            write_all(ofd, "\n", 1);
            result = strdup(e.line.s);
            done = 1;
            break;

        case K_CTRL_C:                  /* abandon the line, as bash does */
            e.pos = e.line.len;
            refresh(&e);
            write_all(ofd, "^C\n", 3);
            result = strdup("");
            done = 1;
            break;

        case K_EOF:
            result = NULL;
            done = 1;
            break;

        case K_CTRL_D:
            if (e.line.len == 0) {      /* end of input */
                result = NULL;
                done = 1;
                break;
            }
            /* not empty: delete under the cursor, like Delete */
            __attribute__((fallthrough));
        case K_DELETE:
            delete_range(&e, e.pos, next_char(e.line.s, e.line.len, e.pos));
            refresh(&e);
            break;

        case K_BACKSPACE:
        case K_CTRL_H:
            delete_range(&e, prev_char(e.line.s, e.pos), e.pos);
            refresh(&e);
            break;

        case K_LEFT:
        case K_CTRL_B:
            e.pos = prev_char(e.line.s, e.pos);
            refresh(&e);
            break;
        case K_RIGHT:
        case K_CTRL_F:
            e.pos = next_char(e.line.s, e.line.len, e.pos);
            refresh(&e);
            break;
        case K_WORD_LEFT:
            e.pos = word_left(e.line.s, e.pos);
            refresh(&e);
            break;
        case K_WORD_RIGHT:
            e.pos = word_right(e.line.s, e.line.len, e.pos);
            refresh(&e);
            break;
        case K_HOME:
        case K_CTRL_A:
            e.pos = 0;
            refresh(&e);
            break;
        case K_END:
        case K_CTRL_E:
            e.pos = e.line.len;
            refresh(&e);
            break;

        case K_UP:
        case K_CTRL_P:
        case K_DOWN:
        case K_CTRL_N:
        case K_PGUP:
        case K_PGDN: {
            size_t want = hidx;
            if (k == K_UP || k == K_CTRL_P)
                want = hidx < hist_n ? hidx + 1 : hidx;
            else if (k == K_DOWN || k == K_CTRL_N)
                want = hidx > 0 ? hidx - 1 : 0;
            else if (k == K_PGUP)
                want = hist_n;
            else
                want = 0;
            if (want == hidx)
                break;
            if (hidx == 0) {            /* leaving the typed line: keep it */
                free(draft);
                draft = strdup(e.line.s);
            }
            hidx = want;
            set_line(&e, hidx == 0 ? (draft ? draft : "") : hist[hist_n - hidx]);
            refresh(&e);
            break;
        }

        case K_CTRL_K:
            kill_range(&e, e.pos, e.line.len);
            refresh(&e);
            break;
        case K_CTRL_U:
            kill_range(&e, 0, e.pos);
            refresh(&e);
            break;
        case K_CTRL_W: {                /* back over blanks, then the word */
            size_t from = e.pos;
            while (from > 0 && (e.line.s[from - 1] == ' ' || e.line.s[from - 1] == '\t'))
                from--;
            while (from > 0 && e.line.s[from - 1] != ' ' && e.line.s[from - 1] != '\t')
                from--;
            kill_range(&e, from, e.pos);
            refresh(&e);
            break;
        }
        case K_CTRL_Y:
            if (kill_buf != NULL) {
                insert_text(&e, kill_buf, strlen(kill_buf));
                refresh(&e);
            }
            break;

        case K_CTRL_L:
            write_all(ofd, "\x1b[H\x1b[2J", 7);
            forget_screen(&e);
            refresh(&e);
            break;

        case K_TAB:
            complete(&e, last_key == K_TAB);
            break;

        default:
            if (k >= 32 && k < 256 && k != K_BACKSPACE) {
                char ch[4];
                size_t n = 0;
                ch[n++] = (char)k;
                unsigned char lead = (unsigned char)k;
                int more = lead >= 0xF0 ? 3 : lead >= 0xE0 ? 2 : lead >= 0xC0 ? 1 : 0;
                for (int i = 0; i < more; i++) {
                    unsigned char c;
                    if (read_byte(ifd, &c, ESC_WAIT_MS) != 1)
                        break;
                    if (!is_cont(c)) {  /* not part of this character */
                        push_back(c);
                        break;
                    }
                    ch[n++] = (char)c;
                }
                if (more > 0 && n != (size_t)more + 1)
                    break;              /* a broken character: drop it */
                insert_text(&e, ch, n);
                refresh(&e);
            }
            /* other control keys and unknown sequences: ignored */
            break;
        }
        last_key = k;
    }

    raw_disable();
    free(draft);
    free(e.line.s);
    return result;
}
