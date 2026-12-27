#!/usr/bin/env python3
"""usage: heads_test.py HEAD...   Changes to each head, which AFC loads, and
checks the printer itself (which nozzle hangs on the carriage, what is in its
tube), AFC and Moonraker's data; then prints with all of them."""
import json
import os
import sys
import time
import urllib.request
import sim

CONTROL = os.environ.get('CONTROL', 'http://127.0.0.1:17284')
failed = []

def world():
    return json.load(urllib.request.urlopen(CONTROL + '/state'))

def check(what, ok, detail=''):
    print('  %s %s %s' % ('PASS' if ok else 'FAIL', what, detail), flush=True)
    if not ok:
        failed.append(what)

def targets():
    names = ['extruder'] + ['heater_generic Nozzle_%d' % i for i in range(1, 7)]
    s = sim.query(*names)
    return [int(s[n]['target']) for n in names]

def head(n):
    res, out, t = sim.gcode('T%d' % n)
    print('T%d %.0f s %s' % (n, t, res), flush=True)
    w = world()
    check('T%d: nozzle on the carriage, locked' % n, w['locked'] and w['head'] == n,
          'head %s docked %s' % (w['head'], w['docked']))
    check('T%d: filament at the head' % n, w['lanes'][n - 1] > 900, '%.0f mm' % w['lanes'][n - 1])
    s = sim.query('AFC', 'toolchanger', 'AFC_extruder T%d' % n)
    check('T%d: AFC and Sovol agree' % n, s['AFC']['current_load'] == 'T%d' % n
          and s['toolchanger']['tool_number'] == n and not s['AFC']['error_state'],
          'AFC %s toolchanger %s' % (s['AFC']['current_load'], s['toolchanger']['tool_number']))
    if failed:
        print('\n'.join(out[-15:]))
    sim.gcode('M104 T%d S%d' % (n, 100 + n))
    want = [0] * 7
    want[n] = 100 + n
    check('T%d: its own heater' % n, targets() == want, str(targets()))
    sim.gcode('M104 T%d S0' % n)

def gcode(heads):
    g = ['; M1D_AFC test: heads %s' % heads] + ['M104 S200 T%d' % n for n in heads] + ['G28']
    g += ['M109 S200 T%d' % n for n in heads] + ['M83']
    z = .3
    for layer in range(2):
        for i, n in enumerate(heads if layer == 0 else heads[::-1]):
            x = 60 + i * 45
            g += ['G91', 'G1 Z2 F1800', 'M400', 'G90', 'T%d' % n, 'G1 X%d Y100 F9000' % x, 'G1 Z%.2f F1200' % z]
            g += ['G1 X%d Y%d E1.5 F3000' % p for p in ((x + 30, 100), (x + 30, 130), (x, 130), (x, 100))]
        z += .2
    return '\n'.join(g + ['M400', 'END_PRINT']) + '\n'

def upload(name, text):
    b = 'm1dafc'
    body = ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\n\r\n%s\r\n--%s--\r\n'
            % (b, name, text, b)).encode()
    urllib.request.urlopen(urllib.request.Request(
        sim.URL + '/server/files/upload', body,
        {'Content-Type': 'multipart/form-data; boundary=' + b})).read()

def do_print(heads):
    upload('heads.gcode', gcode(heads))
    sim.gcode('SDCARD_PRINT_FILE FILENAME=heads.gcode')
    seen, end, state = [], time.time() + 900, ''
    while time.time() < end:
        s = sim.query('print_stats', 'nozzle_changer', 'AFC')
        state = s['print_stats']['state']
        n = s['nozzle_changer']['current_nozzle_id']
        if state != 'printing':
            break
        if s['AFC']['current_load'] == 'T%d' % n and seen[-1:] != [n]:
            seen.append(n)
        time.sleep(.2)
    check('print', state == 'complete', '%s, heads in order %s' % (state, seen))
    print('  ' + str(sim.query('print_stats')['print_stats']['filament_used']) + ' mm used of '
          + str(1.5 * 4 * 2 * len(heads)))
    print('\n'.join(sim.gcode('AFC_HEAD_STATUS')[1]))

if __name__ == '__main__':
    if sim.query('print_stats')['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    heads = [int(a) for a in sys.argv[1:]]
    for n in heads:
        head(n)
    if not failed:
        do_print(heads)
    print('FAILED: %s' % failed if failed else 'ALL PASS')
