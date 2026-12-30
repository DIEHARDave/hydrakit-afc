# hydrakit-afc

**EXPERIMENTAL. Tested on an emulated M1D only, never on a real printer.**

[AFC-Klipper-Add-On](https://github.com/AFCProject/AFC-Klipper-Add-On) on the
Sovol M1D: its seven heads (T0 fixed, T1-T6 changeable) as seven AFC lanes,
each loaded by Sovol's own feeder. AFC and Sovol's files stay unmodified.

Made to be a plugin of HydraKit, a plugin system for the M1D that is not
released yet. It also installs on its own, as below.

| File | |
| --- | --- |
| `install.sh`, `uninstall.sh` | see below |
| `extras/m1d_afc.py` | Klipper module `[m1d_afc]`: stand-in extruders for T1-T6, head and filament states, load and unload |
| `config/AFC/` | AFC's config for the M1D |
| `AFC_COMMIT` | the AFC commit this was tested with |
| `tests/` | checks for the emulated printer; they move heads and heat, not for a real one |

## Install and uninstall

On the printer, as its normal user (`sovol`, not root):

```
git clone https://github.com/DIEHARDave/hydrakit-afc.git ~/hydrakit-afc
~/hydrakit-afc/install.sh
```

It stops with nothing changed if this isn't an M1D, another AFC setup is there,
Moonraker doesn't answer, or a print is running or paused. Then it

- clones AFC-Klipper-Add-On at the commit in `AFC_COMMIT` (no Moonraker update
  entry on purpose: a newer AFC is untested here),
- copies `config/AFC/` to the printer's config folder, unless it is there,
- links the modules into Klipper, adds one include line to `printer.cfg` and
  restarts Klipper.

Newer AFC versions than that one keep part of their code in a Python package,
`afc_lib`. `m1d_afc.py` makes it known to Klipper before it loads AFC, so nothing
has to be installed in Klipper's Python environment.

Run it again to update or repair: your config stays. `--reset-config` starts
with a fresh config; the old one is kept as `AFC.backup-<date>`, and the lanes
keep their spools. Run it again after a Sovol firmware update too, which may
remove the links or the include line.

```
~/hydrakit-afc/uninstall.sh
```

This puts Klipper and `printer.cfg` back and removes AFC's lanes from
Moonraker's `lane_data`. AFC's folder and your AFC config stay; `--purge` deletes
the folder and renames the config to `AFC.removed-<date>`.

## How it behaves

- `T0` to `T6`, and `M104`/`M109` with a `T`, mean the AFC lane mapped to that
  number. Inside Sovol's own macros they mean the physical head. Name macros of
  your own which need the physical head in `physical_macros`, or give the
  command `MAP=0`, as Sovol's firmware 1.8.6 does.
- Map heads in AFC only. Firmware 1.8.6 has a head mapping of its own on the
  touchscreen: if that turns a head into another one, AFC stops with a message
  instead of printing with the wrong head.
- `M104`/`M109` without a `T` stay T0's heater, as Sovol has it.
- After a change of head AFC restores Z but not X/Y: the two carriages don't
  reach the same X, and Sovol leaves the new head beside the bed.
- A lane forgets its spool when its filament is pulled out of the feeder, not
  when it is only unloaded from the head.
- Spoolman's active spool changes when the new head is picked up. Sovol's macro
  can purge 30 mm during the change, which the new spool then pays.
- On a runout Sovol's feeder pauses the print and pulls the rest back. AFC only
  shows the lane as empty.
- Load T1-T6 before a print which uses them. Sovol checks for filament when it
  picks a head up, and pauses the print if the nozzle is empty. Then load the
  head from AFC's panel or with `CHANGE_TOOL LANE=T1`, and resume: the print goes
  on with that head. If that load fails, put the filament right and load again.
- Load a head as often as needed while a print is paused: `RESUME` goes back to
  the place, height and extrusion mode the print had.
- `RESUME` stays paused while the head it goes on with is empty. Sovol's own
  check is content with filament at the feeder, and would print without any.
  `RESUME CLOG_OK=1` skips this, as it skips Sovol's checks.
- Copy and mirror mode are Sovol's `COPY_PRINT` and `MIRROR_PRINT`: AFC shows T0
  as the active lane. Moonraker counts filament for one spool only, so what the
  second head uses is not taken off its spool in Spoolman (from Moonraker's
  code, not tested).
- AFC loads and unloads only with the head set to 170 °C or more. Sovol's config
  has no such limit.
- When Sovol's feeder fails, AFC's panel shows its error. Outside a print the
  lane goes back to what the sensors say, so you can try again.
- When Sovol's nozzle changer fails, AFC's panel says which head was not picked
  up; Sovol's own message with the cause is in the console. In a print it is
  paused: put the heads right and resume, which picks the head up again. If that
  fails too, the print stays paused. Outside a print, change the head again.
- AFC adds "An unexpected error occurred ... report this issue to developers"
  to such an error. It is AFC's text for any error, so ignore it.
- T0 has a switch at the head and one where its filament comes in. A lane whose
  filament is only at the head can be unloaded. To load T0, push the filament in
  as far as the head first: no feeder does it.
- `AFC_HEAD_STATUS` prints what the module sees.

## Tested on the emulator

With Sovol's firmware 1.8.4. With 1.8.6: head changes, loads and unloads, T0 with
filament at one or both of its switches, and a print with two heads.

- All seven heads: pick up, load, and heat the right nozzle. Prints with two and
  with four heads.
- Unload, load again, a remapped head, pause and resume on both kinds of head,
  cancel, runout (also with "Infinite Spool" set).
- A failed unload, and filament pulled out during a load, outside a print.
- A print that comes to an empty head: the pause, a load that fails, a load that
  works, resume, and the print to its end.
- Nozzle changer faults, in a print and outside: a head missing from its dock, a
  head that isn't picked up, a head that doesn't stay in its dock, and a second
  head gone from its dock. Each with the repair, resume, and the print to its
  end. Also resume before the repair, and cancel instead of resume.
- Copy and mirror mode, with head 1 and with a remapped head 5: the second
  carriage's position and both extruders' feed, measured at the emulated motors,
  before and after a pause. Cancel.
- A runout in a print with one head and in copy mode: resume with the head
  empty, a new load, resume, height and feed afterwards.
- Pause and resume with T1 and T5 trading places in AFC's map.
- Install, install again, repair, `--reset-config`, uninstall, `--purge`, and
  the refusals. After an uninstall Klipper's files and `printer.cfg` are what
  they were.
- Next to lanetag-klipper, installed in either order and removed in either
  order: tags to all seven lanes, a spool moved to another lane, filament put in
  after the scan, restarts, a print with each spool's usage in Spoolman.

- The AFC panels of Mainsail 2.20.0 and Fluidd 1.39.0, see below.

After a full unload the emulated feeder can't grip the filament until it is
pushed in again. A real M1D may differ.

## The AFC panel in Mainsail and Fluidd

The Mainsail that Sovol ships (2.13.2) has no AFC panel. Everything else in it
works with AFC installed, and `T0` to `T6` and AFC's commands work from its
console. For the panel you need a newer Mainsail, or Fluidd. The installer
doesn't change your web interface.

- Load, unload, tool mapping and spool work from both panels. Fluidd also has
  a button per head which picks it up or puts it back.
- Eject on a lane that isn't loaded does nothing but show a warning: pull the
  filament out of the feeder by hand.
- "Infinite Spool" can be set in the panel, but does nothing here: on a
  runout Sovol's feeder pauses the print and no other head takes over.
- Fluidd 1.39.0 stopped updating after Klipper restarted, twice on the emulator,
  all of it and not only the AFC panel. Reload the page. Mainsail went on.

## lanetag-klipper next to AFC

LaneTag gives the spool to AFC's lane, and AFC keeps it. From reading its code,
not tested: while AFC is installed LaneTag doesn't write the filament to Sovol's
own touchscreen.

## Not tested or not done

- a real M1D
- copy and mirror mode: a runout of T0, a nozzle changer fault
- a jam in a nozzle
- a nozzle whose temperature sensor fails, and a broken dock or lock sensor
- infinite spool (going on with another head after a runout): not supported
- the touchscreen
- pressure advance per spool from lanetag-klipper with AFC
