/* The small C part of a program that uses packages from pip or npm. It starts Python or Node as a helper process, sends it one message
   for each expression, and waits for the answer. What the messages mean is written in pkg_host.py and pkg_host.mjs. Objects of a package
   stay in the helper; the program only has numbers for them, and this file knows which ones are still in use.
   A program has one thread, so there are no locks. */
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <crt_externs.h>
#include <mach-o/dyld.h>
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

typedef struct { char *p; size_t n, cap; } buf;
typedef struct { pid_t pid; int fd; buf gone; } helper; /* gone: objects that the helper can forget */
typedef struct { int64_t id; int host; } place;          /* one variable that holds an object; id 0 is empty */
typedef struct { int64_t uses; } object;

static helper hosts[2] = {{0, -1, {0}}, {0, -1, {0}}};
static buf out, in, note;
static place *places;
static object *objects;
static size_t count, room, made, space;
static int at;

static void *must(void *p) {
    if (!p) { fputs("stopped: there is no memory left\n", stderr); abort(); }
    return p;
}
static void add(buf *b, const void *p, size_t n) {
    if (b->cap - b->n < n) {
        b->cap = (b->n + n) * 2;
        b->p = must(realloc(b->p, b->cap));
    }
    if (n) memcpy(b->p + b->n, p, n);
    b->n += n;
}
static void add64(buf *b, int64_t v) { add(b, &v, 8); }
static void say(const char *a, const char *b) { note.n = 0; add(&note, a, strlen(a)); add(&note, b, strlen(b)); }

/* ---- objects. Every variable has its own place, so a place is free again when its variable is gone. */

static int64_t hold(int64_t id, int host) {
    if (count == room) {
        room = room ? room * 2 : 64;
        places = must(realloc(places, room * sizeof *places));
    }
    places[count++] = (place){id, host};
    objects[id].uses++;
    return (int64_t)count;
}
static void let_go(place *p) {
    if (p->id && !--objects[p->id].uses) add64(&hosts[p->host].gone, p->id);
    p->id = 0;
}
static void trim(void) { while (count && !places[count - 1].id) count--; }

int64_t ulf_pkg_dup(int64_t v) { return v ? hold(places[v - 1].id, places[v - 1].host) : 0; }
int64_t ulf_pkg_mark(void) { return (int64_t)count; }
/* A variable gets a new object. It keeps its own place, so a long loop does not need more and more of them. */
int64_t ulf_pkg_put(int64_t old, int64_t new) {
    if (!old || old == new) return new;
    place p = places[new - 1];
    places[new - 1].id = 0;
    let_go(&places[old - 1]);
    places[old - 1] = p;
    trim();
    return old;
}
/* Everything that was made after the mark is free, except one. Returns where that one is now. */
int64_t ulf_pkg_sweep(int64_t mark, int64_t keep) {
    place kept = {0, 0};
    if (keep > mark) { kept = places[keep - 1]; places[keep - 1].id = 0; }
    for (size_t i = (size_t)mark; i < count; i++) let_go(&places[i]);
    if (count > (size_t)mark) count = (size_t)mark;
    if (!kept.id) return keep;
    places[count++] = kept;
    return (int64_t)count;
}

/* ---- the helper processes */

/* The folder where packages are looked for: next to the .ulf file ('ulf run' says where that is), or next to the finished program. */
static void folder(char *to) {
    const char *said = getenv("ULF_PACKAGES");
    char here[PATH_MAX] = ".";
    if (said && *said && strlen(said) < PATH_MAX) { strcpy(to, said); return; }
#ifdef __APPLE__
    uint32_t n = sizeof here;
    if (_NSGetExecutablePath(here, &n)) strcpy(here, ".");
#else
    ssize_t n = readlink("/proc/self/exe", here, sizeof here - 1);
    if (n > 0) here[n] = 0;
#endif
    if (!realpath(here, to)) strcpy(to, ".");
    char *cut = strrchr(to, '/');
    if (cut && cut != to) *cut = 0;
}

/* The Python or Node that ulf brought along: ~/.ulf/tools */
static const char *ours(int host) {
    static char at[2][PATH_MAX];
    const char *home = getenv("ULF_HOME"), *user = getenv("HOME"), *end = host ? "tools/node/bin/node" : "tools/python/bin/python3";
    int n = home && *home ? snprintf(at[host], PATH_MAX, "%s/%s", home, end) : snprintf(at[host], PATH_MAX, "%s/.ulf/%s", user ? user : "", end);
    return n > 0 && n < PATH_MAX ? at[host] : "";
}

