/* LP64 fixture for the selected vtballoon_mem_available body, not a kernel. */
#include <limits.h>
#include <stdint.h>
#include <stdio.h>

typedef unsigned long u_long;
typedef unsigned int u_int;
_Static_assert(CHAR_BIT == 8 && sizeof(long) == 8 && sizeof(void *) == 8 && UINT_MAX == UINT32_MAX, "LP64");
#define __unused
#define PAGE_SIZE 4096
#define ptoa(n) ((n) << 12)
struct vtballoon_softc;
static struct { u_int v_free_target, v_inactive_target; } vm_cnt;
static u_int f, i;
static char events[4];
static unsigned reads;
static u_int vm_free_count(void) { events[reads++] = 'F'; return f; }
static u_int vm_inactive_count(void) { events[reads++] = 'I'; return i; }

/* SELECTED_BODY */

int main(void) {
    while (scanf("%u%u%u%u", &f, &vm_cnt.v_free_target, &i, &vm_cnt.v_inactive_target) == 4) {
        reads = 0;
        uint64_t bytes = vtballoon_mem_available(/* ARG */);
        events[reads] = '\0';
        printf("%lu %s\n", (u_long)bytes, events);
    }
}
