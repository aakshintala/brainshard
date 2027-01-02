/* Brainshard's C interface, for conversations in text and live talk, and for single calls and jobs. "The C interface,
   as built" in docs/design.md lists every input and output, and how to build the library.

   The library does nothing by itself: no network, no files, no clock, no threads. You give a conversation an input
   with brainshard_step or brainshard_bytes, then read with brainshard_output what it asks you to do and what
   happened. Do each request, and give its answer back as an input with the same id. A single call is a conversation
   here too, and has inputs of its own.

   Calls on one conversation must not overlap. Any thread may make the next one, and different conversations can be
   used at the same time. Text is UTF-8, given as a pointer and a length, with no zero at the end. NULL with length 0
   is empty. The library keeps no pointer after a call. */
#ifndef BRAINSHARD_H
#define BRAINSHARD_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* What brainshard_step, brainshard_bytes and brainshard_free return. */
enum {
    /* A fault in the library, which it caught. The conversation of the call can't go on: free it. Others are not
       touched. What its log holds is safe, so a new conversation can open that log. */
    BRAINSHARD_FAULT = 0,
    BRAINSHARD_OK = 1,
    /* The input can't be read. Nothing changed. */
    BRAINSHARD_BAD_INPUT = 2,
    /* There is no such conversation, or a fault has ended it. */
    BRAINSHARD_NO_CONVERSATION = 3
};

/* A new conversation with this model, or 0 if there can't be one. With an empty model it is a single call, whose model
   comes with the call. `run` is a number that no other conversation over
   the same log has had. `reasons` says whether the model is one that reasons, and means
   nothing for a single call. Free it with brainshard_free. */
uint64_t brainshard_new(uint64_t run, const uint8_t *model, size_t model_len, bool reasons);

/* Give one input, which is a JSON object. */
uint32_t brainshard_step(uint64_t conversation, const uint8_t *input, size_t input_len);

/* Give the next bytes of the reply to the `send`, `send_media` or `get` request with id {run, n}, cut anywhere. */
uint32_t brainshard_bytes(uint64_t conversation, uint64_t run, uint64_t n, const uint8_t *bytes, size_t bytes_len);

/* How many bytes the last input led to: a JSON list of requests and events. They are written to `out` only if they
   all fit, so call it with NULL and 0 first to learn the length. They stay until the next input that can be read.
   0 if there is no such conversation, or a fault has ended it. */
uint64_t brainshard_output(uint64_t conversation, uint8_t *out, size_t out_len);

/* Free a conversation, also one that a fault has ended. */
uint32_t brainshard_free(uint64_t conversation);

/* Why the last call on this thread had a fault. The code is 0 if it had none. */
int32_t blood_last_trap_code(void);
const char *blood_last_trap_msg(void);

/* A thread that the library did not start, and that ends before the program does, calls these around its use of the
   library, so that the memory the library keeps for it is given back. */
int32_t blood_thread_enter(void);
void blood_thread_leave(void);

#ifdef __cplusplus
}
#endif

#endif
