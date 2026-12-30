/* One client at a time. Only the parent has the listening and accepted sockets.
   The worker runs Blood http and the user program. Each fragment sent to the
   worker gets one reply: more input needed (possibly 100 Continue), or a full
   HTTP response. A zero-length input abandons a partial request. */
#include <arpa/inet.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { IO_MS = 3000, WORK_MS = 10000, MAX_REPLY = 64 << 20, RESTARTS = 5 };
static volatile sig_atomic_t stopping;
static int channel;
static void stop(int sig) { (void)sig; stopping = 1; }

static int64_t millis(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
int64_t ulf_server_now(void) { return (int64_t)time(NULL) * 1000000000; }

/* Absolute deadlines, so a trickle of bytes cannot keep the only slot busy. */
static int ready(int fd, short events, int64_t until) {
    struct pollfd p = {fd, events, 0};
    while (!stopping) {
        int64_t left = until ? until - millis() : -1;
        if (until && left <= 0) return 0;
        int n = poll(&p, 1, (int)left);
        if (n >= 0 || errno != EINTR) return n;
    }
    return -1;
}

static int transfer(int fd, void *buf, size_t n, int writing, int64_t until) {
    unsigned char *p = buf;
    while (n) {
        if (ready(fd, writing ? POLLOUT : POLLIN, until) <= 0) return 0;
        ssize_t done = writing ? send(fd, p, n, MSG_DONTWAIT) : recv(fd, p, n, MSG_DONTWAIT);
        if (done < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
        if (done <= 0) return 0;
        p += done;
        n -= (size_t)done;
    }
    return 1;
}

/* The worker's end of the socket pair. EOF means the supervisor went away. */
int64_t ulf_server_read(unsigned char *buf, size_t size) {
    uint32_t n;
    if (!transfer(channel, &n, sizeof n, 0, 0) || n > size ||
        !transfer(channel, buf, n, 0, 0)) return -1;
    return n;
}
void ulf_server_send(const unsigned char *buf, size_t size, int64_t more) {
    if (size > MAX_REPLY) {
        fprintf(stderr, "ulf: worker reply exceeds 64 MiB\n");
        _exit(101);
    }
    uint32_t header[] = {(uint32_t)size, (uint32_t)more};
    if (!transfer(channel, header, sizeof header, 1, 0) ||
        !transfer(channel, (void *)buf, size, 1, 0)) _exit(0);
}

static void error_reply(int fd, const char *status) {
    char text[256];
    const char *body = "{\"detail\":\"Internal Server Error\"}";
    if (*status == '4') body = "{\"detail\":\"Request Timeout\"}";
    if (status[2] == '3') body = "{\"detail\":\"Service Unavailable\"}";
    int n = snprintf(text, sizeof text, "HTTP/1.1 %s\r\nConnection: close\r\n"
                     "Content-Type: application/json\r\nContent-Length: %zu\r\n\r\n%s",
                     status, strlen(body), body);
    if (n > 0 && (size_t)n < sizeof text) transfer(fd, text, n, 1, millis() + IO_MS);
}

/* False means a worker fault, not bad input or a client going away. */
static int request(int fd) {
    unsigned char bytes[16384];
    int64_t end = millis() + IO_MS;
    for (;;) {
        int waiting = ready(fd, POLLIN, end);
        ssize_t n = waiting > 0 ? recv(fd, bytes, sizeof bytes, MSG_DONTWAIT) : 0;
        if (n < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) continue;
        int64_t limit = millis() + WORK_MS;
        uint32_t len = n > 0 ? (uint32_t)n : 0;
        if (!transfer(channel, &len, sizeof len, 1, limit)) return 0;
        if (!len) {
            if (waiting == 0) error_reply(fd, "408 Request Timeout");
            return 1;
        }
        uint32_t header[2];
        if (!transfer(channel, bytes, len, 1, limit) ||
            !transfer(channel, header, sizeof header, 0, limit)) return 0;
        size_t size = header[0];
        if (size > MAX_REPLY) return 0;
        if (size) {
            /* Wait for the entire reply before committing any final status. */
            void *out = malloc(size);
            int done = out && transfer(channel, out, size, 0, limit);
            if (done) transfer(fd, out, size, 1, millis() + IO_MS);
            free(out);
            if (!done) return 0;
        }
        if (!header[1]) return 1;
    }
}

static void finish(int fd) {
    /* Drain unread input briefly after an early response (e.g. 413), so close
       need not reset the connection while the peer is reading our answer. */
    shutdown(fd, SHUT_WR);
    char bytes[16384];
    int64_t end = millis() + 100;
    while (ready(fd, POLLIN, end) > 0 && recv(fd, bytes, sizeof bytes, MSG_DONTWAIT) > 0) {}
    close(fd);
}

static void reap(pid_t worker) {
    close(channel);
    int status = 0;
    pid_t gone;
    do { gone = waitpid(worker, &status, WNOHANG); } while (gone < 0 && errno == EINTR);
    if (gone == 0) {
        kill(worker, SIGKILL);
        do { gone = waitpid(worker, &status, 0); } while (gone < 0 && errno == EINTR);
    }
    if (stopping) return;
    if (gone > 0 && WIFEXITED(status))
        fprintf(stderr, "ulf: worker exited with code %d\n", WEXITSTATUS(status));
    else if (gone > 0 && WIFSIGNALED(status))
        fprintf(stderr, "ulf: worker stopped by signal %d (timeout or worker failure)\n", WTERMSIG(status));
}

static pid_t spawn(int listener) {
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair) < 0) return -1;
    pid_t pid = fork();
    if (pid == 0) {
        signal(SIGINT, SIG_IGN);
        signal(SIGTERM, SIG_DFL);
        close(listener);
        close(pair[0]);
        channel = pair[1];
    } else {
        close(pair[1]);
        channel = pair[0];
        if (pid < 0) close(channel);
    }
    return pid;
}

