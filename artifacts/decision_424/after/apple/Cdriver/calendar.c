// Test only. Shift UTC on this isolated Streamlit child (including SQLite's now).
// Monotonic time and the actual host clock are unchanged.
#define _GNU_SOURCE
#include <stdlib.h>
#include <time.h>
#include <sys/time.h>
#include <sys/syscall.h>
#include <unistd.h>

static long delta(void) {
    const char *d = getenv("SYNTHETIC_SHIFT_SECONDS");
    return d ? atol(d) : 0;
}
int clock_gettime(clockid_t id, struct timespec *tp) {
    int rc = syscall(SYS_clock_gettime, id, tp);
    if (!rc && (id == CLOCK_REALTIME || id == CLOCK_REALTIME_COARSE))
        tp->tv_sec += delta();
    return rc;
}
int gettimeofday(struct timeval *tp, void *tz) {
    int rc = syscall(SYS_gettimeofday, tp, tz);
    if (!rc) tp->tv_sec += delta();
    return rc;
}
time_t time(time_t *out) {
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now)) return -1;
    if (out) *out = now.tv_sec;
    return now.tv_sec;
}
