// Stand-in for Wire with a simulated MPR121 behind it.
#pragma once
#include "Arduino.h"

struct Mpr121Sim {
  bool present = true;
  uint8_t reg[256];
  int electrode[13];                             // the 10-bit filtered value of each electrode
  int noise = 0;                                 // +/- counts of random noise per read
  Mpr121Sim() { memset(reg, 0, sizeof reg); for (int i = 0; i < 13; i++) electrode[i] = 0; }
  void write(uint8_t r, uint8_t v) {
    if (r == 0x80 && v == 0x63) { memset(reg, 0, sizeof reg); reg[0x5D] = 0x24; return; }
    reg[r] = v;
  }
  uint8_t read(uint8_t r) {
    if (r >= 0x04 && r <= 0x1D) {
      int e = (r - 0x04) / 2;
      bool running = (reg[0x5E] & 0x0F) > e;      // only enabled electrodes produce data
      int v = running ? electrode[e] + (noise ? (rand() % (2 * noise + 1)) - noise : 0) : 0;
      if (v < 0) v = 0;
      if (v > 1023) v = 1023;
      return ((r - 0x04) % 2 == 0) ? (v & 0xFF) : ((v >> 8) & 0x03);
    }
    return reg[r];
  }
};
extern Mpr121Sim mpr;

struct TwoWire {
  uint8_t addr = 0, pointer = 0, tx[8], txLen = 0, rxLeft = 0;
  void begin() {}
  void setClock(uint32_t) {}
  void beginTransmission(uint8_t a) { addr = a; txLen = 0; }
  size_t write(uint8_t b) { if (txLen < 8) tx[txLen++] = b; return 1; }
  uint8_t endTransmission(bool stop = true) {
    (void)stop;
    if (!mpr.present || addr != 0x5A) return 2;  // NACK
    if (txLen >= 1) pointer = tx[0];
    if (txLen >= 2) mpr.write(tx[0], tx[1]);
    return 0;
  }
  uint8_t requestFrom(uint8_t a, uint8_t count) {
    if (!mpr.present || a != 0x5A) { rxLeft = 0; return 0; }
    rxLeft = count;
    return count;
  }
  int read() { if (!rxLeft) return -1; rxLeft--; return mpr.read(pointer++); }
};
extern TwoWire Wire;
