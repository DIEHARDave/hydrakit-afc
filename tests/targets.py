#!/usr/bin/env python3
"""usage: targets.py GCODE...   the heads' set temperatures after each line"""
import sys
import sim

def targets():
    names = ['extruder'] + ['heater_generic Nozzle_%d' % i for i in range(1, 7)]
    s = sim.query(*names)
    return [int(s[n]['target']) for n in names]

print('start', targets())
for g in sys.argv[1:]:
    print('%-28s %s %s' % (g, targets() if sim.gcode(g)[0] == 'ok' else 'ERROR', ''))
