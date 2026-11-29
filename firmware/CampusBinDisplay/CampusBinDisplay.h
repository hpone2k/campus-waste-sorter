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

// Sorting statistics for the idle statistics page. Material order: Metal, Plastic, Paper, General waste.
struct StationStats {
  uint32_t sorted[4] = {0, 0, 0, 0};
  uint32_t held = 0;
  float temperatureC = -1000;  // Below -273 means no reading.
  float humidityPct = -1;      // Negative means no reading.
};
// Draws the statistics page over the whole screen. The next showDisplay() redraws its artwork.
// hint is the small footer line (for example the touch page indicator); nullptr keeps the default.
void showStatsPage(const StationStats& stats, const char* hint = nullptr);

// XPT2046 touch: true while the screen is pressed. x/y are screen coordinates (approximate until calibrated).
bool readTouch(int& x, int& y);
// A titled page of label/value rows (up to 9) with a footer hint.
void showTextPage(const char* title, const char* const labels[], const char* const values[], int rows, const char* hint);
// One camera JPEG, scaled into the page. fresh=true redraws the page frame first.
bool showCameraFrame(const uint8_t* jpeg, size_t length, const char* caption, const char* hint, bool fresh);
// A centered message, for example while the camera is unavailable.
void showMessagePage(const char* title, const char* message, const char* hint);
