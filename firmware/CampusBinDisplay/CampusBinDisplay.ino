// Serial Monitor (115200 baud, Newline): send TEST, choose motor 1-4, then enter degrees.
// SAVE accepts each position. ANGLES lists the saved home and open angles.
#include <Arduino.h>
#include <LovyanGFX.hpp>

#include "CampusBinDisplay.h"
#include "CampusDisplayArt.h"
#include "ControllerBuild.h"

namespace {

class CampusLcd : public lgfx::LGFX_Device {
 public:
  CampusLcd() {
    auto spi = bus_.config();
    spi.spi_host = SPI2_HOST;
    spi.spi_mode = 0;
    spi.freq_write = 27000000;
    spi.freq_read = 16000000;
    spi.spi_3wire = false;
    spi.dma_channel = SPI_DMA_CH_AUTO;
    spi.pin_sclk = 12;
    spi.pin_mosi = 11;
    spi.pin_miso = 13;
    spi.pin_dc = 14;
    bus_.config(spi);
    panel_.setBus(&bus_);

    auto panel = panel_.config();
    panel.pin_cs = 10;
    panel.pin_rst = 21;
    panel.bus_shared = true;
    panel_.config(panel);

    // XPT2046 resistive touch on the same SPI2 bus (T_CS 39, T_IRQ 40).
    auto touch = touch_.config();
    touch.spi_host = SPI2_HOST;
    touch.freq = 1000000;
    touch.pin_sclk = 12;
    touch.pin_mosi = 11;
    touch.pin_miso = 13;
    touch.pin_cs = 39;
    touch.pin_int = 40;
    touch.bus_shared = true;
    touch.x_min = 300;
    touch.x_max = 3900;
    touch.y_min = 300;
    touch.y_max = 3900;
    touch.offset_rotation = 0;
    touch_.config(touch);
    panel_.setTouch(&touch_);
    setPanel(&panel_);
  }