/* Packages from 'ulf add' are in ulf_packages, in the folder of the program or above. */
static int added(int host, const char *where, char *to) {
    char at[PATH_MAX], base[PATH_MAX];
    struct stat s;
    if (!realpath(where, at)) return 0;
    for (;;) {
        const char *in = at[1] ? at : "";
        int n = snprintf(base, sizeof base, "%s/ulf_packages/%s", in, host ? "node_modules" : "python");
        if (n > 0 && n < PATH_MAX && !stat(base, &s) && S_ISDIR(s.st_mode)) {
            if (host) base[n - 13] = 0; /* Node starts next to node_modules */
            strcpy(to, base);
            return 1;
        }
        char *cut = strrchr(at, '/');
        if (!cut || !at[1]) return 0;
        cut[cut == at] = 0;
    }
}

/* What runs the packages. pkglib.command does the same. */
static const char *command(int host) {
    const char *said = getenv(host ? "ULF_NODE" : "ULF_PYTHON");
    char where[PATH_MAX], own[PATH_MAX];
    if (said && *said) return said;
    folder(where);
    return added(host, where, own) ? ours(host) : host ? "node" : "python3";
}

/* The command for the helper: `first`, then the name of this program and its arguments, so that argparse and others find them. */
static char **with_arguments(const char *const *first) {
    size_t n = 0, k = 0;
    while (first[n]) n++;
#ifdef __APPLE__
    char **mine = *_NSGetArgv();
    while (mine[k]) k++;
    char **all = must(calloc(n + k + 1, sizeof *all));
    for (size_t i = 0; i < k; i++) all[n + i] = mine[i];
#else
    buf text = {0};
    char part[4096];
    ssize_t got;
    int fd = open("/proc/self/cmdline", O_RDONLY);
    while (fd >= 0 && (got = read(fd, part, sizeof part)) > 0) add(&text, part, (size_t)got);
    if (fd >= 0) close(fd);
    for (size_t i = 0; i < text.n; i++) k += !text.p[i];
    char **all = must(calloc(n + k + 1, sizeof *all));
    for (size_t i = 0, from = 0, j = 0; i < text.n; i++) if (!text.p[i]) { all[n + j++] = text.p + from; from = i + 1; }
#endif
    for (size_t i = 0; i < n; i++) all[i] = (char *)(uintptr_t)first[i];
    return all;
}

static int start(int host) {
    int two[2];
    if (hosts[host].fd >= 0) return 1;
    if (hosts[host].pid) return 0; /* it stopped before */
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, two)) { say("the helper process cannot start: ", strerror(errno)); return 0; }
#ifdef SO_NOSIGPIPE
    int yes = 1;
    setsockopt(two[0], SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof yes);
#endif
    fcntl(two[0], F_SETFD, FD_CLOEXEC);
    pid_t pid = fork();
    if (pid < 0) { say("the helper process cannot start: ", strerror(errno)); return 0; }
    if (!pid) {
        char where[PATH_MAX], now[PATH_MAX], own[PATH_MAX];
        const char *cmd = command(host);
        folder(where);
        int mine = added(host, where, own);
        int nothing = open("/dev/null", O_RDONLY); /* the input belongs to the program, not to its packages */
        if (two[1] != 3) { dup2(two[1], 3); close(two[1]); }
        if (nothing >= 0 && nothing != 3) { dup2(nothing, 0); if (nothing > 3) close(nothing); }
        setenv("ULF_PACKAGES", where, 1);
        if (getcwd(now, sizeof now)) setenv("ULF_CWD", now, 1);
        if (mine && !host) { /* only the packages in ulf.lock */
            setenv("ULF_OWN", own, 1);
            setenv("PYTHONNOUSERSITE", "1", 1);
            unsetenv("PYTHONPATH");
            unsetenv("PYTHONHOME");
        }
        const char *said = getenv(host ? "ULF_NODE" : "ULF_PYTHON");
        for (int again = said && *said; again < 2; again++, cmd = ours(host)) if (host) {
            if (chdir(mine ? own : where)) _exit(126); /* Node looks for packages from here; the helper goes back at once */
            execvp(cmd, with_arguments((const char *const[]){cmd, "--input-type=module", "-e", HOST_JS, "--", NULL}));
        } else execvp(cmd, with_arguments((const char *const[]){cmd, "-c", HOST_PY, NULL}));
        _exit(127);
    }
    close(two[1]);
    hosts[host].pid = pid;
    hosts[host].fd = two[0];
    return 1;
}

/* The helper is gone in the middle of the work. Say why. */
static int lost(int host) {
    int s = 0;
    char text[PATH_MAX + 200];
    const char *who = host ? "Node" : "Python";
    close(hosts[host].fd);
    hosts[host].fd = -1;
    while (waitpid(hosts[host].pid, &s, 0) < 0 && errno == EINTR) {}
    if (WIFEXITED(s) && WEXITSTATUS(s) == 127) snprintf(text, sizeof text, "this program uses a package, and that needs %s, but '%s' was not found. 'ulf add %s' gets it", who, command(host), host ? "node" : "python");
    else if (WIFSIGNALED(s)) snprintf(text, sizeof text, "the package crashed: %s was ended by signal %d (%s)", who, WTERMSIG(s), strsignal(WTERMSIG(s)));
    else snprintf(text, sizeof text, "the package ended %s (exit code %d)", who, WEXITSTATUS(s));
    say(text, "");
    return 3;
}
static int give(int fd, const char *p, size_t n) {
    while (n) {
        ssize_t k = send(fd, p, n < 1 << 20 ? n : 1 << 20, MSG_NOSIGNAL);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        p += k; n -= (size_t)k;
    }
    return 1;
}
static int take(int fd, char *p, size_t n) {
    while (n) {
        ssize_t k = read(fd, p, n < 1 << 20 ? n : 1 << 20);
        if (k < 0 && errno == EINTR) continue;
        if (k <= 0) return 0;
        p += k; n -= (size_t)k;
    }
    return 1;
}

