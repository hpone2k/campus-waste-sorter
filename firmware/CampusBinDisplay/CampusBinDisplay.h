#pragma once

#include <stdint.h>

// These IDs follow the artwork order. They are display states, not motor IDs.
enum class DisplayScreen : uint8_t { Ready, Checking, Metal, Plastic, Paper, General, Review };

// Available space in each compartment, from 0 (full) to 100 (empty).
// Leave an unknown measurement at -1.
struct AvailableSpace {
  int metal = -1;
  int plastic = -1;
  int paper = -1;
  int general = -1;
};

void showDisplay(DisplayScreen screen);
void showDisplay(DisplayScreen screen, const AvailableSpace& space);
void setAvailableSpace(const AvailableSpace& space);
