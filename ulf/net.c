/* The small C part of a program that uses the network. It loads the computer's own libcurl while running, so nothing is bundled
   and TLS certificates are always checked by the system. The rules of each language live in netlib.py; this file only sends,
   follows redirects and keeps answers. A program has one thread, also when several requests are on their way, so there are no locks. */
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>

/* Values from curl's public headers, which never change. tests/net_tests.py compares them with the real ones. */
enum { O_WRITEDATA = 10001, O_URL = 10002, O_ERRORBUFFER = 10010, O_POSTFIELDS = 10015, O_HTTPHEADER = 10023, O_HEADERDATA = 10029,
       O_CUSTOMREQUEST = 10036, O_NOBODY = 44, O_POST = 47, O_HTTPGET = 80, O_HTTP_VERSION = 84, O_PROTOCOLS = 181, O_PATH_AS_IS = 234,
       O_WRITEFUNCTION = 20011, O_HEADERFUNCTION = 20079, O_POSTFIELDSIZE_LARGE = 30120,
       I_REDIRECT_URL = 0x100000 + 31, I_OS_ERRNO = 0x200000 + 25, I_PRETRANSFER = 0x300000 + 6, I_SIZE_UPLOAD_T = 0x600000 + 7, V_HTTP_1_1 = 2, P_HTTP_HTTPS = 3 };

typedef struct slist slist;
typedef struct { int msg; void *easy; union { void *any; int result; } data; } cmsg;
static void *(*c_init)(void);
static void (*c_reset)(void *);
static int (*c_set)(void *, int, ...);
static int (*c_get)(void *, int, ...);
static const char *(*c_error)(int);
static void *(*m_init)(void);
static int (*m_add)(void *, void *);
static int (*m_remove)(void *, void *);
static int (*m_perform)(void *, int *);
static int (*m_poll)(void *, void *, unsigned, int, int *);
static cmsg *(*m_info)(void *, int *);
static slist *(*s_append)(slist *, const char *);
static void (*s_free)(slist *);
static void *multi;

typedef struct { char *p; size_t n, cap; } buf;
typedef struct { int fail, cut, read, done, taken; long status; buf reason, url, heads, body, err; int64_t moved; } reply;
static reply **replies;
static size_t count, room;

enum { NO_CONNECTION = 1, SLOW_CONNECT, SLOW, CLOSED, NOT_HTTP, BROKEN, UNSAFE_MOVE, NO_CURL, NO_TRUST, BAD_URL, TOO_MANY, TOO_BIG };
#define LIMIT ((size_t)1 << 30)

static void *must(void *p) {
    if (!p) { fputs("stopped: there is no memory left\n", stderr); abort(); }
    return p;
}
static void add(buf *b, const void *p, size_t n) {
    if (b->cap - b->n < n + 1) {
        b->cap = (b->n + n + 1) * 2;
        b->p = must(realloc(b->p, b->cap));
    }
    if (n) memcpy(b->p + b->n, p, n);
    b->n += n;
    b->p[b->n] = 0;
}
static void say(buf *b, const char *s) { b->n = 0; add(b, s, strlen(s)); }
static void drop(buf *b) { free(b->p); memset(b, 0, sizeof *b); }
static char *text(const uint8_t *p, size_t n) {
    char *s = must(malloc(n + 1));
    if (n) memcpy(s, p, n);
    s[n] = 0;
    return s;
}
/* Headers are Latin-1; the program works with UTF-8. */
static void add_latin(buf *b, const char *p, size_t n) {
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)p[i];
        char two[2] = {(char)(0xC0 | c >> 6), (char)(0x80 | (c & 0x3F))};
        if (c < 0x80) add(b, &p[i], 1); else add(b, two, 2);
    }
}
static int64_t now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static int ready(void) {
    if (multi) return 1;
    const char *names[] = {"/usr/lib/libcurl.4.dylib", "libcurl.so.4", "libcurl-gnutls.so.4", "libcurl-nss.so.4"};
    void *h = NULL;
    for (size_t i = 0; !h && i < sizeof names / sizeof *names; i++) h = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
    if (!h) return 0;
#define GET(var, name) if (!(*(void **)&var = dlsym(h, name))) return 0
    GET(c_init, "curl_easy_init"); GET(c_reset, "curl_easy_reset"); GET(c_set, "curl_easy_setopt"); GET(c_get, "curl_easy_getinfo");
    GET(c_error, "curl_easy_strerror"); GET(m_init, "curl_multi_init"); GET(m_add, "curl_multi_add_handle"); GET(m_remove, "curl_multi_remove_handle");
    GET(m_perform, "curl_multi_perform"); GET(m_poll, "curl_multi_poll"); GET(m_info, "curl_multi_info_read");
    GET(s_append, "curl_slist_append"); GET(s_free, "curl_slist_free_all");
#undef GET
    multi = m_init();
    return multi != NULL;
}