/* ---- one message: what to do, and the values for it */

void ulf_pkg_begin(int64_t host) { at = (int)host; out.n = 0; }
static void head(int64_t kind, size_t n) { uint8_t k = (uint8_t)kind; add(&out, &k, 1); add64(&out, (int64_t)n); }
void ulf_pkg_part(int64_t kind, const uint8_t *p, size_t n) { head(kind, n); add(&out, p, n); }
void ulf_pkg_num(int64_t kind, int64_t v) { head(kind, 8); add64(&out, v); }
void ulf_pkg_ref(int64_t v) { ulf_pkg_num(1, v ? places[v - 1].id : 0); }
void ulf_pkg_flt(double v) { head(6, 8); add(&out, &v, 8); }
void ulf_pkg_flts(const double *p, size_t n) { head(7, n * 8); add(&out, p, n * 8); }
void ulf_pkg_nums(const int64_t *p, size_t n) { head(8, n * 8); add(&out, p, n * 8); }

/* Sends the message. 0: there is an answer, 1: the package raised an error, 2: the answer does not fit, 3: no helper */
int64_t ulf_pkg_go(int64_t keep) {
    int64_t first[3], size;
    helper *h = &hosts[at];
    note.n = in.n = 0;
    if (!start(at)) { if (!note.n) say("a package stopped its helper process before", ""); return 3; }
    if (made + 1 >= space) {
        size_t was = space;
        space = space ? space * 2 : 64;
        objects = must(realloc(objects, space * sizeof *objects));
        memset(objects + was, 0, (space - was) * sizeof *objects);
    }
    first[0] = (int64_t)(16 + h->gone.n + out.n);
    first[1] = keep ? (int64_t)++made : 0;
    first[2] = (int64_t)(h->gone.n / 8);
    if (!give(h->fd, (char *)first, 24) || !give(h->fd, h->gone.p, h->gone.n) || !give(h->fd, out.p, out.n)) return lost(at);
    h->gone.n = 0;
    if (!take(h->fd, (char *)&size, 8) || size < 1) return lost(at);
    if (in.cap < (size_t)size) in.p = must(realloc(in.p, in.cap = (size_t)size * 2));
    in.n = (size_t)size;
    if (!take(h->fd, in.p, in.n)) return lost(at);
    if (out.cap > 1 << 24) { free(out.p); memset(&out, 0, sizeof out); }
    return in.p[0];
}
int64_t ulf_pkg_new(void) { return hold((int64_t)made, at); }
int64_t ulf_pkg_int(void) { int64_t v = 0; if (in.n >= 9) memcpy(&v, in.p + 1, 8); return v; }
double ulf_pkg_float(void) { double v = 0; if (in.n >= 9) memcpy(&v, in.p + 1, 8); return v; }

/* what: 0 the whole answer, 1 the kind of an error, 2 its message, 3 the reason. These three have a 0 byte behind them. */
static const char *piece(int64_t what, size_t *n) {
    if (note.n) { *n = what == 3 ? note.n : 0; return note.p; }
    const char *p = in.p + 1, *end = in.p + in.n;
    if (!what) { *n = in.n - 1; return p; }
    while (--what) p += strnlen(p, (size_t)(end - p)) + 1;
    *n = strnlen(p, (size_t)(end - p));
    return p;
}
int64_t ulf_pkg_size(int64_t what) { size_t n; piece(what, &n); return (int64_t)n; }
void ulf_pkg_copy(int64_t what, uint8_t *to, size_t n) { size_t m; const char *p = piece(what, &m); memcpy(to, p, n < m ? n : m); }
void ulf_pkg_copyf(double *to, size_t n) { memcpy(to, in.p + 1, n * 8); }
void ulf_pkg_copyi(int64_t *to, size_t n) { memcpy(to, in.p + 1, n * 8); }

/* The program is done. The helpers finish too: what they still have to say comes before the program ends. */
void ulf_pkg_end(void) {
    for (int i = 0; i < 2; i++)
        if (hosts[i].fd >= 0) {
            close(hosts[i].fd);
            hosts[i].fd = -1;
            while (waitpid(hosts[i].pid, NULL, 0) < 0 && errno == EINTR) {}
        }
}
