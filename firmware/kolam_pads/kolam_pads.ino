/*
  Kolam pad reader
  Author: Sanchita Sunil

  Reads 9 capacitive pads (3x3 grid under a 3 mm printed plate) and reports
  touches over serial at 115200 baud.

    T,<pad>      pad touched     (pad = 1..9, 1 = bottom-left, 9 = top-right)
    R,<pad>      pad released
    V,<9 raw values>,<9 deltas>   only in RAW mode, about 20 lines a second
    # ...        information for humans; the app ignores these lines

  Commands (send a line ending in newline):
    CAL          release everything and measure a fresh baseline (hands off!)
    RAW          start streaming raw values (T/R lines keep coming)
    RUN          stop streaming raw values

  One sketch covers three builds. Pick the sensor with SENSOR below:
    SENSOR_MPR121       MPR121 breakout on I2C. Works on an ESP32 and on an
                        Arduino Uno/Nano. No library needed, only Wire.
    SENSOR_ESP32_TOUCH  The ESP32's own touch pins. No extra chip.
*/

#define SENSOR_MPR121 1
#define SENSOR_ESP32_TOUCH 2

// ======================= SETTINGS: EDIT THESE =========================

#ifndef SENSOR
#define SENSOR SENSOR_ESP32_TOUCH
#endif

// "delta" = how far a pad's reading has moved from its untouched baseline,
// in the sensor's own counts. Find good numbers with RAW mode (see README):
// TOUCH_THRESHOLD about half of the delta of a firm touch, RELEASE_THRESHOLD
// about half of TOUCH_THRESHOLD. Index 0 is pad 1.
#if SENSOR == SENSOR_MPR121
const int16_t TOUCH_THRESHOLD[9]   = {8, 8, 8, 8, 8, 8, 8, 8, 8};
const int16_t RELEASE_THRESHOLD[9] = {4, 4, 4, 4, 4, 4, 4, 4, 4};
#elif defined(CONFIG_IDF_TARGET_ESP32)             // original ESP32: readings are small (tens)
const int16_t TOUCH_THRESHOLD[9]   = {6, 6, 6, 6, 6, 6, 6, 6, 6};
const int16_t RELEASE_THRESHOLD[9] = {3, 3, 3, 3, 3, 3, 3, 3, 3};
#else                                              // ESP32-S3 / S2: readings are in the tens of thousands
const int16_t TOUCH_THRESHOLD[9]   = {2500, 2500, 2500, 2500, 2500, 2500, 2500, 2500, 2500};
const int16_t RELEASE_THRESHOLD[9] = {1250, 1250, 1250, 1250, 1250, 1250, 1250, 1250, 1250};
#endif

const uint8_t  DEBOUNCE_TOUCH_SAMPLES   = 3;    // samples in a row above threshold = touch
const uint8_t  DEBOUNCE_RELEASE_SAMPLES = 4;    // samples in a row below threshold = release
const uint16_t SAMPLE_INTERVAL_MS       = 10;   // 100 samples a second
const uint8_t  SMOOTHING_SHIFT          = 2;    // low-pass strength: 0 = none, 2 = average of ~4
const uint16_t CALIBRATION_SAMPLES      = 64;   // averaged at boot and on CAL
const uint16_t BASELINE_TRACK_MS        = 200;  // slow drift tracking while untouched
const uint8_t  BASELINE_TRACK_SHIFT     = 4;    //   each step moves 1/16 of the way
const uint16_t NEGATIVE_RECOVER_MS      = 600;  // baseline taken with a hand on the pad: re-learn
const uint16_t RAW_INTERVAL_MS          = 50;   // RAW mode line rate