static size_t on_body(char *p, size_t one, size_t n, void *to) {
    reply *r = to;
    r->moved = now();
    if (r->body.n + n > LIMIT) return 0;
    add(&r->body, p, n);
    return n * one;
}
static size_t on_head(char *p, size_t one, size_t n, void *to) {
    reply *r = to;
    size_t len = n;
    r->moved = now();
    while (len && (p[len - 1] == '\n' || p[len - 1] == '\r')) len--;
    if (r->done) return n * one;  /* a header behind the body */
    if (n >= 5 && !memcmp(p, "HTTP/", 5)) {  /* also after "100 Continue" */
        size_t i = 5;
        r->heads.n = r->reason.n = 0;
        while (i < len && p[i] != ' ') i++;
        r->status = 0;
        for (size_t k = i + 1; k < len && k < i + 4 && p[k] >= '0' && p[k] <= '9'; k++) r->status = r->status * 10 + (p[k] - '0');
        if (i + 5 < len) add_latin(&r->reason, p + i + 5, len - i - 5);
    } else if (!len) {
        r->done = r->status >= 200;
    } else if (r->heads.n + n > LIMIT / 64) {
        return 0;
    } else {
        add_latin(&r->heads, p, len);
        add(&r->heads, "\n", 1);
    }
    return n * one;
}

/* scheme://host:port in small letters, without the port that the scheme has anyway */
static void origin(const char *url, char *out, size_t size) {
    const char *h = strstr(url, "://");
    size_t n = h ? (size_t)(h - url) + 3 : 0;
    n += strcspn(url + n, "/?#");
    if (n >= size) n = size - 1;
    for (size_t i = 0; i < n; i++) out[i] = (char)(url[i] >= 'A' && url[i] <= 'Z' ? url[i] + 32 : url[i]);
    out[n] = 0;
    const char *port = !strncmp(out, "https:", 6) ? ":443" : ":80";
    size_t k = strlen(port);
    if (n > k && !strcmp(out + n - k, port)) out[n - k] = 0;
}

/* Is this header line ("Name: value", or "Name;" when it is empty) the header with this name? */
static int named(const char *line, const char *name) {
    size_t n = strlen(name);
    return !strncasecmp(line, name, n) && (line[n] == ':' || line[n] == ';');
}

static int secret(const char *line) {
    char name[128];
    size_t n = strcspn(line, ":");
    const char *words[] = {"auth", "cookie", "key", "token", "secret", "password", "signature", "credential", "session"};
    if (n >= sizeof name) return 1;
    for (size_t i = 0; i < n; i++) name[i] = (char)(line[i] >= 'A' && line[i] <= 'Z' ? line[i] + 32 : line[i]);
    name[n] = 0;
    for (size_t i = 0; i < sizeof words / sizeof *words; i++) if (strstr(name, words[i])) return 1;
    return 0;
}

