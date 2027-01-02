#include <malloc.h>
#include <stdint.h>

uint64_t measure_live_bytes(void) {
    struct mallinfo2 m = mallinfo2();
    return (uint64_t)m.uordblks + (uint64_t)m.hblkhd;
}
