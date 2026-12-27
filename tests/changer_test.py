#!/usr/bin/env python3
"""Faults of Sovol's nozzle changer, on the emulator: its docks can be emptied
and filled. Head 1 is on the carriage at the start, T1 and T5 are loaded.
usage: changer_test.py idle|print|again|cancel FAULT...
       changer_test.py swapped
  missing   head 5 isn't in its dock
  grab      head 5 stays in its dock when it is picked up
  place     head 1 doesn't stay in its dock when it is put back
  dropped   head 3 is gone from its dock too
idle: T5, which has to fail; repair; T5 again, and T1 for the next one.
print: changer.gcode has to pause at T5; repair; RESUME; to the end.
again: the same, with a RESUME before the repair, which has to stay paused.
cancel: the same, but CANCEL_PRINT at the pause, and then T5.
swapped: no fault. T1 and T5 trade places in AFC's map, and a paused print has
to go on with the head it had."""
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
FAULTS = {'missing': (5, False, False), 'grab': (5, True, True),
          'place': (1, False, True), 'dropped': (3, False, False)}
failed = []

def dock(n, is_in):
    req = urllib.request.Request(CONTROL + '/peripherals', json.dumps(
        {'dock': n, 'in': is_in}).encode(), {'Content-Type': 'application/json'})
    urllib.request.urlopen(req).read()

class Fault:
    """A dock which is empty, or one that can't change while the fault lasts"""
    def __init__(self, name):
        self.dock, self.state, hold = FAULTS[name]
        self.on = hold
        if not hold:
            dock(self.dock, self.state)
        self.thread = threading.Thread(target=self.hold, daemon=True)
        self.thread.start()

    def hold(self):
        while self.on:
            world = json.load(urllib.request.urlopen(CONTROL + '/state'))
            pos = world['pos']
            # (a nozzle on the head isn't in its dock: only near the docks)
            if pos['y'] > 345 and world['docked'][self.dock - 1] != self.state:
                dock(self.dock, self.state)
            time.sleep(.1)

    def repair(self):
        self.on = False
        self.thread.join()
        dock(self.dock, True)
        time.sleep(3)

class Watch:
    def __init__(self):
        self.line = None
        self.time = time.time()
        self.console = []

    def look(self):
        s = sim.query('print_stats', 'pause_resume', 'AFC', 'AFC_lane T1',
                      'AFC_lane T5', 'toolhead', 'nozzle_changer', 'gcode_move',
                      'extruder', 'heater_generic Nozzle_1',
                      'heater_generic Nozzle_5')
        nc, afc = s['nozzle_changer'], s['AFC']
        line = ('%s paused %s | head %s %s %s docks %s | AFC %s %s error %s |'
                ' T1 %s T5 %s | T0 %d N1 %d N5 %d') % (
            s['print_stats']['state'], s['pause_resume']['is_paused'],
            nc['current_nozzle_id'], nc['lock_status'], nc['system_state'],
            ''.join(str(nc['nozzle_%d_state' % n]) for n in range(1, 7)),
            afc['current_load'], afc['current_state'], afc['error_state'],
            s['AFC_lane T1']['status'], s['AFC_lane T5']['status'],
            s['extruder']['target'], s['heater_generic Nozzle_1']['target'],
            s['heater_generic Nozzle_5']['target'])
        if line != self.line:
            self.line = line
            print(time.strftime('%T'), line, [round(p, 2) for p in
                  s['gcode_move']['position'][:3]], flush=True)
        for m in sim.get('/server/gcode_store?count=30')['gcode_store']:
            if m['time'] > self.time:
                self.time = m['time']
                if not TEMPS.search(m['message']):
                    self.console.append(m['message'])
                    print('    ', m['message'][:170].replace('\n', ' '), flush=True)
        return s

    def until(self, test, limit):
        end = time.time() + limit
        while time.time() < end:
            s = self.look()
            if test(s):
                return s
            time.sleep(.5)
        sys.exit('TIMEOUT')

    def run(self, line, limit=900):
        print('>>>', line, flush=True)
        done = []
        threading.Thread(target=lambda: done.append(sim.gcode(line)[0]),
                         daemon=True).start()
        self.until(lambda s: done, limit)
        print('<<<', done, flush=True)
        time.sleep(4)
        return self.look()

    def reason(self):
        return any(m.startswith('!!') and ('not picked up' in m
                                           or "Sovol's head change" in m)
                   for m in self.console)