/* One request on its way: what is sent, where it is now, and when it gives up. */
typedef struct {
    reply *r;
    char *method, *heads, **lines, why[256];
    const uint8_t *body;
    uint8_t *copy;
    size_t n, size;
    int has, most, hop, idle, quiet, first, result;
    int64_t u, id, start, limit, ms, begun, sent;
    void *easy;
    slist *hs;
} job;
#define MOST 32  /* requests at the same time; the rest waits */
static void *pool[MOST];
static job **waiting;
static size_t queued, seats, from, to_;

/* Starts one step of a request: it does not follow anything by itself. */
static void send_step(job *j) {
    reply *r = j->r;
    void *easy = j->easy;
    slist *hs = NULL;
    int agent = 0, type = 0, accept = j->u == 1, sends = j->has || !strcmp(j->method, "POST") || !strcmp(j->method, "PUT") || !strcmp(j->method, "PATCH");
    if (!j->hop) j->start = now();
    int64_t rest = j->limit < 0 || j->idle ? j->limit : j->limit - (now() - j->start);
    j->ms = rest < 0 && j->limit >= 0 ? 0 : rest;
    j->why[0] = 0;
    j->result = -1;
    r->fail = r->cut = r->done = 0;
    r->status = 0;
    r->reason.n = r->heads.n = r->body.n = r->err.n = 0;
    for (size_t i = 0; i < j->n; i++) {
        if (!j->lines[i]) continue;
        agent |= named(j->lines[i], "user-agent");
        accept |= named(j->lines[i], "accept");
        type |= named(j->lines[i], "content-type");
        hs = must(s_append(hs, j->lines[i]));
    }
    hs = must(s_append(hs, "Expect:"));
    if (!agent) hs = must(s_append(hs, "User-Agent: ulf"));
    if (!accept) hs = must(s_append(hs, "Accept:"));  /* only JavaScript sends one by itself */
    if (!type) hs = must(s_append(hs, "Content-Type:"));
    j->hs = hs;
    c_reset(easy);
    c_set(easy, O_URL, r->url.p);
    c_set(easy, O_PROTOCOLS, (long)P_HTTP_HTTPS);
    c_set(easy, O_HTTP_VERSION, (long)V_HTTP_1_1);
    c_set(easy, O_PATH_AS_IS, (long)(j->u == 0));
    c_set(easy, O_ERRORBUFFER, j->why);
    c_set(easy, O_WRITEFUNCTION, on_body);
    c_set(easy, O_WRITEDATA, r);
    c_set(easy, O_HEADERFUNCTION, on_head);
    c_set(easy, O_HEADERDATA, r);
    c_set(easy, O_HTTPHEADER, hs);
    if (!strcmp(j->method, "HEAD")) c_set(easy, O_NOBODY, 1L);
    else if (sends) {
        c_set(easy, O_POST, 1L);
        c_set(easy, O_POSTFIELDSIZE_LARGE, (int64_t)j->size);
        c_set(easy, O_POSTFIELDS, j->size ? (const char *)j->body : "");
    } else c_set(easy, O_HTTPGET, 1L);
    c_set(easy, O_CUSTOMREQUEST, j->method);
    j->begun = r->moved = now();
    j->sent = 0;
    if (m_add(multi, easy)) j->result = 2;
}

/* The connection does not need this request any more. */
static void let_go(job *j) {
    m_remove(multi, j->easy);
    c_set(j->easy, O_ERRORBUFFER, (char *)NULL);
    s_free(j->hs);
    j->hs = NULL;
}

