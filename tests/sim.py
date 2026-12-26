#!/usr/bin/env python3
"""Talks to an emulated M1D's klippy through Moonraker.
usage: sim.py wait | q OBJECT... | g GCODE... (each with its console output)"""
import json, os, sys, time, urllib.parse, urllib.request
URL = os.environ.get('MOONRAKER', 'http://127.0.0.1:17225')

def get(path, timeout=600):
    try:
        with urllib.request.urlopen(URL + path, timeout=timeout) as r:
            return json.load(r)['result']
    except urllib.error.HTTPError as e:
        return {'error': json.load(e)['error']['message']}

def query(*objects):
    return get('/printer/objects/query?' + '&'.join(
        urllib.parse.quote(o) for o in objects))['status']

def gcode(script):
    since = time.time()
    seen = len(get('/server/gcode_store?count=1000')['gcode_store'])
    last = get('/server/gcode_store?count=1')['gcode_store']
    last = last[0]['time'] if last else since
    t = time.time()
    res = get('/printer/gcode/script?script=' + urllib.parse.quote(script))
    out = [m['message'] for m in get('/server/gcode_store?count=300')['gcode_store']
           if m['time'] > last and m['type'] != 'command']
    return res, out, time.time() - t

def wait(limit=90):
    end = time.time() + limit
    while time.time() < end:
        try:
            info = get('/printer/info', 5)
            if info.get('state') in ('ready', 'error', 'shutdown'):
                return info['state'], info['state_message']
        except Exception:
            pass
        time.sleep(1)
    return 'timeout', ''

if __name__ == '__main__':
    what, args = sys.argv[1], sys.argv[2:]
    if what == 'wait':
        print(*wait())
    elif what == 'q':
        print(json.dumps(query(*args), indent=1))
    else:
        for a in args:
            res, out, t = gcode(a)
            print('>>> %s  (%.1f s) %s' % (a, t, res if res != 'ok' else 'ok'))
            for line in out:
                print('   ', line.replace('\n', '\n    '))
