// Host test for the pad firmware: runs the real sketch against a simulated
// MPR121 and checks what it prints. Build and run:  see run_host_test.sh
// Author: Sanchita Sunil
#include "Arduino.h"
#include "Wire.h"
#include <stdio.h>
#include <vector>

uint32_t sim_millis = 0;
SerialMock Serial;
Mpr121Sim mpr;
TwoWire Wire;
void sim_step(uint32_t ms) { sim_millis += ms; }

#include "../kolam_pads/kolam_pads.ino"

static int failures = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) failures++;
  printf("%s  %s\n", ok ? "PASS" : "FAIL", what);
}
static void run(uint32_t ms) { for (uint32_t i = 0; i < ms; i++) { loop(); sim_step(1); } }
static std::string take() { std::string s = Serial.out; Serial.out.clear(); return s; }
static int count(const std::string &hay, const std::string &needle) {
  int n = 0;
  for (size_t p = hay.find(needle); p != std::string::npos; p = hay.find(needle, p + 1)) n++;
  return n;
}
static std::vector<std::string> events(const std::string &out) {       // only T,/R, lines
  std::vector<std::string> ev;
  size_t start = 0;
  while (start < out.size()) {
    size_t end = out.find('\n', start);
    if (end == std::string::npos) end = out.size();
    std::string line = out.substr(start, end - start);
    if (line.size() == 3 && (line[0] == 'T' || line[0] == 'R') && line[1] == ',') ev.push_back(line);
    start = end + 1;
  }
  return ev;
}
static void idle(int level = 550) { for (int e = 0; e < 13; e++) mpr.electrode[e] = level + e; }
static void boot() { sim_millis += 1000; Serial.out.clear(); Serial.in.clear(); setup(); }
// index of the electrode wired to a pad (pad 1..9)
static int ele(int pad) { return PAD_TO_ELECTRODE[pad - 1]; }