 private:
  lgfx::Bus_SPI bus_;
  lgfx::Panel_ST7796 panel_;
  lgfx::Touch_XPT2046 touch_;
};

CampusLcd lcd;
bool initialized = false;
bool screenDrawn = false;
DisplayScreen currentScreen = DisplayScreen::Ready;
AvailableSpace readings;

int displayPercent(int value) {
  return value >= 0 && value <= 100 ? value : -1;
}

constexpr int kFooterX[] = {20, 134, 248, 362};
constexpr uint16_t kTrackColor = lgfx::color565(0x30, 0x48, 0x3d);
constexpr uint16_t kBarColors[] = {
  lgfx::color565(0xa8, 0xc9, 0xb3), lgfx::color565(0x86, 0xcb, 0xbb),
  lgfx::color565(0xc8, 0xd9, 0x87), lgfx::color565(0xe5, 0xbb, 0x84)
};

// Build the two antialiased ink palettes once. Each overlay is streamed a row
// at a time, so the 480 x 320 display never needs a full-screen framebuffer.
lgfx::rgb565_t numberInk[256];
#if CAMPUS_DISPLAY_DEMO
lgfx::rgb565_t demoInk[256];
#endif

void prepareInk(lgfx::rgb565_t* palette, int red, int green, int blue) {
  for (int alpha = 0; alpha < 256; ++alpha) {
    const int inverse = 255 - alpha;
    palette[alpha].set((0x14 * inverse + red * alpha + 127) / 255,
                       (0x2b * inverse + green * alpha + 127) / 255,
                       (0x23 * inverse + blue * alpha + 127) / 255);
  }
}

void drawCompartment(int index, int percent) {
  constexpr int kGlyphWidth = 15, kGlyphHeight = 26, kValueWidth = 4 * kGlyphWidth;
  char text[5] = "-";
  if (percent >= 0) snprintf(text, sizeof(text), "%d%%", percent);
  const int length = strlen(text);
  const int x = kFooterX[index];
  lgfx::rgb565_t line[kValueWidth];
  for (int row = 0; row < kGlyphHeight; ++row) {
    for (int col = 0; col < kValueWidth; ++col) {
      const int pos = col / kGlyphWidth;
      uint8_t alpha = 0;
      if (pos < length) {
        const char ch = text[pos];
        const int glyph = ch == '-' ? 11 : ch == '%' ? 10 : ch - '0';
        alpha = CampusDisplayArt::glyphs[glyph][row][col % kGlyphWidth];
      }
      line[col] = numberInk[alpha];
    }
    lcd.pushImage(x, 267 + row, kValueWidth, 1, line);
  }
  constexpr int kBarWidth = 96, kBarHeight = 5;
  const int filled = percent < 0 ? 0 : (kBarWidth * percent + 50) / 100;
  if (filled) lcd.fillRect(x, 300, filled, kBarHeight, kBarColors[index]);
  if (filled < kBarWidth) lcd.fillRect(x + filled, 300, kBarWidth - filled, kBarHeight, kTrackColor);
}

void updateReadings(const AvailableSpace& space, bool force) {
  const int previous[] = {readings.metal, readings.plastic, readings.paper, readings.general};
  const int next[] = {displayPercent(space.metal), displayPercent(space.plastic),
                      displayPercent(space.paper), displayPercent(space.general)};
  readings = {next[0], next[1], next[2], next[3]};
  if (!initialized || !screenDrawn) return;
  lcd.startWrite();
  for (int i = 0; i < 4; ++i) {
    if (force || next[i] != previous[i]) drawCompartment(i, next[i]);
  }
  lcd.endWrite();
}

#if CAMPUS_DISPLAY_DEMO
void drawDemoTag() {
  lgfx::rgb565_t line[68];
  lcd.startWrite();
  for (int row = 0; row < 14; ++row) {
    for (int col = 0; col < 68; ++col) line[col] = demoInk[CampusDisplayArt::demoTag[row][col]];
    lcd.pushImage(392, 226 + row, 68, 1, line);
  }
  lcd.endWrite();
}

constexpr AvailableSpace kSampleSpace{68, 32, 52, 19};
constexpr DisplayScreen kOutcomes[] = {DisplayScreen::Metal, DisplayScreen::Plastic,
                                       DisplayScreen::Paper, DisplayScreen::General, DisplayScreen::Review};
uint32_t lastTransition = 0;
size_t nextOutcome = 0;
#endif

}  // namespace

void showDisplay(DisplayScreen screen, const AvailableSpace& space) {
  const size_t index = static_cast<size_t>(screen);
  if (index >= sizeof(CampusDisplayArt::screens) / sizeof(CampusDisplayArt::screens[0])) return;
  const bool redraw = !screenDrawn || screen != currentScreen;
  currentScreen = screen;
  if (initialized && redraw) {
    const auto& art = CampusDisplayArt::screens[index];
    screenDrawn = lcd.drawJpg(art.data, art.size, 0, 0);
#if CAMPUS_DISPLAY_DEMO
    if (screenDrawn) drawDemoTag();
#endif
  }
  updateReadings(space, redraw);
}

void showDisplay(DisplayScreen screen) {
  showDisplay(screen, readings);
}

void setAvailableSpace(const AvailableSpace& space) {
  updateReadings(space, false);
}