def own_map():
    # (another test may have left T5 on lane T1)
    for lane in ('T1', 'T5'):
        sim.gcode('SET_MAP LANE=%s MAP=%s' % (lane, lane))

def check(what, ok):
    print('PASS' if ok else 'FAIL', what, flush=True)
    if not ok:
        failed.append(what)

def quiet(s):
    return (s['AFC']['current_state'] in ('Idle', 'Error')
            and (s['pause_resume']['is_paused'] or not s['AFC']['position_saved'])
            and not any('ing' in s['AFC_lane ' + n]['status'] for n in ('T1', 'T5')))

def on_head(s, n):
    return (s['nozzle_changer']['current_nozzle_id'] == n
            and s['toolhead']['extruder'] == 'flexible_extruder'
            and s['AFC']['current_load'] == 'T%d' % n)

def idle(w, name):
    s = w.run('T1')
    check(name + ': T1 at the start', on_head(s, 1))
    fault = Fault(name)
    s = w.run('T5')
    check(name + ': T5 is not taken for loaded', s['AFC']['current_load'] != 'T5')
    check(name + ': the reason is shown', w.reason())
    check(name + ': nothing left under way', quiet(s))
    fault.repair()
    s = w.run('T5')
    check(name + ': T5 after the repair', on_head(s, 5) and quiet(s))

def in_print(w, name, mode):
    s = w.run('T1')
    check(name + ': T1 at the start', on_head(s, 1))
    fault = Fault(name) if FAULTS[name][2] else None
    sim.gcode('SDCARD_PRINT_FILE FILENAME=changer.gcode')
    w.until(lambda s: s['print_stats']['state'] == 'printing', 60)
    if fault is None:
        w.until(lambda s: any('first head done' in m for m in w.console), 900)
        fault = Fault(name)
    w.until(lambda s: s['print_stats']['state'] != 'printing', 1500)
    time.sleep(5)
    s = w.look()
    check(name + ': paused', s['print_stats']['state'] == 'paused')
    check(name + ': the reason is shown',
          w.reason() and bool(s['AFC']['error_state']))
    check(name + ': no load was started',
          not any('Starting Load' in m for m in w.console))
    check(name + ': nothing left under way', quiet(s))
    if mode == 'again':
        s = w.run('RESUME')
        check(name + ': RESUME without the repair stays paused',
              s['print_stats']['state'] == 'paused' and s['AFC']['error_state']
              and s['pause_resume']['is_paused'] and quiet(s))
    fault.repair()
    if mode == 'cancel':
        s = w.run('CANCEL_PRINT')
        check(name + ': canceled', s['print_stats']['state'] == 'cancelled'
              and quiet(s))
        s = w.run('T5')
        check(name + ': T5 after the cancel', on_head(s, 5) and quiet(s))
        return
    s = w.run('RESUME')
    check(name + ': resumed with T5', on_head(s, 5) and not s['AFC']['error_state'])
    s = w.until(lambda s: s['print_stats']['state'] != 'printing', 900)
    check(name + ': print complete', s['print_stats']['state'] == 'complete')

def swapped(w):
    w.run('T1')
    try:
        sim.gcode('SET_MAP LANE=T5 MAP=T1')
        sim.gcode('SET_MAP LANE=T1 MAP=T5')
        sim.gcode('SDCARD_PRINT_FILE FILENAME=changer.gcode')
        w.until(lambda s: any('second head' in m for m in w.console), 900)
        s = w.look()
        check('swapped: T5 prints with head 1', on_head(s, 1))
        s = w.run('PAUSE')
        check('swapped: paused', s['print_stats']['state'] == 'paused')
        s = w.run('RESUME')
        check('swapped: resumed with head 1', on_head(s, 1))
        s = w.until(lambda s: s['print_stats']['state'] != 'printing', 900)
        check('swapped: print complete', s['print_stats']['state'] == 'complete')
    finally:
        sim.gcode('SET_MAP LANE=T1 MAP=T1')
        sim.gcode('SET_MAP LANE=T5 MAP=T5')

if __name__ == '__main__':
    if sim.query('print_stats')['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    own_map()
    if sys.argv[1] == 'swapped':
        swapped(Watch())
    for fault_name in sys.argv[2:]:
        print('=====', sys.argv[1], fault_name, flush=True)
        if sys.argv[1] == 'idle':
            idle(Watch(), fault_name)
        else:
            in_print(Watch(), fault_name, sys.argv[1])
    print('FAILED: %s' % failed if failed else 'ALL PASSED')
    sys.exit(bool(failed))