int main() {
  srand(42);
  const int T = TOUCH_THRESHOLD[4], R = RELEASE_THRESHOLD[4];
  std::string out;

  printf("--- boot and calibration\n");
  idle(); mpr.noise = 1; boot(); out = take();
  check(out.find("# KOLAM pads v1 sensor=MPR121") != std::string::npos, "prints a banner with the sensor name");
  check(out.find("# CAL OK") != std::string::npos, "calibrates at boot");
  check((mpr.reg[0x5E] & 0x0F) == 9, "MPR121 is put in run mode with 9 electrodes");
  check(mpr.reg[0x7B] == 0x0B && mpr.reg[0x7D] == 201, "auto-configuration targets are set for 3.3 V");

  printf("--- idle with +/-1 count of noise for 5 s\n");
  run(5000);
  check(events(take()).empty(), "no events while nobody touches");

  printf("--- firm touch on pad 5 (delta %d, threshold %d)\n", 3 * T, T);
  mpr.electrode[ele(5)] -= 3 * T;
  uint32_t t0 = sim_millis; run(200); out = take();
  check(events(out) == std::vector<std::string>{"T,5"}, "exactly one T,5");
  run(3000);
  check(events(take()).empty(), "no repeats while the pad stays held");
  mpr.electrode[ele(5)] += 3 * T; run(200);
  check(events(take()) == std::vector<std::string>{"R,5"}, "exactly one R,5 on release");
  (void)t0;

  printf("--- detection latency\n");
  mpr.electrode[ele(1)] -= 3 * T;
  uint32_t start = sim_millis, at = 0;
  for (int i = 0; i < 300 && !at; i++) { loop(); sim_step(1); if (Serial.out.find("T,1") != std::string::npos) at = sim_millis; }
  printf("     touch reported after %u ms\n", (unsigned)(at - start));
  check(at && at - start <= 80, "a firm touch is reported within 80 ms");
  mpr.electrode[ele(1)] += 3 * T; run(300); take();

  printf("--- glitches and weak signals\n");
  mpr.electrode[ele(3)] -= 3 * T; run(12); mpr.electrode[ele(3)] += 3 * T; run(300);
  check(events(take()).empty(), "a 12 ms spike is debounced away");
  mpr.electrode[ele(3)] -= (T - 3); run(1000);
  check(events(take()).empty(), "a delta below the threshold is not a touch");
  mpr.electrode[ele(3)] += (T - 3); run(500); take();

  printf("--- hysteresis\n");
  mpr.electrode[ele(7)] -= 3 * T; run(200); take();
  mpr.electrode[ele(7)] += 3 * T - (R + 2);          // finger lightens: delta now just above release
  run(1000);
  check(events(take()).empty(), "stays touched while delta is above the release threshold");
  mpr.electrode[ele(7)] += (R + 2); run(200);
  check(events(take()) == std::vector<std::string>{"R,7"}, "releases once delta falls below it");

  printf("--- two pads at once, and all nine in turn\n");
  mpr.electrode[ele(2)] -= 3 * T; mpr.electrode[ele(8)] -= 3 * T; run(200);
  out = take();
  check(count(out, "T,2") == 1 && count(out, "T,8") == 1, "two simultaneous touches are both reported");
  mpr.electrode[ele(2)] += 3 * T; mpr.electrode[ele(8)] += 3 * T; run(200); take();
  bool all = true;
  for (int pad = 1; pad <= 9; pad++) {
    mpr.electrode[ele(pad)] -= 3 * T; run(150);
    mpr.electrode[ele(pad)] += 3 * T; run(150);
    std::vector<std::string> want = {std::string("T,") + char('0' + pad), std::string("R,") + char('0' + pad)};
    if (events(take()) != want) all = false;
  }
  check(all, "each pad 1..9 reports its own number");

  printf("--- slow drift: every pad sinks by 2x the touch threshold over 2 minutes\n");
  for (int step = 0; step < 2 * T; step++) { for (int e = 0; e < 9; e++) mpr.electrode[e] -= 1; run(120000 / (2 * T)); }
  check(events(take()).empty(), "drift is followed by the baseline, no false touch");
  mpr.electrode[ele(4)] -= 3 * T; run(200);
  check(events(take()) == std::vector<std::string>{"T,4"}, "touch still works after the drift");
  mpr.electrode[ele(4)] += 3 * T; run(200); take();

  printf("--- RAW mode\n");
  Serial.in = "raw\n"; run(1000); out = take();
  int lines = count(out, "\nV,") + (out.rfind("V,", 0) == 0 ? 1 : 0);
  check(out.find("# RAW on") != std::string::npos && lines >= 18 && lines <= 21, "RAW streams about 20 lines a second");
  size_t v = out.find("\nV,") + 1;
  std::string first = out.substr(v, out.find('\n', v) - v);
  check(count(first, ",") == 18, "each RAW line carries 9 raw values and 9 deltas");
  mpr.electrode[ele(6)] -= 3 * T; run(300); out = take();
  check(count(out, "T,6") == 1, "T/R events still arrive in RAW mode");
  v = out.rfind("\nV,") + 1;                       // last complete RAW line while pad 6 is held
  std::string last = out.substr(v, out.find('\n', v) - v);
  int field = 0, delta6 = -999;
  for (size_t p = 0; p < last.size(); p++)
    if (last[p] == ',' && ++field == 9 + 6) delta6 = atoi(last.c_str() + p + 1);
  printf("     %s\n", last.c_str());
  check(delta6 >= 3 * T - 2 && delta6 <= 3 * T + 2, "the delta column for pad 6 shows the size of the touch");
  mpr.electrode[ele(6)] += 3 * T; run(300); take();
  Serial.in = "RUN\r\n"; run(500); out = take();
  check(out.find("# RAW off") != std::string::npos && count(out, "V,") <= 1, "RUN stops the stream");
  run(500);
  check(count(take(), "V,") == 0, "no RAW lines afterwards");

  printf("--- CAL while a pad is held\n");
  mpr.electrode[ele(9)] -= 3 * T; run(200); take();
  Serial.in = "CAL\n"; run(100); out = take();
  check(count(out, "R,9") == 1 && out.find("# CAL OK") != std::string::npos, "CAL releases the held pad and recalibrates");
  run(2000);
  check(events(take()).empty(), "the held finger is now part of the baseline: no event");
  mpr.electrode[ele(9)] += 3 * T; run(2000);
  check(events(take()).empty(), "lifting that finger causes no event");
  mpr.electrode[ele(9)] -= 3 * T; run(200);
  check(events(take()) == std::vector<std::string>{"T,9"}, "the baseline re-learned itself: the next touch is detected");
  mpr.electrode[ele(9)] += 3 * T; run(200); take();

  printf("--- unknown command\n");
  Serial.in = "hello\n"; run(50);
  check(take().find("# unknown command: HELLO") != std::string::npos, "unknown commands get a comment line, not an event");

  printf("--- boot with a hand resting on pad 3\n");
  idle(); mpr.electrode[ele(3)] -= 3 * T; boot(); take();
  run(1000);
  mpr.electrode[ele(3)] += 3 * T; run(2000);
  check(events(take()).empty(), "no events from the hand that was there at boot");
  mpr.electrode[ele(3)] -= 3 * T; run(200);
  check(events(take()) == std::vector<std::string>{"T,3"}, "pad 3 works after the hand is lifted");
  mpr.electrode[ele(3)] += 3 * T; run(200); take();

  printf("--- sensor unplugged at boot, plugged in later\n");
  mpr.present = false; boot(); run(5000); out = take();
  check(count(out, "# ERR sensor not found") >= 2 && events(out).empty(), "keeps reporting the missing sensor");
  mpr.present = true; idle(); run(3000); out = take();
  check(out.find("# CAL OK") != std::string::npos, "recovers and calibrates when the sensor appears");
  mpr.electrode[ele(5)] -= 3 * T; run(200);
  check(events(take()) == std::vector<std::string>{"T,5"}, "and then detects touches");

  printf("\n%d of %d firmware checks passed\n", checks - failures, checks);
  return failures ? 1 : 0;
}