/* A step is over: what came of it? */
static void settle(job *j, int late) {
    reply *r = j->r;
    int result = j->result;
    long code = 0;
    double asked = 0;
    c_get(j->easy, I_OS_ERRNO, &code);
    c_get(j->easy, I_PRETRANSFER, &asked);
    let_go(j);
    if (late) {
        if (r->done) r->cut = 2; else r->fail = j->sent || r->status || asked > 0 ? SLOW : SLOW_CONNECT;
        return;
    }
    if (!result) {
        if (!r->done || r->status < 200 || r->status > 999) r->fail = NOT_HTTP;
        return;
    }
    char line[400];
    if (result == 7 && code) snprintf(line, sizeof line, "[Errno %ld] %s", code, strerror((int)code));
    else if (result == 6) snprintf(line, sizeof line, "[Errno 8] nodename nor servname provided, or not known");
    else snprintf(line, sizeof line, "%s", j->why[0] ? j->why : c_error(result));
    say(&r->err, line);
    if (result == 23 && (r->body.n > LIMIT / 2 || r->heads.n > LIMIT / 128)) r->fail = TOO_BIG;
    else if (result == 3) r->fail = BAD_URL;
    else if (r->done) r->cut = 1;
    else r->fail = result == 5 || result == 6 || result == 7 ? NO_CONNECTION : result == 52 ? CLOSED : result == 1 || result == 8 ? NOT_HTTP
                 : result == 35 || result == 51 || result == 53 || result == 54 || result == 58 || result == 59 || result == 60 || result == 77 || result == 83 || result == 90 || result == 91 ? NO_TRUST : BROKEN;
}

/* Does the server send this request on to another address? Then the job is changed to ask there. */
static int moves(job *j) {
    reply *r = j->r;
    int64_t u = j->u;
    if (j->quiet && (r->fail == SLOW || r->fail == SLOW_CONNECT)) r->fail = BROKEN;
    if (j->quiet && r->cut == 2) r->cut = 1;
    long s = r->status;
    char *to = NULL;
    if (r->fail || !(s == 301 || s == 302 || s == 303 || s == 307 || s == 308 || (s == 300 && u == 3))) return 0;
    c_get(j->easy, I_REDIRECT_URL, &to);
    if (!to) return 0;
    int get = !strcmp(j->method, "GET") || !strcmp(j->method, "HEAD"), post = !strcmp(j->method, "POST");
    if (u == 0 && !get && !(post && s <= 303)) return 0;  /* Python calls this an error */
    if (j->hop >= j->most) { if (u != 3) r->fail = TOO_MANY; return 0; }
    if (strncasecmp(to, "http://", 7) && strncasecmp(to, "https://", 8)) { r->fail = UNSAFE_MOVE; return 0; }
    if (!strncasecmp(r->url.p, "https:", 6) && strncasecmp(to, "https:", 6)) { if (u != 3) r->fail = UNSAFE_MOVE; return 0; }
    char old[600], there[600];
    origin(r->url.p, old, sizeof old);
    origin(to, there, sizeof there);
    int other = strcmp(old, there) || strlen(old) > 590;
    int dropped = (s == 303 && !get) || (post && s <= 302);
    if (dropped) {
        free(j->method);
        j->method = text((const uint8_t *)"GET", 3);
        j->has = 0;
        j->size = 0;
    }
    for (size_t i = 0; i < j->n; i++) {  /* Python drops the type on every move, the others together with the body */
        char *line = j->lines[i];
        if (line && (named(line, "content-type") || (u == 1 && (named(line, "content-language") || named(line, "content-encoding") || named(line, "content-location")))) && (u == 0 || dropped)) j->lines[i] = NULL;
    }
    for (size_t i = 0; i < j->n; i++)
        if (j->lines[i] && ((other && secret(j->lines[i])) || (u == 3 && named(j->lines[i], "authorization")))) j->lines[i] = NULL;
    char *next = text((const uint8_t *)to, strlen(to));
    say(&r->url, next);
    free(next);
    j->hop++;
    return 1;
}

static void forget(job *j) {
    free(j->method);
    free(j->heads);
    free(j->lines);
    free(j->copy);
    free(j);
}

/* Nobody waits for this answer any more, and asking changed nothing on the server. */
static int only_reads(const job *j) { return !strcmp(j->method, "GET") || !strcmp(j->method, "HEAD"); }
static void give_up(job *j) {
    j->r->fail = BROKEN;
    drop(&j->r->body);
    forget(j);
}

