// Minimal stand-in for the Arduino core so the sketch can run on a PC.
// Used only by the host test; never part of a board build.
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <string>

#define F(x) (x)

extern uint32_t sim_millis;
inline uint32_t millis() { return sim_millis; }
void sim_step(uint32_t ms);                      // advances time and lets the sensor model move
inline void delay(uint32_t ms) { sim_step(ms); }

struct SerialMock {
  std::string out;                               // everything the sketch printed
  std::string in;                                // bytes waiting to be read by the sketch
  void begin(unsigned long) {}
  int available() { return (int)in.size(); }
  int read() { if (in.empty()) return -1; char c = in[0]; in.erase(0, 1); return (unsigned char)c; }
  void print(const char *s) { out += s; }
  void print(char c) { out += c; }
  void print(int v) { out += std::to_string(v); }
  void print(long v) { out += std::to_string(v); }
  void print(unsigned int v) { out += std::to_string(v); }
  void print(unsigned long v) { out += std::to_string(v); }
  void println() { out += "\n"; }
  template <typename T> void println(T v) { print(v); out += "\n"; }
};
extern SerialMock Serial;
