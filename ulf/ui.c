/* The window of a program that uses ulf_ui. The program draws the whole screen again after everything a person does, and this file keeps what it drew.
   A round either draws, or tells the program what happened: then the same button or field answers "yes, that was me", and the program calls the handler.
   So the program never runs inside a callback of the system, and there is one thread.
   ULF_UI=text shows the screen as text and reads steps from the input, without any window. ULF_UI=hidden does the same with the real controls in a window that never
   comes on the screen. Both are for tests and for AI tools. */
#include "ui.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

screen ui_now;
typedef struct { int kind, nth; words label, text; } event;
static event *waiting;  /* what a person did, oldest first */
static int waits, room, opened, closed, steps, at, depth, drawing, hit = -1, pending = -1;
static words given;
static int64_t given_number;
static words title;
static const ui_back *back;

static void *must(void *p) {
    if (!p) { fputs("stopped: there is no memory left\n", stderr); _exit(1); }
    return p;
}
static words copy(const char *p, size_t n) {
    words w = { must(malloc(n + 1)), n };
    if (n) memcpy(w.p, p, n);
    w.p[n] = 0;
    return w;
}
static int same(words a, const char *p, size_t n) { return a.n == n && !memcmp(a.p, p, n); }

/* A whole number of 64 bits, with spaces around it at most. */
int ui_number(const char *p, size_t n, int64_t *out) {
    while (n && strchr(" \t\r\n", p[0]) && p[0]) p++, n--;
    while (n && strchr(" \t\r\n", p[n - 1]) && p[n - 1]) n--;
    int minus = n && *p == '-';
    if (minus) p++, n--;
    if (!n) return 0;
    uint64_t v = 0, most = (uint64_t)INT64_MAX + minus;
    for (size_t i = 0; i < n; i++) {
        if (p[i] < '0' || p[i] > '9') return 0;
        uint64_t d = (uint64_t)(p[i] - '0');
        if (v > (most - d) / 10) return 0;
        v = v * 10 + d;
    }
    *out = minus ? (int64_t)(0 - v) : (int64_t)v;
    return 1;
}

/* A field has one line: every line break becomes a space. A very long text is cut, between two characters. The new length. */
size_t ui_clean(int kind, char *p, size_t n) {
    size_t to = 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)p[i];
        if (c == '\r' && i + 1 < n && p[i + 1] == '\n') continue;
        if (c == 0xE2 && i + 2 < n && (unsigned char)p[i + 1] == 0x80 && ((unsigned char)p[i + 2] == 0xA8 || (unsigned char)p[i + 2] == 0xA9)) { p[to++] = ' '; i += 2; continue; }
        p[to++] = c == '\n' || c == '\r' || c == '\v' || c == '\f' || c == 0 ? ' ' : (char)c;
    }
    (void)kind;
    if (to > MOST) for (to = MOST; to && ((unsigned char)p[to] & 0xC0) == 0x80; to--) { }
    return to;
}

void ui_event(int kind, const char *label, size_t n, int nth, const char *text, size_t size) {
    if (waits == room) waiting = must(realloc(waiting, sizeof *waiting * (size_t)(room = room * 2 + 8)));
    waiting[waits++] = (event){ kind, nth, copy(label, n), copy(text, size) };
}
void ui_closed(void) { closed = 1; }

/* ---- the steps of ULF_UI=text and hidden */

static void look(void) {
    printf("[%s]\n", title.p);
    if (steps == 2) { back->look(); return; }
    for (int i = 0; i < ui_now.n; i++) {
        item *x = ui_now.p + i;
        printf("%*s", 2 * x->depth + 2, "");
        if (x->kind == LABEL) printf("label \"%s\"\n", x->label.p);
        if (x->kind == BUTTON) printf("button \"%s\"\n", x->label.p);
        if (x->kind == NUMBER) printf("number \"%s\" = %lld\n", x->label.p, (long long)x->number);
        if (x->kind == TEXT) printf("text \"%s\" = \"%s\"\n", x->label.p, x->value.p);
        if (x->kind == SWITCH) printf("switch \"%s\" = %s\n", x->label.p, x->number ? "on" : "off");
        if (x->kind == ROW || x->kind == COLUMN) puts(x->kind == ROW ? "row" : "column");
    }
}

/* "press Add", "press Remove #2", "set Price = 250" (\n in the value is a line break), "show", "close" */
static int step(void) {
    static char line[1 << 20];
    size_t n = 0;
    for (char c; ; ) {
        ssize_t got = read(0, &c, 1);
        if (got <= 0) { if (!n) return 0; break; }
        if (c == '\n') break;
        if (n + 1 < sizeof line) line[n++] = c;
    }
    line[n] = 0;
    if (!n || line[0] == '#') return 1;
    if (!strcmp(line, "close")) return 0;
    if (!strcmp(line, "show")) { look(); return 1; }
    int set = !strncmp(line, "set ", 4);
    if (!set && strncmp(line, "press ", 6)) { printf("unknown step: %s\n", line); return 1; }
    char *name = line + (set ? 4 : 6), *value = "", *end = set ? strstr(name, " =") : 0;
    size_t size = 0;
    if (set && !end) { printf("write: set LABEL = VALUE\n"); return 1; }
    if (set) {
        *end = 0;
        value = end + 2 + (end[2] == ' ');
        for (char *p = value; *p; p++) value[size++] = p[0] == '\\' && p[1] == 'n' ? (p++, '\n') : *p;
        value[size] = 0;
    }
    int nth = 0;
    char *no = strrchr(name, '#');
    if (no && no > name && no[-1] == ' ' && atoi(no + 1) > 0) { nth = atoi(no + 1) - 1; no[-1] = 0; }
    int i = 0, left = nth;
    for (; i < ui_now.n; i++) {
        item *x = ui_now.p + i;
        if ((set ? x->kind == NUMBER || x->kind == TEXT : x->kind == BUTTON || x->kind == SWITCH) && same(x->label, name, strlen(name)) && !left--) break;
    }
    if (i == ui_now.n) { printf("there is no %s \"%s\" on the screen\n", set ? "field" : "button or switch", name); return 1; }
    if (steps == 2) { if (!back->act(i, value, size)) printf("\"%s\" cannot be used\n", name); return 1; }
    if (set) size = ui_clean(ui_now.p[i].kind, value, size);
    int64_t v;
    if (set && ui_now.p[i].kind == NUMBER && !ui_number(value, size, &v)) { printf("\"%s\" does not take this: it is not a whole number\n", name); return 1; }
    ui_event(ui_now.p[i].kind, name, strlen(name), ui_now.p[i].nth, value, size);
    return 1;
}