/* Runs these requests, `most` at a time, until all are over. When one with `first` fails, those that only read are given up. Returns the number of
   that one. Otherwise 0, or below 0 when one took too long. */
static int64_t run(job **js, size_t n, size_t most) {
    job *on[MOST] = {0};
    size_t next = 0, left = n;
    int64_t failed = 0, late_one = 0;
    int broken = 0;
    while (left) {
        for (size_t i = 0; i < most && next < n; i++) {
            while (!on[i] && next < n) {
                job *j = js[next++];
                if (failed && only_reads(j)) { give_up(j); left--; continue; }
                if (!pool[i]) pool[i] = must(c_init());
                j->easy = pool[i];
                on[i] = j;
                send_step(j);
            }
        }
        int running = 0, more = 0, changed = 0, wait = 1000;
        if (!broken && m_perform(multi, &running)) broken = 1;
        for (cmsg *m; (m = m_info(multi, &more));)
            for (size_t i = 0; m->msg == 1 && i < most; i++) if (on[i] && on[i]->easy == m->easy) { on[i]->result = m->data.result; break; }
        for (size_t i = 0; i < most; i++) {
            job *j = on[i];
            int late = 0;
            if (!j) continue;
            if (broken && j->result < 0) j->result = 2;
            if (j->result < 0) {
                int64_t up = 0;
                c_get(j->easy, I_SIZE_UPLOAD_T, &up);
                if (up != j->sent) { j->sent = up; j->r->moved = now(); }
                int64_t rest = j->ms < 0 ? 1000 : (j->idle ? j->r->moved : j->begun) + j->ms - now();
                if (rest > 0) { if (rest < wait) wait = (int)rest; continue; }
                late = 1;
            }
            changed = 1;
            settle(j, late);
            int again = moves(j);
            if (again && !(failed && only_reads(j))) { send_step(j); continue; }
            on[i] = NULL;
            left--;
            if (again) { give_up(j); continue; }
            reply *r = j->r;
            if (!late_one && (r->fail == SLOW || r->fail == SLOW_CONNECT || r->cut == 2)) late_one = j->id;
            if (j->first && r->fail && !failed) {
                failed = j->id;
                for (size_t k = 0; k < most; k++) if (on[k] && only_reads(on[k])) { let_go(on[k]); give_up(on[k]); on[k] = NULL; left--; }
            }
            forget(j);
        }
        broken = 0;
        if (left && !changed && m_poll(multi, NULL, 0, wait, &running)) broken = 1;
    }
    return failed ? failed : -late_one;
}

/* u: 0 Python, 1 JavaScript, 3 C#. heads: lines "Name: value". NULL when there is no libcurl. */
static job *made(int64_t *id, const uint8_t *method, size_t method_n, const uint8_t *url, size_t url_n, const uint8_t *heads, size_t heads_n,
                 const uint8_t *body, size_t body_n, int64_t has, int64_t ms, int64_t u) {
    reply *r = must(calloc(1, sizeof *r));
    if (count == room) replies = must(realloc(replies, (room = room * 2 + 8) * sizeof *replies));
    replies[count++] = r;
    *id = (int64_t)count;
    if (!ready()) { r->fail = NO_CURL; return NULL; }
    job *j = must(calloc(1, sizeof *j));
    j->r = r;
    j->id = *id;
    j->method = text(method, method_n);
    j->heads = text(heads, heads_n);
    for (char *p = j->heads; *p;) {
        char *end = strchr(p, '\n');
        if (!end) break;
        *end = 0;
        j->lines = must(realloc(j->lines, (j->n + 1) * sizeof *j->lines));
        j->lines[j->n++] = p;
        p = end + 1;
    }
    add(&r->url, url, url_n);
    j->body = body;
    j->size = body_n;
    j->u = u;
    j->has = has != 0;
    j->most = u == 0 ? 10 : u == 1 ? 20 : 50;
    j->quiet = u == 1 && ms < 0;
    j->idle = u == 0 || j->quiet;
    j->limit = j->quiet ? 300000 : ms;  /* Node gives up after 300 seconds of silence */
    return j;
}

