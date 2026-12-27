#!/usr/bin/env python3
"""Cancels a print if there is one, then unloads and loads head 1. Stops if the
printer isn't idle: these commands are not for a running print."""
import sys
import sim

def state():
    return sim.query('print_stats')['print_stats']['state']

def step(g):
    res, out, t = sim.gcode(g)
    print('>>> %s (%.0f s) %s' % (g, t, res))
    for o in out:
        if ' /' not in o and (not g.endswith('STATUS') or 'head' in o or 'T1:' in o):
            print('    ' + o[:200])
    sys.stdout.flush()

if state() in ('printing', 'paused'):
    step('CANCEL_PRINT')
if state() in ('printing', 'paused'):
    sys.exit('still %s: stopped' % state())
print('state', state())
for g in ('AFC_HEAD_STATUS', 'T1', 'TOOL_UNLOAD LANE=T1', 'AFC_HEAD_STATUS',
          'TOOL_LOAD LANE=T1', 'AFC_HEAD_STATUS'):
    step(g)
