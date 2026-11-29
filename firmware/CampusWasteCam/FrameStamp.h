#pragma once

#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>

struct FrameStamp {
  char micros[21];  // Decimal uint64.
  char id[38];      // 16 hex digits, hyphen, decimal timestamp, terminator.
};

// esp_camera timestamps the first DMA buffer of each frame. Formatting the
// buffer's timestamp (rather than a request counter) preserves replay identity.
inline bool formatFrameStamp(FrameStamp& result, uint64_t bootId, int64_t seconds, int32_t micros) {
  if (seconds < 0 || micros < 0 || micros >= 1000000 ||
      (uint64_t)seconds > (UINT64_MAX - (uint32_t)micros) / 1000000u) return false;
  const uint64_t total = (uint64_t)seconds * 1000000u + (uint32_t)micros;
  snprintf(result.micros, sizeof(result.micros), "%" PRIu64, total);
  snprintf(result.id, sizeof(result.id), "%016" PRIx64 "-%s", bootId, result.micros);
  return true;
}
