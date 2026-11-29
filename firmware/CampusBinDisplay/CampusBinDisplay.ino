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
    setPanel(&panel_);
  }

 private:
  lgfx::Bus_SPI bus_;
  lgfx::Panel_ST7796 panel_;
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