// --- MPR121 build ---
const uint8_t MPR121_ADDRESS = 0x5A;            // ADDR pin to GND (the default on breakouts)
const uint8_t PAD_TO_ELECTRODE[9] = {0, 1, 2, 3, 4, 5, 6, 7, 8};   // pad 1..9 -> ELE0..ELE8
const bool    MPR121_AUTOCONFIG   = true;       // let the chip pick the charge current per pad
const uint8_t MPR121_CHARGE_CURRENT_UA = 32;    // used only if AUTOCONFIG is false (1..63)
const uint8_t MPR121_VDD_TENTHS   = 33;         // supply voltage x10 (3.3 V -> 33)

// --- ESP32 touch-pin build ---  pad 1..9 -> GPIO (all are touch-capable pins)
#if defined(CONFIG_IDF_TARGET_ESP32)
const uint8_t PAD_TO_GPIO[9] = {4, 15, 13, 12, 14, 27, 33, 32, 2};     // original ESP32
#else
const uint8_t PAD_TO_GPIO[9] = {1, 2, 3, 4, 5, 6, 7, 8, 9};            // ESP32-S3: touch pins are GPIO 1..14
#endif
// Which way the numbers move when a finger arrives: -1 = they fall, +1 = they
// rise, 0 = pick automatically (falls on the original ESP32, rises on S2/S3).
// If RAW mode shows negative deltas while you touch a pad, set the other sign.
const int8_t ESP32_TOUCH_DIRECTION = 0;

// ===================== END OF SETTINGS ================================

#define NUM_PADS 9
#define FIX 4   // readings are kept multiplied by 16 so smoothing keeps fractions

#if SENSOR == SENSOR_MPR121
#include <Wire.h>
const int8_t TOUCH_DIRECTION = -1;              // MPR121 counts fall when touched
#elif SENSOR == SENSOR_ESP32_TOUCH
#if !defined(ARDUINO_ARCH_ESP32)
#error "SENSOR_ESP32_TOUCH needs an ESP32 board. Use SENSOR_MPR121 on an Arduino."
#endif
#if defined(CONFIG_IDF_TARGET_ESP32)
const int8_t TOUCH_DIRECTION = ESP32_TOUCH_DIRECTION != 0 ? ESP32_TOUCH_DIRECTION : -1;
#else
const int8_t TOUCH_DIRECTION = ESP32_TOUCH_DIRECTION != 0 ? ESP32_TOUCH_DIRECTION : 1;
#endif
#else
#error "Set SENSOR to SENSOR_MPR121 or SENSOR_ESP32_TOUCH"
#endif

int32_t filtered[NUM_PADS];     // smoothed reading, x16
int32_t baseline[NUM_PADS];     // untouched level, x16
bool    touched[NUM_PADS];
uint8_t debounceCount[NUM_PADS];
uint16_t negativeMs[NUM_PADS];
bool    sensorOk = false;
bool    rawMode = false;
uint32_t lastSampleMs = 0, lastTrackMs = 0, lastRawMs = 0, lastErrorMs = 0;
char    command[16];
uint8_t commandLen = 0;

// ------------------------------------------------------------ sensors
#if SENSOR == SENSOR_MPR121

void mprWrite(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPR121_ADDRESS);
  Wire.write(reg);
  Wire.write(value);
  Wire.endTransmission();
}

bool mprRead(uint8_t reg, uint8_t *buffer, uint8_t count) {
  Wire.beginTransmission(MPR121_ADDRESS);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((uint8_t)MPR121_ADDRESS, count) != count) return false;
  for (uint8_t i = 0; i < count; i++) buffer[i] = Wire.read();
  return true;
}