/* ---- called by the program */

int64_t ulf_ui_open(const uint8_t *p, size_t n, int64_t w, int64_t h) {
    if (opened) return 1;
    const char *how = getenv("ULF_UI");
    steps = how && !strcmp(how, "text") ? 1 : how && !strcmp(how, "hidden") ? 2 : 0;
#ifdef __APPLE__
    back = &ui_mac;
#else
    if (steps != 1) return 2;
#endif
    free(title.p);
    title = copy((const char *)p, n);
    opened = 1, closed = 0, drawing = 0, pending = hit = -1;
    if (steps != 1) back->open(title.p, (int)w, (int)h, steps == 2);
    return 0;
}

static void clear(screen *s) {
    for (int i = 0; i < s->n; i++) { free(s->p[i].label.p); free(s->p[i].value.p); }
    s->n = 0;
}

/* The oldest thing a person did that the screen still has: things can disappear in between. */
static int found(void) {
    while (waits) {
        event e = waiting[0];
        memmove(waiting, waiting + 1, sizeof e * (size_t)--waits);
        int i = 0;
        while (i < ui_now.n && !(ui_now.p[i].kind == e.kind && ui_now.p[i].nth == e.nth && same(ui_now.p[i].label, e.label.p, e.label.n))) i++;
        int good = i < ui_now.n && (e.kind == BUTTON || e.kind == SWITCH || (e.kind == TEXT && !same(ui_now.p[i].value, e.text.p, e.text.n))
                                    || (e.kind == NUMBER && ui_number(e.text.p, e.text.n, &given_number) && given_number != ui_now.p[i].number));
        free(e.label.p);
        if (good) { free(given.p); given = e.text; pending = i; return 1; }
        free(e.text.p);
    }
    return 0;
}

/* The next round: 1 to go on, 0 when the window was closed. */
int64_t ulf_ui_next(void) {
    if (drawing) {
        if (steps != 1) back->show();
        while (!closed && !found()) {
            if (steps) { fflush(stdout); if (!step()) closed = 1; }
            else back->wait();
        }
        if (closed) {
            if (steps != 1) back->close();
            clear(&ui_now);
            while (waits) { free(waiting[--waits].label.p); free(waiting[waits].text.p); }
            fflush(stdout);
            opened = drawing = 0;
            return 0;
        }
        drawing = 0;
    } else {
        clear(&ui_now);
        drawing = 1, pending = -1;
    }
    at = depth = 0, hit = -1;
    return 1;
}

static int add(int kind, const uint8_t *p, size_t n, const char *value, size_t size, int64_t number) {
    int me = at++;
    if (!drawing) return me == pending && (hit = me, pending = -1, 1);
    if (ui_now.n == ui_now.cap) ui_now.p = must(realloc(ui_now.p, sizeof(item) * (size_t)(ui_now.cap = ui_now.cap * 2 + 16)));
    int nth = 0;
    for (int i = 0; i < ui_now.n; i++) nth += ui_now.p[i].kind == kind && same(ui_now.p[i].label, (const char *)p, n);
    ui_now.p[ui_now.n++] = (item){ kind, depth, nth, copy((const char *)p, n), copy(value, size), number };
    return 0;
}
void ulf_ui_label(const uint8_t *p, size_t n) { add(LABEL, p, n, "", 0, 0); }
int64_t ulf_ui_button(const uint8_t *p, size_t n) { return add(BUTTON, p, n, "", 0, 0); }
int64_t ulf_ui_switch(const uint8_t *p, size_t n, int64_t on) { return add(SWITCH, p, n, "", 0, on); }
int64_t ulf_ui_number(const uint8_t *p, size_t n, int64_t v) {
    char s[24];
    return add(NUMBER, p, n, s, (size_t)snprintf(s, sizeof s, "%lld", (long long)v), v);
}
int64_t ulf_ui_text(const uint8_t *p, size_t n, const uint8_t *v, size_t size) { return add(TEXT, p, n, (const char *)v, size, 0); }
void ulf_ui_begin(int64_t kind) { add((int)kind, 0, 0, "", 0, 0); depth++; }
void ulf_ui_end(void) { depth--; }
/* Was something that a person did given to a handler in this round? */
int64_t ulf_ui_done(void) { return hit >= 0; }
int64_t ulf_ui_gotnumber(void) { return given_number; }
int64_t ulf_ui_gotsize(void) { return (int64_t)given.n; }
void ulf_ui_got(uint8_t *out, size_t n) { memcpy(out, given.p, n < given.n ? n : given.n); }
/* The program ends itself while the window is open: that is not a crash. */
void ulf_ui_leave(void) { if (opened && steps != 1) back->close(); fflush(stdout); }
