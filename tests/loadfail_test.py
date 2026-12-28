#!/usr/bin/env python3
"""A load that fails during a print. Head 1 has to be empty at the start.
Sovol pauses at the empty head, and AFC must not load it by itself then.
usage: loadfail_test.py fail     print up to that pause
       loadfail_test.py pull     load it, and pull the filament out meanwhile
       loadfail_test.py empty    RESUME without a load: it has to stay paused
       loadfail_test.py resume   filament in again, load it, RESUME, to the end
Prints each change of state, and the console without temperatures."""
import json
import os
import re
import sys
import threading
import time
import urllib.request
import sim

CONTROL = os.environ.get('CONTROL', 'http://127.0.0.1:17284')
TEMPS = re.compile(r' /\d+\.\d T1:|^B:')

def filament(is_in):
    req = urllib.request.Request(CONTROL + '/peripherals', json.dumps(
        {'lane': 1, 'in': is_in}).encode(), {'Content-Type': 'application/json'})
    urllib.request.urlopen(req).read()

class Watch:
    def __init__(self):
        self.line = None
        self.time = time.time()
        self.console = []

    def look(self):
        s = sim.query('print_stats', 'pause_resume', 'AFC', 'AFC_lane T1', 'toolhead',
                      'nozzle_changer', 'gcode_move', 'virtual_sdcard', 'idle_timeout',
                      'extruder', 'heater_generic Nozzle_1')
        line = ('%s paused %s head %s %s | AFC %s %s error %s | T1 %s tooled %s feeder %s'
                ' | T0 %d N1 %d') % (
            s['print_stats']['state'], s['pause_resume']['is_paused'],
            s['nozzle_changer']['current_nozzle_id'], s['toolhead']['extruder'],
            s['AFC']['current_load'], s['AFC']['current_state'], s['AFC']['error_state'],
            s['AFC_lane T1']['status'], s['AFC_lane T1']['tool_loaded'],
            s['AFC_lane T1']['prep'], s['extruder']['target'],
            s['heater_generic Nozzle_1']['target'])
        if line != self.line:
            self.line = line
            print(time.strftime('%T'), line, [round(p, 2) for p in
                  s['gcode_move']['position'][:3]], flush=True)
        for m in sim.get('/server/gcode_store?count=30')['gcode_store']:
            if m['time'] > self.time:
                self.time = m['time']
                if not TEMPS.search(m['message']):
                    self.console.append(m['message'])
                    print('    ', m['message'][:200].replace('\n', ' '), flush=True)
        return s

    def until(self, test, limit):
        end = time.time() + limit
        while time.time() < end:
            s = self.look()
            if test(s):
                return s
            time.sleep(.5)
        sys.exit('TIMEOUT')

def fail(w):
    s = w.look()
    if s['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    if s['AFC_lane T1']['tool_loaded']:
        sys.exit('unload T1 first')
    sim.gcode('SET_MAP LANE=T1 MAP=T5')
    sim.gcode('SDCARD_PRINT_FILE FILENAME=remap_pause.gcode')
    s = w.until(lambda s: s['print_stats']['state'] != 'printing', 560)
    end(w, s)

def end(w, s):
    time.sleep(5)
    s = w.look()
    print(json.dumps(s['AFC']['message']))
    if s['print_stats']['state'] != 'paused':
        sys.exit('NOT PAUSED')
    if s['AFC_lane T1']['tool_loaded'] or 'ing' in s['AFC_lane T1']['status']:
        sys.exit('WRONG LANE STATE')

def pull(w):
    done = []
    threading.Thread(target=lambda: done.append(sim.gcode('CHANGE_TOOL LANE=T1')[0]),
                     daemon=True).start()
    w.until(lambda s: done or any('Starting Load' in m for m in w.console), 400)
    filament(False)
    print('pulled', flush=True)
    end(w, w.until(lambda s: done, 400))

def empty(w):
    done = []
    threading.Thread(target=lambda: done.append(sim.gcode('RESUME')[0]),
                     daemon=True).start()
    w.until(lambda s: done, 500)
    # Sovol's own RESUME refuses when the feeder is empty too
    if not any('T1 is empty' in m or 'RESUME REJECTED' in m for m in w.console):
        sys.exit('NO MESSAGE')
    end(w, w.look())
    print('PASS stays paused')

def resume(w, script):
    filament(True)
    time.sleep(6)
    for line in script or ['CHANGE_TOOL LANE=T1', 'RESUME']:
        print('>>>', line, flush=True)
        done = []
        threading.Thread(target=lambda: done.append(sim.gcode(line)[0]), daemon=True).start()
        w.until(lambda s: done, 500)
        print('<<<', done, flush=True)
    s = w.until(lambda s: s['print_stats']['state'] != 'printing', 900)
    sys.exit(0 if s['print_stats']['state'] == 'complete' else 'NOT COMPLETE')

if __name__ == '__main__':
    if sys.argv[1:2] == ['resume']:
        resume(Watch(), sys.argv[2:])
        sys.exit()
    {'pull': pull, 'empty': empty}.get(sys.argv[1], fail)(Watch())
