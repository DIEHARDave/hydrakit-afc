#!/usr/bin/env python3
"""usage: lanetag_test.py [--print A B]   lanetag-klipper next to M1D_AFC: tags
go to AFC's lanes, AFC keeps the spool, and Spoolman's active spool follows the
head. Needs the emulated card reader and a scratch Spoolman with spools 1-7.
--print: also prints with heads A and B, which have to be loaded."""
import json
import os
import sys
import time
import urllib.request
import sim
from heads_test import check, failed, upload, gcode

READER = os.environ.get('READER', 'http://127.0.0.1:17285')
CONTROL = os.environ.get('CONTROL', 'http://127.0.0.1:17284')
SPOOLMAN = os.environ.get('SPOOLMAN', 'http://127.0.0.1:17912')

def post(url, data):
    return urllib.request.urlopen(urllib.request.Request(
        url, json.dumps(data).encode(), {'Content-Type': 'application/json'})).read()

def console(n=25):
    return [m['message'] for m in sim.get('/server/gcode_store?count=%d' % n)['gcode_store']]

def lane(n):
    return sim.query('AFC_lane T%d' % n)['AFC_lane T%d' % n]

def lane_data(n):
    return sim.get('/server/database/item?namespace=lane_data&key=T%d' % n).get('value') or {}

def active():
    return sim.get('/server/spoolman/spool_id').get('spool_id')

def used(n):
    return json.load(urllib.request.urlopen(SPOOLMAN + '/api/v1/spool/%d' % n))['used_length']

def until(test, limit=40):
    end = time.time() + limit
    while time.time() < end:
        v = test()
        if v:
            return v
        time.sleep(.5)
    return False

def scan(tag):
    post(READER + '/reader', {'tag': None})
    time.sleep(3)
    post(READER + '/reader', {'tag': tag})

def assign(spool, n):
    scan({'text': 'SPOOL:%d' % spool})
    until(lambda: 'waiting' not in '\n'.join(sim.gcode('NFC_ASSIGN LANE=T%d' % n)[1]), 20)
    time.sleep(3)

def main():
    # LaneTag must talk to this printer's Moonraker, not to one on 7125
    url = sim.query('configfile')['configfile']['settings']['lanetag_klipper'].get('moonraker_url', '')
    if url.rstrip('/') != sim.URL.rstrip('/').replace('localhost', '127.0.0.1'):
        sys.exit('lanetag_klipper has moonraker_url %r, this test uses %s' % (url, sim.URL))
    post(READER + '/reader', {'reader': 'bridge', 'tag': None})
    time.sleep(2)
    sim.gcode('NFC_FIND_READER FORGET=1')       # (it may remember another one)
    if not until(lambda: '// NFC reader: searching' not in '\n'.join(sim.gcode('NFC_STATUS')[1]), 45):
        sys.exit('no reader: ' + '\n'.join(sim.gcode('NFC_STATUS')[1][:3]))
    out = '\n'.join(sim.gcode('NFC_STATUS')[1])
    print(out[:150])
    check('LaneTag sees AFC\'s seven lanes', 'AFC lanes: T0, T1, T2, T3, T4, T5, T6' in out)
    if failed:
        print(out)
    for n in range(7):
        scan({'text': 'SPOOL:%d' % (n + 1)})
        until(lambda: any('%d' % (n + 1) in m and 'pool' in m for m in console(6)), 15)
        time.sleep(2)
        res, out, t = sim.gcode('NFC_ASSIGN LANE=T%d' % n)
        ok = until(lambda: lane(n).get('spool_id') == n + 1, 30)
        until(lambda: lane_data(n).get('spool_id') == n + 1, 10)
        d = lane_data(n)
        check('spool %d to lane T%d' % (n + 1, n), ok and d.get('spool_id') == n + 1 and d.get('material'),
              'lane_data %s %s %s' % (d.get('spool_id'), d.get('material'), d.get('color')))
        if not ok:
            print(out, console(12))
    # a spool that moves to another lane leaves the old one
    assign(2, 0)
    check('spool 2 moved from T1 to T0', until(lambda: lane(0).get('spool_id') == 2 and not lane(1).get('spool_id'), 20)
          and until(lambda: not lane_data(1).get('spool_id'), 10), '%s %s' % (lane(0).get('spool_id'), lane(1).get('spool_id')))
    assign(1, 0)
    assign(2, 1)
    check('and back', until(lambda: [lane(n).get('spool_id') for n in range(7)] == list(range(1, 8)), 20),
          str([lane(n).get('spool_id') for n in range(7)]))
    # the filament goes in after the scan: no question which head
    post(CONTROL + '/peripherals', {'lane': 3, 'in': False})
    check('pulled out: lane T3 forgets its spool', until(lambda: not lane(3).get('spool_id'), 20), str(lane(3).get('spool_id')))
    scan({'uid': '04A1B2C3D4E5F6', 'openspool': {'type': 'PLA', 'color_hex': '#123456', 'brand': 'Generic', 'min_temp': '200', 'max_temp': '220'}})
    time.sleep(8)
    post(CONTROL + '/peripherals', {'lane': 3, 'in': True})
    ok = until(lambda: '123456' in str(lane(3).get('color', '')), 40)
    check('OpenSpool tag to the lane its filament was put in (T3)', ok, str({k: lane(3).get(k) for k in ('spool_id', 'material', 'color')}))
    if not ok:
        print('\n'.join(console(20)))
    check('active spool is the head on the carriage\'s', until(lambda: active() == sim_head() + 1, 15), '%s, head T%s' % (active(), sim_head()))

def sim_head():
    return int((sim.query('AFC')['AFC']['current_load'] or 'T-1')[1:])

def do_print(heads):
    before = {n: used(n + 1) for n in range(7)}
    # as after half an hour unused: Sovol's macro purges each head once (30 mm)
    sim.gcode("SAVE_VARIABLE VARIABLE=nozzle_cleanup_status VALUE='{}'")
    upload('heads.gcode', gcode(heads))
    sim.gcode('SDCARD_PRINT_FILE FILENAME=heads.gcode')
    seen, end, state = {}, time.time() + 800, ''
    while time.time() < end:
        s = sim.query('print_stats', 'AFC', 'nozzle_changer')
        state = s['print_stats']['state']
        if state != 'printing':
            break
        if s['AFC']['current_load']:
            seen.setdefault(s['AFC']['current_load'], set()).add(active())
        time.sleep(.5)
    check('print', state == 'complete', '%s, active spools seen per head %s' % (state, seen))
    time.sleep(12)
    total = sim.query('print_stats')['print_stats']['filament_used']
    diff = {('T%d' % n): round(used(n + 1) - before[n], 1) for n in range(7) if used(n + 1) != before[n]}
    check('usage on the right spools', set(diff) == {'T%d' % h for h in heads}
          and abs(sum(diff.values()) - total) < 1 and all(abs(v - 42) < 1.5 for v in diff.values()),
          'mm %s, 42 each wanted (12 printed, 30 purged); Klipper counted %.1f' % (diff, total))

if __name__ == '__main__':
    if sim.query('print_stats')['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    if sys.argv[1:2] == ['--print']:
        do_print([int(a) for a in sys.argv[2:]])
    else:
        main()
    print('FAILED: %s' % failed if failed else 'ALL PASS')