namespace {
constexpr uint16_t kPageBackground = lgfx::color565(0x14, 0x2b, 0x23);
constexpr uint16_t kPageInk = lgfx::color565(0xec, 0xf3, 0xdb);
constexpr uint16_t kPageMuted = lgfx::color565(0xa9, 0xba, 0x9f);
constexpr uint16_t kPageAccent = lgfx::color565(0xd1, 0xe4, 0x8c);

// Shared header for the drawn pages. The next artwork screen redraws in full afterwards.
void drawChrome(const char* title, const char* hint) {
  screenDrawn = false;
  lcd.fillScreen(kPageBackground);
  lcd.setFont(&lgfx::fonts::FreeSans9pt7b);
  lcd.setTextColor(kPageMuted);
  lcd.setTextDatum(lgfx::textdatum_t::top_left);
  lcd.drawString(title, 20, 16);
  lcd.setTextDatum(lgfx::textdatum_t::top_right);
  lcd.drawString(hint ? hint : "B01 / Cafeteria", 460, 16);
  lcd.drawFastHLine(20, 44, 440, kTrackColor);
}

// Width from the JPEG start-of-frame marker, or 0 if it cannot be found.
int jpegWidth(const uint8_t* data, size_t length) {
  size_t i = 2;
  while (i + 8 < length) {
    if (data[i] != 0xFF) { ++i; continue; }
    const uint8_t marker = data[i + 1];
    if (marker == 0xC0 || marker == 0xC1 || marker == 0xC2) return (data[i + 7] << 8) | data[i + 8];
    if (marker == 0xD8 || marker == 0x01 || marker == 0xFF || (marker >= 0xD0 && marker <= 0xD7)) { i += 2; continue; }
    i += 2 + ((data[i + 2] << 8) | data[i + 3]);
  }
  return 0;
}
}  // namespace

// Statistics page: shown between "Ready to sort" screens while idle, or pinned by touch.
void showStatsPage(const StationStats& stats, const char* hint) {
  if (!initialized) return;
  static const char* const kNames[] = {"Metal", "Plastic", "Paper", "General waste"};
  char text[64];
  uint32_t total = 0, top = 1;
  for (uint32_t count : stats.sorted) {
    total += count;
    if (count > top) top = count;
  }
  lcd.startWrite();
  drawChrome("Campus Waste", hint);

  lcd.setTextDatum(lgfx::textdatum_t::top_left);
  lcd.setTextColor(kPageAccent);
  lcd.drawString("SORTING STATISTICS", 20, 56);
  snprintf(text, sizeof(text), "%lu", static_cast<unsigned long>(total));
  lcd.setFont(&lgfx::fonts::FreeSansBold24pt7b);
  lcd.setTextColor(kPageInk);
  lcd.drawString(text, 20, 78);
  const int numberWidth = lcd.textWidth(text);
  lcd.setFont(&lgfx::fonts::FreeSans12pt7b);
  lcd.drawString(total == 1 ? "item sorted" : "items sorted", 20 + numberWidth + 12, 96);

  for (int i = 0; i < 4; ++i) {
    const int y = 142 + i * 34;
    lcd.setFont(&lgfx::fonts::FreeSans9pt7b);
    lcd.setTextColor(kPageInk);
    lcd.setTextDatum(lgfx::textdatum_t::top_left);
    lcd.drawString(kNames[i], 20, y);
    constexpr int kBarX = 160, kBarWidth = 230, kBarHeight = 10;
    lcd.fillRoundRect(kBarX, y + 4, kBarWidth, kBarHeight, 3, kTrackColor);
    const int filled = static_cast<int>((uint64_t(kBarWidth) * stats.sorted[i] + top / 2) / top);
    if (stats.sorted[i]) lcd.fillRoundRect(kBarX, y + 4, filled < 6 ? 6 : filled, kBarHeight, 3, kBarColors[i]);
    snprintf(text, sizeof(text), "%lu", static_cast<unsigned long>(stats.sorted[i]));
    lcd.setTextDatum(lgfx::textdatum_t::top_right);
    lcd.drawString(text, 460, y);
  }

  char climate[40] = "No climate reading";
  if (stats.temperatureC > -273 && stats.humidityPct >= 0)
    snprintf(climate, sizeof(climate), "%.1f C   %.0f%% humidity", stats.temperatureC, stats.humidityPct);
  else if (stats.temperatureC > -273)
    snprintf(climate, sizeof(climate), "%.1f C", stats.temperatureC);
  snprintf(text, sizeof(text), "Held %lu   |   %s", static_cast<unsigned long>(stats.held), climate);
  lcd.drawFastHLine(20, 282, 440, kTrackColor);
  lcd.setFont(&lgfx::fonts::FreeSans9pt7b);
  lcd.setTextColor(kPageMuted);
  lcd.setTextDatum(lgfx::textdatum_t::top_left);
  lcd.drawString(text, 20, 292);
  lcd.endWrite();
}

