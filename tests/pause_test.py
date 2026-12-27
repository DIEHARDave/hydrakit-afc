#!/usr/bin/env python3
"""The remap_pause.gcode print with a PAUSE while head 1 prints T5, and a
RESUME. Prints where the head was and is, and the heads' temperatures."""
import time
import sim

def look(label):
    s = sim.query('print_stats', 'toolhead', 'gcode_move', 'nozzle_changer', 'AFC',
                  'extruder', 'heater_generic Nozzle_1', 'heater_generic Nozzle_5', 'pause_resume')
    print('%-10s %s head %s %s lane %s pos %s targets T0 %d N1 %d N5 %d paused %s error %s' % (
        label, s['print_stats']['state'], s['nozzle_changer']['current_nozzle_id'],
        s['toolhead']['extruder'], s['AFC']['current_load'],
        [round(p, 2) for p in s['gcode_move']['position'][:3]], s['extruder']['target'],
        s['heater_generic Nozzle_1']['target'], s['heater_generic Nozzle_5']['target'],
        s['pause_resume']['is_paused'], s['AFC']['error_state']), flush=True)
    return s

def until(test, limit=100):
    end = time.time() + limit
    while time.time() < end:
        s = sim.query('print_stats', 'toolhead', 'nozzle_changer', 'AFC', 'gcode_move')
        if test(s):
            return s
        time.sleep(.3)
    print('TIMEOUT', flush=True)

if sim.query('print_stats')['print_stats']['state'] != 'printing':
    print(sim.gcode('SET_MAP LANE=T1 MAP=T5')[:2])
    sim.gcode('SDCARD_PRINT_FILE FILENAME=remap_pause.gcode')
until(lambda s: s['nozzle_changer']['current_nozzle_id'] == 1 and not s['AFC']['next_lane']
      and s['toolhead']['extruder'] == 'flexible_extruder' and s['gcode_move']['position'][2] < 1.5, 400)
look('printing')
res, out, t = sim.gcode('PAUSE')
print(sim.gcode('GET_POSITION')[1][-1:])
look('paused')
print(res, [o for o in out if 'rror' in o or 'PAUSE' in o], '%.0f s' % t)
res, out, t = sim.gcode('RESUME')
for i in range(4):
    look('resumed')
    time.sleep(.2)
look('resumed')
print(res, out[-8:], '%.0f s' % t, flush=True)
until(lambda s: s['print_stats']['state'] != 'printing', 400)
look('end')
print('\n'.join(o for o in sim.get('/server/gcode_store?count=40') and
      [m['message'][:160] for m in sim.get('/server/gcode_store?count=40')['gcode_store']]))
