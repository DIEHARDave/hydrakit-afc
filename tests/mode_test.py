#!/usr/bin/env python3
"""Copy and mirror mode on the emulator: T0 prints and the changeable head does
the same beside it. T1 and T5 have to be loaded.
usage: mode_test.py copy|mirror|single pause|cancel|runout [HEAD]
  pause    PAUSE between the two parts of the print, RESUME, to the end
  cancel   CANCEL_PRINT there
  runout   the second head's filament ends there; RESUME, which has to stay
           paused; it is loaded again, RESUME
single: the second head prints alone, for what is the same in a usual print.
HEAD 5: the file's T1 is mapped to head 5, else it is head 1.
In both parts the second carriage has to be where the mode puts it, and both
extruders have to feed the same: from the emulator's motors, not Klipper."""
import json
import os
import sys
import time
import urllib.request
import sim
from changer_test import CONTROL, Watch, check, failed, own_map, quiet

def path(since=None):
    url = CONTROL + '/path' + ('' if since is None else '?since=%d' % since)
    return json.load(urllib.request.urlopen(url))

def filament(lane, is_in):
    req = urllib.request.Request(CONTROL + '/peripherals', json.dumps(
        {'lane': lane, 'in': is_in}).encode(), {'Content-Type': 'application/json'})
    urllib.request.urlopen(req).read()

def seen(w, text, limit=900):
    def test(s):
        if s['print_stats']['state'] not in ('printing', 'paused'):
            sys.exit('the print ended before "%s"' % text)
        return any(text in m for m in w.console)
    w.until(test, limit)

def carriages():
    s = sim.query('dual_carriage', 'toolchanger', 'bed_mesh',
                  'extruder', 'flexible_extruder')
    print('     carriages', s['dual_carriage'], 'tool',
          s['toolchanger'].get('tool_number'), 'queue',
          s['flexible_extruder'].get('motion_queue'), flush=True)
    return s['dual_carriage']

def part(w, mode, name):
    seen(w, 'part %s begin' % name)
    check('%s: %s mode is on' % (name, mode), carriages()['carriage_1']
          == ('PRIMARY' if mode == 'single' else mode.upper()))
    since, samples = path()['n'], []
    while not any('part %s end' % name in m for m in w.console):
        new = path(since)
        since, samples = new['n'], samples + new['path']
        w.look()
        time.sleep(.2)
    samples += path(since)['path']
    if mode == 'single':
        fed = samples[-1][7] - samples[0][7]
        span = max(p[2] for p in samples) - min(p[2] for p in samples)
        print('     X %.1f mm wide, fed %.3f mm' % (span, fed), flush=True)
        check(name + ': it moves and feeds', span > 25 and fed > 2)
        return
    want = (lambda x: x + 180.) if mode == 'copy' else (lambda x: 360. - x)
    off = max(abs(p[2] - want(p[1])) for p in samples)
    span = max(p[1] for p in samples) - min(p[1] for p in samples)
    fed = [samples[-1][n] - samples[0][n] for n in (6, 7)]
    print('     %d samples: X %.1f mm wide, second carriage off by %.3f mm,'
          ' fed %.3f and %.3f mm' % (len(samples), span, off, fed[0], fed[1]),
          flush=True)
    check(name + ': the second carriage follows', span > 25 and off < .3)
    check(name + ': both extruders feed', fed[0] > 2 and abs(fed[0] - fed[1]) < .1)

def main(mode, action, head):
    w = Watch()
    if sim.query('print_stats')['print_stats']['state'] in ('printing', 'paused'):
        sys.exit('a print is running: stopped')
    own_map()
    if head != 1:
        sim.gcode('SET_MAP LANE=T1 MAP=T%d' % head)
        sim.gcode('SET_MAP LANE=T%d MAP=T1' % head)
    try:
        run(w, mode, action, head)
    finally:
        if head != 1:
            sim.gcode('SET_MAP LANE=T1 MAP=T1')
            sim.gcode('SET_MAP LANE=T%d MAP=T%d' % (head, head))

def run(w, mode, action, head):
    sim.gcode('SDCARD_PRINT_FILE FILENAME=%s.gcode' % mode)
    w.until(lambda s: s['print_stats']['state'] == 'printing', 60)
    part(w, mode, 'a')
    s = w.look()
    check('head %d is the second one' % head,
          s['nozzle_changer']['current_nozzle_id'] == head)
    check('no error', not s['AFC']['error_state'] and quiet(s))
    print('\n'.join('     ' + m for m in sim.gcode('AFC_HEAD_STATUS')[1])
          if action != 'runout' else '', flush=True)
    if action == 'runout':
        filament(head, False)
        s = w.until(lambda s: s['print_stats']['state'] != 'printing', 120)
        time.sleep(5)
    else:
        s = w.run('PAUSE')
    check('paused', s['print_stats']['state'] == 'paused' and quiet(s))
    carriages()
    if action == 'cancel':
        s = w.run('CANCEL_PRINT')
        check('canceled', s['print_stats']['state'] == 'cancelled' and quiet(s))
    else:
        if action == 'runout':
            # (Sovol pulls the rest back first)
            w.until(lambda s: any('Unload End' in m for m in w.console), 400)
            time.sleep(5)
            filament(head, True)
            time.sleep(6)
            s = w.run('RESUME')
            check('RESUME with the head empty stays paused',
                  s['print_stats']['state'] == 'paused' and quiet(s)
                  and any('T%d is empty' % head in m for m in w.console))
            s = w.run('CHANGE_TOOL LANE=T%d' % head)
            check('loaded again', s['AFC_lane T%d' % head]['status'] == 'Tooled'
                  and s['print_stats']['state'] == 'paused')
            check('the head stays up', s['gcode_move']['position'][2] > 5)
        before = len(w.console)
        s = w.run('RESUME')
        check('resumed', any('Print resumed' in m for m in w.console[before:])
              and not s['AFC']['error_state'])
        move = sim.query('gcode_move')['gcode_move']
        check('resumed at Z 0.3 and in M83',
              abs(move['gcode_position'][2] - .3) < .01
              and not move['absolute_extrude'])
        part(w, mode, 'b')
        s = w.until(lambda s: s['print_stats']['state'] != 'printing', 300)
        check('print complete', s['print_stats']['state'] == 'complete')
    check('back to one carriage',
          carriages()['carriage_1'] not in ('COPY', 'MIRROR'))
    s = w.run('T1' if head != 1 else 'T5')
    check('a head change afterwards',
          (s['AFC']['current_load'] in ('T1', 'T5')
           and s['toolhead']['extruder'] == 'flexible_extruder' and quiet(s)))

if __name__ == '__main__':
    print('=====', *sys.argv[1:], flush=True)
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    print('FAILED: %s' % failed if failed else 'ALL PASSED')
    sys.exit(bool(failed))