bool sensorBegin() {
  Wire.begin();
  Wire.setClock(400000);
  mprWrite(0x80, 0x63);                 // soft reset
  delay(5);
  uint8_t config2 = 0;
  if (!mprRead(0x5D, &config2, 1) || config2 != 0x24) return false;  // 0x24 = reset value
  mprWrite(0x5E, 0x00);                 // stop mode: registers can only be written here
  uint8_t current = MPR121_CHARGE_CURRENT_UA > 63 ? 63 : MPR121_CHARGE_CURRENT_UA;
  mprWrite(0x5C, current);              // 6 first-filter samples, charge current
  mprWrite(0x5D, 0x20);                 // 0.5 us charge time, 4 second-filter samples, 1 ms period
  if (MPR121_AUTOCONFIG) {
    // Targets from the data sheet: upper limit (VDD - 0.7) / VDD * 256
    uint16_t upper = (uint16_t)(((uint32_t)(MPR121_VDD_TENTHS - 7) * 256) / MPR121_VDD_TENTHS);
    mprWrite(0x7D, (uint8_t)upper);
    mprWrite(0x7E, (uint8_t)((upper * 65) / 100));
    mprWrite(0x7F, (uint8_t)((upper * 90) / 100));
    mprWrite(0x7B, 0x0B);               // auto-config and auto-reconfig on
  }
  mprWrite(0x5E, 0x80 | NUM_PADS);      // run, electrodes 0..8
  delay(300);                           // let auto-config settle
  return true;
}

bool sensorRead(uint32_t *out) {
  uint8_t data[18];                     // filtered data, ELE0..ELE8, low byte first
  if (!mprRead(0x04, data, 18)) return false;
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    uint8_t e = PAD_TO_ELECTRODE[pad];
    if (e > 8) return false;
    out[pad] = (uint32_t)data[2 * e] | ((uint32_t)(data[2 * e + 1] & 0x03) << 8);
  }
  return true;
}

const char *sensorName() { return "MPR121"; }

#else  // ESP32 touch pins

bool sensorBegin() {
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) touchRead(PAD_TO_GPIO[pad]);  // first read sets the pin up
  delay(100);
  return true;
}

bool sensorRead(uint32_t *out) {
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    out[pad] = (uint32_t)touchRead(PAD_TO_GPIO[pad]);
  }
  return true;
}

const char *sensorName() { return "ESP32_TOUCH"; }

#endif

// -------------------------------------------------------------- logic
int16_t deltaOf(uint8_t pad) {
  int32_t d = ((baseline[pad] - filtered[pad]) * -TOUCH_DIRECTION) >> FIX;
  if (d > 32767) d = 32767;
  if (d < -32768) d = -32768;
  return (int16_t)d;
}

void calibrate() {
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    if (touched[pad]) {                 // never leave the app with a stuck pad
      Serial.print(F("R,"));
      Serial.println(pad + 1);
    }
    touched[pad] = false;
    debounceCount[pad] = 0;
    negativeMs[pad] = 0;
  }
  uint32_t sum[NUM_PADS];
  uint32_t reading[NUM_PADS];
  uint16_t good = 0;
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) sum[pad] = 0;
  for (uint16_t n = 0; n < 8; n++) { sensorRead(reading); delay(5); }   // discard the first few
  for (uint16_t n = 0; n < CALIBRATION_SAMPLES; n++) {
    if (sensorRead(reading)) {
      for (uint8_t pad = 0; pad < NUM_PADS; pad++) sum[pad] += reading[pad];
      good++;
    }
    delay(5);
  }
  if (good == 0) {
    sensorOk = false;
    Serial.println(F("# ERR calibration failed: no readings from the sensor"));
    return;
  }
  Serial.print(F("# CAL baseline"));
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    baseline[pad] = (int32_t)((sum[pad] << FIX) / good);
    filtered[pad] = baseline[pad];
    Serial.print(pad == 0 ? ' ' : ',');
    Serial.print(baseline[pad] >> FIX);
  }
  Serial.println();
  Serial.println(F("# CAL OK"));
}

