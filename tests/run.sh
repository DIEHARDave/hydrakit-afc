#!/bin/bash
# usage: run.sh LOG GCODE...   runs the lines one by one in the background
L=$1; shift
cd "$(dirname "$0")"
( for g in "$@"; do python3 sim.py g "$g"; done; echo ALLDONE ) > "$L" 2>&1 &
