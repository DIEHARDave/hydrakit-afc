#!/usr/bin/env python3
"""Pulls head 1's filament out at the feeder while head 1 prints. Sovol's
feeder has to pause the print, once, and AFC has to see the empty lane.
usage: runout_test.py [LANE], with "Infinite Spool" set to LANE: no change"""
import json
import os
import sys
import time
import urllib.request
import sim

CONTROL = os.environ.get('CONTROL', 'http://127.0.0.1:17284')

def filament(is_in):
    req = urllib.request.Request(CONTROL + '/peripherals', json.dumps(
        {'lane': 1, 'in': is_in}).encode(), {'Content-Type': 'application/json'})
    return urllib.request.urlopen(req).read()[:200]

def look():
    s = sim.query('print_stats', 'nozzle_changer', 'AFC', 'pause_resume')
    print('%s head %s AFC %s error %s paused %s' % (
        s['print_stats']['state'], s['nozzle_changer']['current_nozzle_id'],
        s['AFC']['current_load'], s['AFC']['error_state'],
        s['pause_resume']['is_paused']), flush=True)
    return s

def until(test, limit):
    end = time.time() + limit
    while time.time() < end:
        s = sim.query('print_stats', 'nozzle_changer', 'gcode_move')
        if test(s):
            return True
        time.sleep(.5)
    print('TIMEOUT', flush=True)
    return False

def main():
    if sim.query('print_stats')['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    print(sim.gcode('SET_MAP LANE=T1 MAP=T5')[0])
    lane = sys.argv[1] if len(sys.argv) > 1 else 'NONE'
    print(sim.gcode('SET_RUNOUT LANE=T1 RUNOUT=' + lane)[0])
    sim.gcode('SDCARD_PRINT_FILE FILENAME=remap_pause.gcode')
    if not until(lambda s: s['nozzle_changer']['current_nozzle_id'] == 1
                 and 159 <= s['gcode_move']['position'][0] <= 191
                 and s['gcode_move']['position'][2] < 1.5, 500):
        look()
        sys.exit('head 1 never printed: no result')
    look()
    print('pulled', filament(False))
    until(lambda s: s['print_stats']['state'] == 'paused', 120)
    time.sleep(10)
    look()
    print('\n'.join(m['message'][:170] for m in sim.get('/server/gcode_store?count=25')['gcode_store']))
    print('\n'.join(sim.gcode('AFC_HEAD_STATUS')[1])[:400])

if __name__ == '__main__':
    main()
