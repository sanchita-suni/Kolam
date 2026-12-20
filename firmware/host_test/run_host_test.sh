#!/bin/sh
# Compiles the real sketch for the PC with a simulated MPR121 and runs the checks.
# Needs g++. On Windows the easy way is WSL, from this folder:
#     wsl sh run_host_test.sh
set -e
cd "$(dirname "$0")"
${CXX:-g++} -std=c++17 -O1 -Wall -Wextra -x c++ -DSENSOR=1 -I. -o host_test.out host_test.cpp
./host_test.out