int64_t ulf_server_start(const char *host, size_t len, int64_t port) {
    struct sockaddr_in addr = {0};
    char name[INET_ADDRSTRLEN];
    if (len >= sizeof name || port < 0 || port > 65535) return -1;
    memcpy(name, host, len);
    name[len] = 0;
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, name, &addr.sin_addr) != 1) return -1;
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    int yes = 1;
    socklen_t size = sizeof addr;
    if (listener < 0 || setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof yes) ||
        bind(listener, (struct sockaddr *)&addr, sizeof addr) || listen(listener, 128) ||
        getsockname(listener, (struct sockaddr *)&addr, &size)) {
        perror("ulf: cannot listen");
        if (listener >= 0) close(listener);
        return -1;
    }
    struct sigaction sa = {0};
    sa.sa_handler = stop;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    signal(SIGPIPE, SIG_IGN);
    printf("Listening on http://%s:%u\n", name, (unsigned)ntohs(addr.sin_port));
    fflush(stdout);

    /* At most five restarts in any rolling minute, then answer 503 until
       another restart is allowed. A broken handler cannot cause a fork loop. */
    int64_t recent[RESTARTS] = {0};
    int slot = 0, first = 1;
    pid_t pid = -1;
    while (!stopping) {
        int64_t now = millis();
        if (pid < 0 && now >= recent[slot]) {
            pid = spawn(listener);
            if (pid == 0) return 1;
            if (pid < 0) perror("ulf: cannot start worker");
            if (!first || pid < 0) {
                recent[slot] = now + 60000;
                slot = (slot + 1) % RESTARTS;
            }
            first = 0;
        }
        if (ready(listener, POLLIN, now + 500) <= 0) continue;
        int fd = accept(listener, NULL, NULL);
        if (fd < 0) continue;
        if (pid < 0) error_reply(fd, "503 Service Unavailable");
        else if (!request(fd)) {
            if (!stopping) error_reply(fd, "500 Internal Server Error");
            reap(pid);
            pid = -1;
        }
        finish(fd);
    }
    if (pid > 0) reap(pid);
    close(listener);
    return 0;
}
