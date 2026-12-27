#!/usr/bin/env python3
"""Puts filament into head 1's feeder again after an unload, then loads it."""
import json
import time
import urllib.request
import sim
import runout_test as r

r.filament(False)
time.sleep(5)
print('out:', [o for o in sim.gcode('AFC_HEAD_STATUS')[1][-1].split('\n') if 'T1' in o])
r.filament(True)
time.sleep(20)
res, out, t = sim.gcode('TOOL_LOAD LANE=T1')
print('load', res, '%.0f s' % t, *out, sep='\n    ')
print('in:', [o for o in sim.gcode('AFC_HEAD_STATUS')[1][-1].split('\n') if 'T1' in o])
