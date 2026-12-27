# M1D_AFC

**EXPERIMENTAL. Tested on an emulated M1D only, never on a real printer. There
is no installer yet.**

[AFC-Klipper-Add-On](https://github.com/AFCProject/AFC-Klipper-Add-On) on the
Sovol M1D: its seven heads (T0 fixed, T1-T6 changeable) as seven AFC lanes,
each loaded by Sovol's own feeder. AFC and Sovol's files stay unmodified.

| File | |
| --- | --- |
| `extras/m1d_afc.py` | Klipper module `[m1d_afc]`: stand-in extruders for T1-T6, head and filament states, load and unload |
| `config/AFC/` | AFC's config for the M1D |
| `AFC_COMMIT` | the AFC commit this was tested with |
| `tests/` | installs into the emulated printer, and the test prints |

## How it behaves

- `T0` to `T6`, and `M104`/`M109` with a `T`, mean the AFC lane mapped to that
  number. Inside Sovol's own macros they mean the physical head. Name macros of
  your own which need the physical head in `physical_macros`.
- `M104`/`M109` without a `T` stay T0's heater, as Sovol has it.
- After a change of head AFC restores Z but not X/Y: the two carriages don't
  reach the same X, and Sovol leaves the new head beside the bed.
- On a runout Sovol's feeder pauses the print and pulls the rest back. AFC only
  shows the lane as empty.
- `AFC_HEAD_STATUS` prints what the module sees.

## Tested on the emulator

Homing, picking up T1 and T3, changes between T0 and T1, load, unload, load
again, temperatures, a remapped head, prints with two heads, pause and resume on
both kinds of head, cancel, runout.

After a full unload the emulated feeder can't grip the filament until it is
pushed in again. A real M1D may differ.

## Not tested or not done

- a real M1D
- installer and uninstaller
- T2, T4, T5 and T6 on the carriage
- copy and mirror mode
- a jam, a head that isn't picked up, a nozzle changer fault
- infinite spool (going on with another head after a runout): not supported
- Mainsail's and Fluidd's AFC panels, the touchscreen
- next to lanetag-klipper
