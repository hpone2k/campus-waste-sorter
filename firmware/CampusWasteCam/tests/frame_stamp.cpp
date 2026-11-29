// Host-side test. No Arduino board, port, or camera is needed.
#include "../FrameStamp.h"
#include <assert.h>
#include <string.h>

int main() {
  FrameStamp first{}, repeated{}, next{}, reboot{};
  const uint64_t boot = UINT64_C(0x123456789abcdef0);
  assert(formatFrameStamp(first, boot, 4295, 123456));
  assert(strcmp(first.micros, "4295123456") == 0);  // Beyond 32-bit microseconds.
  assert(strcmp(first.id, "123456789abcdef0-4295123456") == 0);
  assert(formatFrameStamp(repeated, boot, 4295, 123456) && strcmp(first.id, repeated.id) == 0);
  assert(formatFrameStamp(next, boot, 4295, 123457) && strcmp(first.id, next.id) != 0);
  assert(formatFrameStamp(reboot, boot + 1, 4295, 123456) && strcmp(first.id, reboot.id) != 0);
  assert(formatFrameStamp(first, 0, 0, 0) && strcmp(first.id, "0000000000000000-0") == 0);
  assert(formatFrameStamp(first, UINT64_MAX, 18446744073709LL, 551615));
  assert(strcmp(first.id, "ffffffffffffffff-18446744073709551615") == 0);
  assert(!formatFrameStamp(first, boot, 18446744073709LL, 551616));
  assert(!formatFrameStamp(first, boot, -1, 0));
  assert(!formatFrameStamp(first, boot, 1, -1));
  assert(!formatFrameStamp(first, boot, 1, 1000000));
}
