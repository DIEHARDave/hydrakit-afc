#!/usr/bin/env python3
"""T0's two filament switches: load and unload with filament at the head, at
the feeder, at both. Needs an emulator which models T0's head switch, set by
{"tip0": mm past it} at its /peripherals, and starts with filament only there."""
import json, os, time, urllib.request
import sim
bad=[]
def ctl(**m):
    urllib.request.urlopen(urllib.request.Request(os.environ['CONTROL']+'/peripherals', json.dumps(m).encode(), {'Content-Type':'application/json'})).read()
def look(label, load, tool):
    s=sim.query('AFC_lane T0','gcode_button nozzle_pla','filament_switch_sensor nozzle_filament_0','AFC'); l=s['AFC_lane T0']
    ok=(l['load'],l['tool_loaded'])==(load,tool); bad.extend([] if ok else [label])
    print('%s %-28s feeder %s head %s | lane load %s tool_loaded %s %s | current %s error %s'%('PASS' if ok else 'FAIL',label,s['filament_switch_sensor nozzle_filament_0']['filament_detected'],s['gcode_button nozzle_pla']['state'],l['load'],l['tool_loaded'],l['filament_status'],s['AFC']['current_load'],s['AFC']['error_state']),flush=True)
def g(c):
    r,o,t=sim.gcode(c); print('>>> %s (%.0f s) %s'%(c,t,r)); [print('    '+x[:220]) for x in o if ' /' not in x and 'rror' in x or 'M1D_AFC' in x]; time.sleep(3); return r
look('start: head only',False,True)
g('G28'); g('T0'); g('TOOL_UNLOAD LANE=T0'); look('unloaded, head only before',False,False)
g('TOOL_LOAD LANE=T0'); look('load without filament',False,False)
ctl(lane=0, **{'in':True}); time.sleep(3); look('filament at the feeder',True,False)
r=g('TOOL_LOAD LANE=T0'); look('load, not pushed to the head',True,False); print('  has to fail:', r)
ctl(tip0=0.5); time.sleep(3); g('TOOL_LOAD LANE=T0'); look('pushed in and loaded',True,True)
g('TOOL_UNLOAD LANE=T0'); look('unloaded, still in the tube',True,False)
print('FAILED %s'%bad if bad else 'ALL PASS')
