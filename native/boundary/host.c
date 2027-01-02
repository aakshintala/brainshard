/* Runs the cases in a file against the library, through brainshard.h alone. run.py builds it. cases.txt says how a
   case is written. With a second argument, each call is made on a thread of its own. */
#include "brainshard.h"
#include "generated.h" /* What Blood says the functions are: a difference from brainshard.h does not compile. */

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint64_t conversations[26];
static char *action;
static char result[1 << 16];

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

static void act(void) {
    static const char *names[] = {"fault", "ok", "bad input", "no conversation"};
    char verb[8], letter;
    unsigned long long run = 0, n = 0;
    int at = 0;
    uint32_t status = 99;
    if (sscanf(action, "%7s %c%n", verb, &letter, &at) != 2 || letter < 'a' || letter > 'z') {
        snprintf(result, sizeof result, "the case can't be read");
        return;
    }
    uint64_t *c = &conversations[letter - 'a'];
    char *rest = action + at + (action[at] == ' ');
    if (!strcmp(verb, "new") && sscanf(rest, "%llu %n", &run, &at) == 1) {
        size_t len = unescape(rest + at);
        *c = brainshard_new(run, (uint8_t *)rest + at, len, false);
        status = *c != 0 ? BRAINSHARD_OK : BRAINSHARD_NO_CONVERSATION;
    } else if (!strcmp(verb, "step")) {
        status = brainshard_step(*c, (uint8_t *)rest, unescape(rest));
    } else if (!strcmp(verb, "bytes") && sscanf(rest, "%llu %llu %n", &run, &n, &at) == 2) {
        size_t len = unescape(rest + at);
        status = brainshard_bytes(*c, run, n, (uint8_t *)rest + at, len);
    } else if (!strcmp(verb, "free")) {
        status = brainshard_free(*c);
    }
    if (status > 3 || (status == BRAINSHARD_FAULT) != (blood_last_trap_code() != 0)) {
        snprintf(result, sizeof result, "status %u, trap code %d", status, blood_last_trap_code());
        return;
    }
    size_t used = (size_t)snprintf(result, sizeof result, "%s", names[status]);
    uint64_t len = brainshard_output(*c, NULL, 0);
    if (len == 0 || strcmp(verb, "new") == 0) return;
    /* One byte too few must leave the buffer alone. */
    char *out = calloc(1, len + 1);
    if (brainshard_output(*c, (uint8_t *)out, len - 1) != len || out[0] != 0) {
        snprintf(result, sizeof result, "a short buffer was written to");
    } else {
        brainshard_output(*c, (uint8_t *)out, len);
        snprintf(result + used, sizeof result - used, " %s", out);
    }
    free(out);
}

static void *on_thread(void *unused) {
    blood_thread_enter();
    act();
    blood_thread_leave();
    return unused;
}

int main(int argc, char **argv) {
    static char line[1 << 16], name[256], last[1 << 16];
    FILE *cases = argc > 1 ? fopen(argv[1], "r") : NULL;
    int checks = 0, wrong = 0;
    if (!cases) return 2;
    for (int number = 1; fgets(line, sizeof line, cases); number++) {
        line[strcspn(line, "\n")] = 0;
        if (line[0] == '#' || line[0] == 0) continue;
        if (!strncmp(line, "case ", 5)) {
            snprintf(name, sizeof name, "%s", line + 5);
            memset(conversations, 0, sizeof conversations);
        } else if (line[0] == '=') {
            checks++;
            if (!strcmp(line + 2, last)) continue;
            wrong++;
            printf("%s, line %d\n  expected %s\n  got      %s\n", name, number, line + 2, last);
        } else {
            pthread_t thread;
            action = line;
            if (argc > 2) {
                if (pthread_create(&thread, NULL, on_thread, NULL)) return 2;
                pthread_join(thread, NULL);
            } else {
                act();
            }
            strcpy(last, result);
        }
    }
    printf("%d checks, %d wrong\n", checks, wrong);
    return wrong != 0 || checks == 0;
}