void samplePads(uint16_t elapsedMs) {
  uint32_t reading[NUM_PADS];
  if (!sensorRead(reading)) return;
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    int32_t value = (int32_t)(reading[pad] << FIX);
    filtered[pad] += (value - filtered[pad]) >> SMOOTHING_SHIFT;
    int16_t delta = deltaOf(pad);

    bool want = touched[pad] ? (delta > RELEASE_THRESHOLD[pad]) : (delta >= TOUCH_THRESHOLD[pad]);
    if (want == touched[pad]) {
      debounceCount[pad] = 0;
    } else if (++debounceCount[pad] >= (want ? DEBOUNCE_TOUCH_SAMPLES : DEBOUNCE_RELEASE_SAMPLES)) {
      touched[pad] = want;
      debounceCount[pad] = 0;
      Serial.print(want ? F("T,") : F("R,"));
      Serial.println(pad + 1);
    }

    // The baseline was learned with a finger on this pad: the reading now sits
    // well on the "less than untouched" side. Re-learn it.
    if (!touched[pad] && delta <= -RELEASE_THRESHOLD[pad]) {
      negativeMs[pad] += elapsedMs;
      if (negativeMs[pad] >= NEGATIVE_RECOVER_MS) {
        baseline[pad] = filtered[pad];
        negativeMs[pad] = 0;
      }
    } else {
      negativeMs[pad] = 0;
    }
  }
}

void trackBaselines() {
  // Follow slow drift (temperature, humidity) only while a pad is clearly idle.
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    int16_t delta = deltaOf(pad);
    if (!touched[pad] && debounceCount[pad] == 0 && delta < RELEASE_THRESHOLD[pad] && delta > -RELEASE_THRESHOLD[pad]) {
      baseline[pad] += (filtered[pad] - baseline[pad]) >> BASELINE_TRACK_SHIFT;
    }
  }
}

void printRaw() {
  Serial.print('V');
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    Serial.print(',');
    Serial.print(filtered[pad] >> FIX);
  }
  for (uint8_t pad = 0; pad < NUM_PADS; pad++) {
    Serial.print(',');
    Serial.print(deltaOf(pad));
  }
  Serial.println();
}

void runCommand(const char *text) {
  if (strcmp(text, "CAL") == 0) {
    Serial.println(F("# CAL start: hands off the plate"));
    calibrate();
  } else if (strcmp(text, "RAW") == 0) {
    rawMode = true;
    Serial.println(F("# RAW on: V,<9 raw>,<9 delta>"));
  } else if (strcmp(text, "RUN") == 0) {
    rawMode = false;
    Serial.println(F("# RAW off"));
  } else if (text[0] != 0) {
    Serial.print(F("# unknown command: "));
    Serial.println(text);
  }
}

void readCommands() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      command[commandLen] = 0;
      runCommand(command);
      commandLen = 0;
    } else if (commandLen < sizeof(command) - 1) {
      if (c >= 'a' && c <= 'z') c -= 32;
      if (c != ' ') command[commandLen++] = c;
    }
  }
}

void startSensor() {
  sensorOk = sensorBegin();
  if (sensorOk) {
    calibrate();
  }
}

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.print(F("# KOLAM pads v1 sensor="));
  Serial.println(sensorName());
  startSensor();
  lastSampleMs = lastTrackMs = lastRawMs = millis();
}

void loop() {
  readCommands();
  uint32_t now = millis();

  if (!sensorOk) {
    if (now - lastErrorMs >= 2000) {
      lastErrorMs = now;
      Serial.println(F("# ERR sensor not found: check wiring and power, retrying"));
      startSensor();
    }
    return;
  }

  if (now - lastSampleMs >= SAMPLE_INTERVAL_MS) {
    uint16_t elapsed = (uint16_t)(now - lastSampleMs);
    lastSampleMs = now;
    samplePads(elapsed);
  }
  if (now - lastTrackMs >= BASELINE_TRACK_MS) {
    lastTrackMs = now;
    trackBaselines();
  }
  if (rawMode && now - lastRawMs >= RAW_INTERVAL_MS) {
    lastRawMs = now;
    printRaw();
  }
}
