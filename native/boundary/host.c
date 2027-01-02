/* Runs the cases in a file against the library, through brainshard.h alone. run.py builds it. cases.txt says how a
   case is written. The second argument says how:
   "one" makes every call on one thread, "threads" makes each on a thread of its own, one after the other, and
   "together" gives each conversation of a case a thread, and runs them all at the same time. */
#include "brainshard.h"
#include "generated.h" /* What Blood says the functions are: a difference from brainshard.h does not compile. */

#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint64_t conversations[26];
static atomic_int checks, wrong, inside, overlaps;

struct call {
    char *text, *expected;
    int line;
};
struct run {
    const char *name;
    struct call *calls;
    int count;
    char letter; /* Only the calls on this conversation, or 0 for all. */
    pthread_barrier_t *start;
};

/* Around each call that takes a step, to know that two conversations were really inside the library at once. */
static void enter(void) { if (atomic_fetch_add(&inside, 1) > 0) atomic_fetch_add(&overlaps, 1); }
static void leave(void) { atomic_fetch_sub(&inside, 1); }

static size_t unescape(char *text) {
    size_t to = 0;
    unsigned byte;
    for (size_t at = 0; text[at]; to++) {
        if (text[at] == '%' && sscanf(text + at + 1, "%2x", &byte) == 1) {
            text[to] = (char)byte;
            at += 3;
        } else {
            text[to] = text[at++];
        }
    }
    return to;
}

static void act(char *action, char *result, size_t size) {
    static const char *names[] = {"fault", "ok", "bad input", "no conversation"};
    char verb[8], letter;
    unsigned long long run = 0, n = 0;
    int at = 0;
    uint32_t status = 99;
    if (sscanf(action, "%7s %c%n", verb, &letter, &at) != 2 || letter < 'a' || letter > 'z') {
        snprintf(result, size, "the case can't be read");
        return;
    }
    uint64_t *c = &conversations[letter - 'a'];
    char *rest = action + at + (action[at] == ' ');
    if (!strcmp(verb, "new") && sscanf(rest, "%llu %n", &run, &at) == 1) {
        size_t len = unescape(rest + at);
        *c = brainshard_new(run, (uint8_t *)rest + at, len, false);
        status = *c != 0 ? BRAINSHARD_OK : BRAINSHARD_NO_CONVERSATION;
    } else if (!strcmp(verb, "step")) {
        size_t len = unescape(rest);
        enter();
        status = brainshard_step(*c, (uint8_t *)rest, len);
        leave();
    } else if (!strcmp(verb, "bytes") && sscanf(rest, "%llu %llu %n", &run, &n, &at) == 2) {
        size_t len = unescape(rest + at);
        enter();
        status = brainshard_bytes(*c, run, n, (uint8_t *)rest + at, len);
        leave();
    } else if (!strcmp(verb, "free")) {
        status = brainshard_free(*c);
    }
    if (status > 3 || (status == BRAINSHARD_FAULT) != (blood_last_trap_code() != 0)) {
        snprintf(result, size, "status %u, trap code %d", status, blood_last_trap_code());
        return;
    }
    size_t used = (size_t)snprintf(result, size, "%s", names[status]);
    uint64_t len = brainshard_output(*c, NULL, 0);
    if (len == 0 || strcmp(verb, "new") == 0) return;
    /* One byte too few must leave the buffer alone. */
    char *out = calloc(1, len + 1);
    if (brainshard_output(*c, (uint8_t *)out, len - 1) != len || out[0] != 0) {
        snprintf(result, size, "a short buffer was written to");
    } else {
        brainshard_output(*c, (uint8_t *)out, len);
        snprintf(result + used, size - used, " %s", out);
    }
    free(out);
}

static void check(const char *name, const struct call *call) {
    char result[1 << 16], *text = strdup(call->text); /* act changes it, and a case can run again. */
    act(text, result, sizeof result);
    free(text);
    checks++;
    if (!strcmp(call->expected, result)) return;
    wrong++;
    printf("%s, line %d\n  expected %s\n  got      %s\n", name, call->line, call->expected, result);
}

static void *on_thread(void *given) {
    struct run *run = given;
    blood_thread_enter();
    if (run->start) pthread_barrier_wait(run->start);
    for (int i = 0; i < run->count; i++) {
        if (!run->letter || strchr(run->calls[i].text, ' ')[1] == run->letter) check(run->name, &run->calls[i]);
    }
    blood_thread_leave();
    return NULL;
}

static void start(pthread_t *thread, struct run *run) {
    if (pthread_create(thread, NULL, on_thread, run)) exit(2);
}

static void run_together(const char *name, struct call *calls, int count) {
    pthread_t threads[26];
    struct run runs[26];
    pthread_barrier_t barrier;
    int letters = 0;
    for (char letter = 'a'; letter <= 'z'; letter++) {
        for (int i = 0; i < count; i++) {
            if (strchr(calls[i].text, ' ')[1] != letter) continue;
            runs[letters++] = (struct run){name, calls, count, letter, &barrier};
            break;
        }
    }
    if (letters == 0) return;
    pthread_barrier_init(&barrier, NULL, (unsigned)letters);
    for (int i = 0; i < letters; i++) start(&threads[i], &runs[i]);
    for (int i = 0; i < letters; i++) pthread_join(threads[i], NULL);
    pthread_barrier_destroy(&barrier);
}

static void run_case(const char *name, struct call *calls, int count, const char *mode) {
    memset(conversations, 0, sizeof conversations);
    if (!strcmp(mode, "together")) {
        /* A call is short, so one pass may not overlap where it matters. */
        for (int pass = 0; pass < 200 && wrong == 0; pass++) run_together(name, calls, count);
        return;
    }
    for (int i = 0; i < count; i++) {
        pthread_t thread;
        struct run one = {name, &calls[i], 1, 0, NULL};
        if (!strcmp(mode, "threads")) {
            start(&thread, &one);
            pthread_join(thread, NULL);
        } else {
            check(name, &calls[i]);
        }
    }
}

int main(int argc, char **argv) {
    static char line[1 << 16], name[256];
    static struct call calls[256];
    FILE *cases = argc == 3 ? fopen(argv[1], "r") : NULL;
    int count = 0;
    if (!cases) return 2;
    for (int number = 1; fgets(line, sizeof line, cases); number++) {
        line[strcspn(line, "\n")] = 0;
        if (line[0] == '#' || line[0] == 0) continue;
        if (!strncmp(line, "case ", 5)) {
            if (count > 0 && !calls[count - 1].expected) return 2;
            run_case(name, calls, count, argv[2]);
            count = 0;
            snprintf(name, sizeof name, "%s", line + 5);
        } else if (line[0] == '=') {
            if (count == 0 || calls[count - 1].expected) return 2;
            calls[count - 1].expected = strdup(line + 2);
            calls[count - 1].line = number;
        } else {
            if (count == 256 || !strchr(line, ' ') || (count > 0 && !calls[count - 1].expected)) return 2;
            calls[count++] = (struct call){strdup(line), NULL, number};
        }
    }
    if (count > 0 && !calls[count - 1].expected) return 2;
    run_case(name, calls, count, argv[2]);
    printf("%d checks, %d wrong\n", checks, wrong);
    if (!strcmp(argv[2], "together") && overlaps == 0) {
        printf("no two calls overlapped\n");
        return 1;
    }
    return wrong != 0 || checks == 0;
}