/* One request, from start to end. Returns the number of the reply. */
int64_t ulf_net_go(const uint8_t *method, size_t method_n, const uint8_t *url, size_t url_n, const uint8_t *heads, size_t heads_n,
                   const uint8_t *body, size_t body_n, int64_t has, int64_t ms, int64_t u) {
    int64_t id;
    job *j = made(&id, method, method_n, url, url_n, heads, heads_n, body, body_n, has, ms, u);
    if (j) run(&j, 1, 1);
    return id;
}

/* Several requests at the same time: begin, start each of them, then together sends them all and waits.
   begin also forgets what an error left behind: requests that were never sent, and answers that nobody asked for. */
void ulf_net_begin(void) {
    while (queued) forget(waiting[--queued]);
    for (; from < to_; from++) if (!replies[from]->taken) drop(&replies[from]->body);
    from = to_ = count;
}
int64_t ulf_net_start(const uint8_t *method, size_t method_n, const uint8_t *url, size_t url_n, const uint8_t *heads, size_t heads_n,
                      const uint8_t *body, size_t body_n, int64_t has, int64_t ms, int64_t u, int64_t first) {
    int64_t id;
    job *j = made(&id, method, method_n, url, url_n, heads, heads_n, body, body_n, has, ms, u);
    to_ = count;
    if (!j) return id;
    j->body = j->copy = (uint8_t *)text(body, body_n);
    j->first = first != 0;
    if (queued == seats) waiting = must(realloc(waiting, (seats = seats * 2 + 8) * sizeof *waiting));
    waiting[queued++] = j;
    return id;
}
int64_t ulf_net_together(int64_t most) {
    size_t n = queued;
    queued = 0;
    return n ? run(waiting, n, most < 1 ? 1 : most > MOST ? MOST : (size_t)most) : 0;
}

static buf *part(int64_t id, int64_t what) {
    if (id < 1 || (uint64_t)id > count || what < 0 || what > 4) return NULL;
    reply *r = replies[id - 1];
    return (buf *[]){&r->reason, &r->url, &r->heads, &r->body, &r->err}[what];
}
/* what: 0-4 the size of a text, 5 fail, 6 status, 7 cut, 8 was it read, 9 forget the body, 10 somebody wants this answer */
int64_t ulf_net_num(int64_t id, int64_t what) {
    buf *b = part(id, what);
    if (b) return (int64_t)b->n;
    if (id < 1 || (uint64_t)id > count) return -1;
    reply *r = replies[id - 1];
    if (what == 9) { drop(&r->body); r->read = 1; }
    if (what == 10) r->taken = 1;
    return what == 5 ? r->fail : what == 6 ? r->status : what == 7 ? r->cut : what == 8 ? r->read : 0;
}
void ulf_net_copy(int64_t id, int64_t what, uint8_t *out, size_t n) {
    buf *b = part(id, what);
    if (b && b->n && n <= b->n) memcpy(out, b->p, n);
}

/* The size of an environment variable, or -1. */
int64_t ulf_net_env(const uint8_t *name, size_t n) {
    char *s = text(name, n), *v = getenv(s);
    free(s);
    return v ? (int64_t)strlen(v) : -1;
}
void ulf_net_envcopy(const uint8_t *name, size_t n, uint8_t *out, size_t size) {
    char *s = text(name, n), *v = getenv(s);
    free(s);
    if (v && size <= strlen(v)) memcpy(out, v, size);
}
void ulf_net_nap(int64_t ms) {
    struct timespec t = {(time_t)(ms / 1000), (long)(ms % 1000) * 1000000};
    while (ms > 0 && nanosleep(&t, &t) && errno == EINTR) {}
}