bool readTouch(int& x, int& y) {
  if (!initialized) return false;
  int32_t tx = 0, ty = 0;
  if (!lcd.getTouch(&tx, &ty)) return false;
  x = tx;
  y = ty;
  return true;
}

void showTextPage(const char* title, const char* const labels[], const char* const values[], int rows, const char* hint) {
  if (!initialized) return;
  lcd.startWrite();
  drawChrome(title, hint);
  lcd.setFont(&lgfx::fonts::FreeSans9pt7b);
  lcd.setTextDatum(lgfx::textdatum_t::top_left);
  for (int i = 0; i < rows && i < 9; ++i) {
    const int y = 58 + i * 28;
    lcd.setTextColor(kPageMuted);
    lcd.drawString(labels[i], 20, y);
    lcd.setTextColor(kPageInk);
    lcd.drawString(values[i], 140, y);
  }
  lcd.endWrite();
}

bool showCameraFrame(const uint8_t* jpeg, size_t length, const char* caption, const char* hint, bool fresh) {
  if (!initialized) return false;
  constexpr int kX = 80, kY = 50, kWidth = 320, kHeight = 240;
  const int width = jpegWidth(jpeg, length);
  float scale = width > 0 ? float(kWidth) / width : 0.5f;
  if (scale > 1.0f) scale = 1.0f;
  lcd.startWrite();
  if (fresh) {
    drawChrome("Live camera", hint);
    lcd.drawRect(kX - 1, kY - 1, kWidth + 2, kHeight + 2, kTrackColor);
  }
  const bool ok = lcd.drawJpg(jpeg, length, kX, kY, kWidth, kHeight, 0, 0, scale);
  lcd.fillRect(20, 294, 440, 22, kPageBackground);
  lcd.setFont(&lgfx::fonts::FreeSans9pt7b);
  lcd.setTextColor(kPageMuted);
  lcd.setTextDatum(lgfx::textdatum_t::top_left);
  lcd.drawString(caption, 20, 296);
  lcd.endWrite();
  return ok;
}

void showMessagePage(const char* title, const char* message, const char* hint) {
  if (!initialized) return;
  lcd.startWrite();
  drawChrome(title, hint);
  lcd.setFont(&lgfx::fonts::FreeSans12pt7b);
  lcd.setTextColor(kPageInk);
  lcd.setTextDatum(lgfx::textdatum_t::middle_center);
  lcd.drawString(message, 240, 170);
  lcd.endWrite();
}

void setup() {
#if !CAMPUS_DISPLAY_DEMO
  beginBinController();
#endif
  // The XPT2046 shares SPI. Keep its chip select inactive while driving the LCD.
  pinMode(39, OUTPUT);
  digitalWrite(39, HIGH);
  initialized = lcd.init();
  if (!initialized) return;
  lcd.setRotation(1);
  prepareInk(numberInk, 0xec, 0xf3, 0xdb);
#if CAMPUS_DISPLAY_DEMO
  prepareInk(demoInk, 0xa9, 0xba, 0x9f);
  showDisplay(DisplayScreen::Ready, kSampleSpace);
  lastTransition = millis();
#else
  showDisplay(DisplayScreen::Ready);
#endif
}

void loop() {
#if CAMPUS_DISPLAY_DEMO
  if (!initialized) return;
  const uint32_t now = millis();
  const bool ready = currentScreen == DisplayScreen::Ready;
  const bool checking = currentScreen == DisplayScreen::Checking;
  const uint32_t interval = ready ? 2800 : checking ? 1500 : 3800;
  if (now - lastTransition < interval) return;
  lastTransition = now;
  if (ready) {
    showDisplay(DisplayScreen::Checking);
  } else if (checking) {
    showDisplay(kOutcomes[nextOutcome]);
    nextOutcome = (nextOutcome + 1) % (sizeof(kOutcomes) / sizeof(kOutcomes[0]));
  } else {
    showDisplay(DisplayScreen::Ready);
  }
#else
  pollBinController();
#endif
}
