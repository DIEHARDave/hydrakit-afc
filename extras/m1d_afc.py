# M1D_AFC: AFC-Klipper-Add-On on the Sovol M1D
#
# AFC expects one Klipper extruder per toolhead. The M1D has two: `extruder`
# (T0, the fixed head) and `flexible_extruder`, which the six changeable heads
# T1-T6 share, each with a heater of its own (`heater_generic Nozzle_1..6`).
# This module gives AFC what it expects, without a change to AFC or to Sovol's
# files:
#   - a stand-in extruder object for each changeable head (extruder1..6)
#   - which head is on the carriage, from Sovol's nozzle changer
#   - filament states, from Sovol's sensors
#   - load and unload commands which use Sovol's own feeder macros
#   - T0-T6, M104 and M109 which mean AFC's mapped lane in a print file and
#     the physical head inside Sovol's own macros
#
# [m1d_afc] has to come before the first [AFC...] section.
#
# Copyright (C) 2026 DIEHARDave
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging
import os
import sys

HEADS = 6                       # changeable heads, T1..T6
FLEX = 'flexible_extruder'
POLL = .5
STABLE = 1.                     # s a sensor's state has to last
FEED_TIMEOUT = 300.
MIN_TEMP = 170                  # Sovol's config allows extrusion at 0 C
SWAPPING = ('ToolSwap', 'ToolDock', 'ToolPickup')       # AFC's states

# Sovol's commands which name heads (T{n}, M104/M109 T{n}) by their place in
# the printer. A name which isn't there is skipped.
PHYSICAL = """
    G28 START_PRINT END_PRINT CANCEL_PRINT PAUSE RESUME _T_INNER
    _TOOL_CHANGE _TOOL_CHANGE_PHASE_POST_PLAN _GRAB_NOZZLE _PLACE_NOZZLE
    _INPUT_SHAPER _TIMEOUT_CLEAN_NOZZLE _TIMEOUT_CLEAN_NOZZLE_MOVE
    _CHECK_AND_CLEAN_NOZZLE _HEATING_NOZZLE _CLEAR_EXTRUDER_COOLING
    _AUX_PREHEAT _MEMORY_NOZZLE _FLEXIBL_LOAD_FILAMENT _FLEXIBL_UNLOAD_FILAMENT
    _EXTRUDERF_LOAD _EXTRUDERF_UNLOAD _CLEAR_EXTRUDER_FILAMENT_COOLING
    _CLEAR_EXTRUDER_FILAMENT_MORE_COOLING _QUIT_PROCESS _TOOL_LOCATE_XYZ
    _AUTO_CALC_X_ROT AUX_FEED_UNLOAD_SYNC_SEQUENCE _CLOG_RETRY_NOZZLE
    Z_OFFSET_CALIBRATION QUAD_GANTRY_LEVEL BED_MESH_CALIBRATE
""".split()


def add_afc_lib():
    """Newer AFC keeps part of its code in a Python package, lib/src/afc_lib
    beside its extras folder, and its own installer puts that into Klipper's
    environment with pip. It has no dependencies, so it is enough to make it
    known here, before AFC is loaded: nothing to install or to remove, and it
    always fits the AFC that is linked."""
    afc = os.path.realpath(os.path.join(os.path.dirname(__file__), 'AFC.py'))
    lib = os.path.join(os.path.dirname(os.path.dirname(afc)), 'lib', 'src')
    if (os.path.isfile(os.path.join(lib, 'afc_lib', '__init__.py'))
            and lib not in sys.path):
        sys.path.insert(0, lib)


class HeadExtruder:
    """What AFC uses of a toolhead's extruder, for one of T1-T6. It has no
    get_status, so Moonraker and the screens don't list it."""
    def __init__(self, bridge, head):
        self.bridge = bridge
        self.head = head
        self.name = 'extruder%d' % head
        self.position = 0.      # filament this head has used, mm

    def get_name(self):
        return self.name

    def get_heater(self):
        return self.bridge.heater(self.head)

    def get_trapq(self):
        # (motion_report asks every extruder1, extruder2 ... for it)
        return self.bridge.flex.get_trapq()

    @property
    def extruder_stepper(self):
        return self.bridge.flex.extruder_stepper

    def find_past_position(self, print_time):
        self.bridge.track(print_time)
        return self.position


class M1DAFC:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        if (not config.has_section(FLEX)
                or not config.has_section('nozzle_changer')):
            raise config.error("[m1d_afc] is for the Sovol M1D: this config has"
                               " no [flexible_extruder] or [nozzle_changer]")
        if self.printer.lookup_object('AFC', None) is not None:
            raise config.error("[m1d_afc] has to come before the first [AFC]"
                               " section: include it first")
        extra = config.get('physical_macros', '')
        self.physical_names = PHYSICAL + extra.replace(',', ' ').split()
        self.depth = 0          # inside this many of Sovol's own commands
        self.resuming = None    # inside Sovol's RESUME: checked, unchecked
        self.busy = False       # our own load or unload is running
        self.changer = self.feeder = self.toolhead = None
        self.flex_position = None
        self.last_extruder = None
        self.spool_head = None  # head whose spool Spoolman has as the active one
        self.seen = {}          # sensor: (state, since)
        self.early = set()      # heads whose filament was shown before PREP
        self.extruders = {}     # head: AFC_extruder
        self.standins = {}
        for n in range(1, HEADS + 1):
            self.standins[n] = HeadExtruder(self, n)
            self.printer.add_object('extruder%d' % n, self.standins[n])
        add_afc_lib()
        # (before AFC is loaded: this handler has to run before AFC's)
        self.printer.register_event_handler('klippy:connect', self.connect)
        self.printer.register_event_handler('klippy:ready', self.ready)
        self.afc = self.printer.load_object(config, 'AFC')
        self.function = self.printer.load_object(config, 'AFC_functions')
        # AFC takes these from the instance when it registers its commands
        self.afc_change_tool = self.afc.cmd_CHANGE_TOOL
        self.afc.cmd_CHANGE_TOOL = self.cmd_change_tool
        self.afc.cmd_AFC_M104 = self.cmd_m104
        self.afc.cmd_AFC_M109 = self.cmd_m109
        self.function.get_current_extruder = self.current_extruder
        self.afc_save_pos = self.afc.save_pos
        self.afc.save_pos = self.save_pos
        self.afc_restore_pos = self.afc.restore_pos
        self.afc.restore_pos = self.restore_pos
        self.saved_head = None
        self.gcode.register_command('AFC_HEAD_LOAD', self.cmd_load,
                                    desc="Load a head with Sovol's feeder")
        self.gcode.register_command('AFC_HEAD_UNLOAD', self.cmd_unload,
                                    desc="Unload a head with Sovol's feeder")
        self.gcode.register_command('AFC_HEAD_STATUS', self.cmd_status,
                                    desc="What M1D_AFC sees")

    # setup
    def connect(self):
        look = self.printer.lookup_object
        self.toolhead = look('toolhead')
        self.changer = look('nozzle_changer')
        self.feeder = look('auxiliary_feed', None)
        if self.sensor('nozzle_filament_1') is None:
            raise self.printer.config_error(
                "[m1d_afc]: this printer's firmware has no nozzle_filament_1"
                " sensor, so filament at T1 to T6 can't be seen")
        for name, ext in self.printer.lookup_objects('AFC_extruder'):
            head = self.head_of(ext.th_extruder_name)
            if head is None:
                raise self.printer.config_error(
                    "[%s]: extruder_name has to be extruder, or extruder1 to"
                    " extruder%d" % (name, HEADS))
            self.extruders[head] = ext
            ext.on_shuttle = (lambda e=ext:
                              self.current_extruder() == e.th_extruder_name)
            if ext.tc_lane is not None:
                ext.tc_lane.activate_toolhead_extruder = (
                    lambda h=head: self.after_swap(h))

    def ready(self):
        # AFC's PREP takes over PAUSE and RESUME later and gives Sovol's a new
        # name: they are wrapped now, and PREP renames the wrapped ones.
        for handlers in (self.gcode.ready_gcode_handlers,
                         self.gcode.base_gcode_handlers):
            for n in self.physical_names:
                renamed = '_AFC_RENAMED_%s_' % n
                if renamed in handlers:
                    n = renamed         # AFC's own stays as it is
                func = handlers.get(n)
                if func is not None and not hasattr(func, 'm1d_afc'):
                    handlers[n] = self.wrap(func, 'RESUME' in n)
        self.last_extruder = self.current_extruder()
        self.before_prep()
        self.reactor.register_timer(self.poll, self.reactor.monotonic() + POLL)

    def wrap(self, func, resume=False):
        def physical(gcmd):
            self.depth += 1
            before = self.resuming
            if resume:
                # (CLOG_OK=1 is Sovol's way to resume without its checks)
                self.resuming = ('unchecked' if gcmd.get_int('CLOG_OK', 0)
                                 else 'checked')
            try:
                return func(gcmd)
            except self.printer.command_error as e:
                if self.depth == 1 and self.afc.in_toolchange:
                    head = None
                    if gcmd.get_command() == '_T_INNER':
                        head = gcmd.get_int('T', None, minval=0, maxval=HEADS)
                    self.show_error(self.map_problem(head)
                                    or "Sovol's head change: %s" % e)
                raise
            finally:
                self.depth -= 1
                self.resuming = before
        physical.m1d_afc = True
        return physical

    @property
    def flex(self):
        return self.printer.lookup_object(FLEX)

    # heads
    def head_of(self, name):
        if name == 'extruder':
            return 0
        num = name[8:] if name.startswith('extruder') else ''
        if num.isdigit() and 1 <= int(num) <= HEADS:
            return int(num)
        return None

    def heater(self, head):
        if not head:
            return self.printer.lookup_object('extruder').get_heater()
        return self.printer.lookup_object('heaters').lookup_heater(
            'Nozzle_%d' % head)

    def carriage_head(self):
        head = self.changer.get_current_nozzle_id()
        return head if 1 <= head <= HEADS else None

    def current_head(self):
        name = self.toolhead.get_extruder().get_name()
        if name == 'extruder':
            return 0
        return self.carriage_head() if name == FLEX else None

    def current_extruder(self):
        head = self.current_head()
        if head is None or head not in self.extruders:
            return None
        return self.extruders[head].th_extruder_name

    def after_swap(self, head):
        # In place of AFC's activation: Sovol's macro did it. An error here
        # makes AFC pause the print instead of going on with the wrong head.
        eventtime = self.reactor.monotonic()
        fault = self.changer.get_status(eventtime)['system_state'] == 'FAULT'
        msg = None
        if self.current_head() != head:
            msg = self.map_problem(head) or (
                "T%d was not picked up (%s). Sovol's message is in the"
                " console." % (head, "a nozzle changer fault" if fault else
                               "a nozzle changer problem, or disabled"))
        elif fault and self.sensor('nozzle_filament_1'):
            msg = "Sovol's nozzle changer reports a fault at T%d" % head
        elif fault:
            # In a print Sovol picks up no head with an empty nozzle: it pauses
            # and lets the heads cool. AFC would go on and load it, cold.
            msg = ("T%d is empty, so the print is paused. Load it, then"
                   " resume." % head)
        if msg is not None:
            self.show_error("M1D_AFC: " + msg)
            raise self.gcode.error("M1D_AFC: " + msg)
        self.sync(head, eventtime, now=True)

    def screen_map(self, head):
        """The head Sovol's macros pick for this one: firmware 1.8.6 can map
        heads on the touchscreen, and go on with another one after a runout"""
        saved = self.printer.lookup_object('save_variables', None)
        macro = self.printer.lookup_object('gcode_macro _T_INNER', None)
        if saved is None or 'runout_redirect' not in getattr(
                macro, 'variables', {}):
            return head         # an older firmware
        var = saved.get_status(None)['variables']

        def on(name, default):
            return str(var.get(name, default)).lower() not in (
                'false', '0', 'none', '', 'off')
        order = str(var.get('map_nozzles', '0123456'))
        if on('map_nozzles_enabled', True) and ''.join(
                sorted(order)) == '0123456':
            head = int(order[head])
        if (macro.variables['runout_redirect']
                and on('continue_printing_nozzle_enabled', False)
                and var.get('continue_printing_nozzle_src') == head):
            head = int(var.get('continue_printing_nozzle_tgt', head))
        return head

    def map_problem(self, head):
        other = head if head is None else self.screen_map(head)
        if other == head:
            return None
        return ("The touchscreen's head mapping turns T%d into T%d. With AFC,"
                " map heads in AFC only." % (head, other))

    def show_error(self, msg):
        """For AFC's panel, which would only show that something unexpected
        happened. The caller raises: AFC pauses then if it has to."""
        self.afc.error.AFC_error(msg, pause=False, gcmd=None)

    def save_pos(self):
        # (newer AFC replaces the place of a pause that CLEAR_PAUSE ended)
        stale = (getattr(self.afc, 'position_saved_for_pause', False)
                 and not self.afc.in_toolchange
                 and not self.function.is_paused())
        had = self.afc.position_saved and not stale
        self.afc_save_pos()
        if self.afc.position_saved and not had:
            self.saved_head = self.current_head()

    def restore_pos(self, move_z_first=True):
        # A lane loaded while the print is paused: the place to go back to, and
        # the extrusion mode with it, are for RESUME. AFC would go down to the
        # print now, and RESUME would leave the head too high and in M82.
        if self.function.is_paused():
            if self.afc.current_state != 'Error':
                self.afc.current_state = type(self.afc.current_state).IDLE
            return
        # The two carriages don't reach the same X, and Sovol's change leaves
        # the new head beside the bed for the slicer's next move. So AFC only
        # goes back to a place the same head was at; Z and the rest as usual.
        if self.afc.position_saved and self.current_head() != self.saved_head:
            pos = self.afc.gcode_move.last_position
            self.afc.last_gcode_position[:2] = pos[:2]
        self.afc_restore_pos(move_z_first)

    def track(self, print_time):
        pos = self.flex.find_past_position(print_time)
        if self.flex_position is not None:
            head = self.carriage_head()
            if head is not None:
                self.standins[head].position += pos - self.flex_position
        self.flex_position = pos

    # filament
    def sensor(self, name):
        """Filament at this sensor, or None if there is no such sensor"""
        obj = self.printer.lookup_object('filament_switch_sensor ' + name, None)
        if obj is not None:
            return bool(obj.runout_helper.filament_present)
        # (Sovol's firmware 1.8.6 made nozzle_filament_1 a button)
        obj = self.printer.lookup_object('gcode_button ' + name, None)
        if obj is not None:
            return obj.get_status(None)['state'] == 'PRESSED'
        return None

    def feeder_sensor(self, head):
        if not head:
            return bool(self.sensor('nozzle_filament_0'))
        channel = head
        if self.feeder is not None:
            channel = self.feeder.nozzle_to_channel[head]
        return bool(self.sensor('fil_t%d' % channel))

    def nozzle_sensor(self, head):
        """Filament at the nozzle, or None if the printer can't tell now (the
        sensor is on the carriage: a parked head has none)"""
        if not head:
            # T0's head has a switch of its own; nozzle_filament_0 is where its
            # filament comes in
            loaded = self.sensor('nozzle_pla')
            return self.feeder_sensor(head) if loaded is None else loaded
        status = self.changer.get_status(self.reactor.monotonic())
        if (self.carriage_head() != head or status['lock_status'] != 'LOCKED'
                or status['system_state'] != 'IDLE'):
            return None
        return self.sensor('nozzle_filament_1')

    def empty(self, head):
        """No filament at a head which was picked up just now: its sensor may
        take a moment"""
        end = self.reactor.monotonic() + STABLE
        while self.nozzle_sensor(head) is False:
            if self.reactor.monotonic() > end:
                return True
            self.reactor.pause(self.reactor.monotonic() + .1)
        return False

    def feeder_busy(self):
        run = getattr(self.feeder, 'runtime', None)
        return run is not None and (run.loading or run.unloading)

    def settled(self, key, state, eventtime):
        old = self.seen.get(key)
        if old is None or old[0] != state:
            self.seen[key] = (state, eventtime)
            return False
        return eventtime - old[1] >= STABLE

    def sync(self, head, eventtime, now=False):
        ext = self.extruders.get(head)
        lane = ext.tc_lane if ext is not None else None
        if lane is None or ext.lanes.get(lane.name) is not lane:
            return False        # a real AFC unit feeds this head
        present = self.feeder_sensor(head)
        settled = self.settled(('feed', head), present, eventtime)
        if not settled and not now:
            present = bool(lane._load_state)
        loaded = self.nozzle_sensor(head)
        if (loaded is None
                or not self.settled(('head', head), loaded, eventtime)
                and not now):
            loaded = bool(lane.tool_loaded)
        # (filament at the nozzle with none at the feeder: the end of a spool,
        # which Sovol's runout is about to handle)
        changed = False
        if head in self.early and settled:
            self.early.discard(head)
            if present and not loaded:
                changed = True
                lane.set_loaded(gcmd='callback')
        if bool(lane._load_state) != present or bool(lane.prep_state) != present:
            lane._load_state = lane.prep_state = present
            lane.loaded_to_hub = present
            changed = True
            if present and not loaded:
                lane.set_loaded(gcmd='callback')
        if bool(lane.tool_loaded) != loaded:
            changed = True
            if loaded:
                lane.set_tool_loaded(gcmd='callback')
            else:
                lane.set_tool_unloaded(gcmd='callback')
                if present:
                    # still in the feeder: AFC shows it as ready to load
                    lane.set_loaded(gcmd='callback')
        if changed and not present and not loaded:
            lane.set_unloaded(gcmd='callback')
        ext._apply_virtual_tool_start_state(loaded)
        return changed

    def before_prep(self):
        """The feeder's sensors for whoever looks before AFC's PREP is done
        (LaneTag takes a lane that gets filament then for a new spool)"""
        for head, ext in self.extruders.items():
            lane = ext.tc_lane
            if lane is not None and ext.lanes.get(lane.name) is lane:
                lane._load_state = lane.prep_state = self.feeder_sensor(head)
                self.early.add(head)

    def follow_spool(self):
        """Sovol's change macro can purge the new nozzle before it is done
        (30 mm, when the nozzle was unused for long), and AFC tells Spoolman
        about the new spool only after it: the old one would pay"""
        head = self.current_head()
        if self.afc.in_toolchange and head not in (None, self.spool_head):
            ext = self.extruders.get(head)
            if ext is not None and ext.tc_lane is not None:
                self.afc.spool.set_active_spool(ext.tc_lane.spool_id)
        if head is not None:
            self.spool_head = head

    def tidy(self, eventtime):
        """An error in Sovol's macros ends AFC's command half way, and AFC
        would show "Unloading" from then on. With no command running and no
        print going on, nothing is under way. A paused print keeps AFC's error
        and the place to go back to. Otherwise that place is dropped: AFC keeps
        it until a print starts, and the next head change would go down to the
        old Z, wherever the head was moved to since."""
        paused = self.function.is_paused()
        idle = type(self.afc.current_state).IDLE
        lanes = [e.tc_lane for e in self.extruders.values()
                 if e.tc_lane is not None
                 and e.tc_lane.status in ('Tool Loading', 'Tool Unloading')]
        stuck = bool(lanes or not paused and (self.afc.in_toolchange
                                              or self.afc.position_saved)
                     or self.afc.current_state not in (idle, 'Error')
                     or any(e.status in SWAPPING
                            for e in self.extruders.values()))
        waits = (not stuck or self.gcode.mutex.test() or self.busy
                 or self.feeder_busy()
                 or self.function.in_print() and not paused)
        if not self.settled('stuck', not waits, eventtime) or waits:
            return
        if not paused:
            self.afc.in_toolchange = self.afc.position_saved = False
            self.afc.position_saved_for_pause = False   # (newer AFC's)
        self.afc.current_loading = None
        if self.afc.current_state != 'Error':
            self.afc.current_state = idle
        for ext in self.extruders.values():
            ext.next_pickup = False
            if ext.status in SWAPPING:
                ext.status = idle
        for lane in lanes:
            if lane.tool_loaded:
                lane.set_tool_loaded(gcmd='callback')
            elif lane._load_state:
                lane.set_loaded(gcmd='callback')
            else:
                lane.set_unloaded(gcmd='callback')
        self.last_extruder = None       # (poll goes on with the rest)

    def poll(self, eventtime):
        try:
            if self.afc.prep_done:
                self.tidy(eventtime)
            self.follow_spool()
            self.track(self.toolhead.mcu.estimated_print_time(eventtime))
            if not self.afc.prep_done:
                self.before_prep()
            if (self.afc.prep_done and not self.busy and not self.feeder_busy()
                    and not (self.afc.in_toolchange
                             and self.gcode.mutex.test())):
                changed = False
                for head in self.extruders:
                    changed |= self.sync(head, eventtime)
                # a change by Sovol's own macros or screen
                name = self.current_extruder()
                if self.depth == 0 and (changed or name != self.last_extruder):
                    self.last_extruder = name
                    self.function.handle_activate_extruder(0, gcmd='callback')
                    self.afc.save_vars()
        except Exception:
            logging.exception("m1d_afc: poll")
        return self.reactor.monotonic() + POLL

    # commands AFC would answer
    def cmd_change_tool(self, gcmd):
        name = gcmd.get_command().upper()
        if self.depth and name[:1] == 'T' and name[1:].isdigit():
            head = int(name[1:])
            self.run("_T_INNER T=%d" % head)
            # Sovol's RESUME goes on with the print even when its head change
            # failed: an error here keeps the print paused.
            if self.resuming:
                state = self.changer.get_status(self.reactor.monotonic())
                msg = None
                if (self.current_head() != head
                        or head and state['system_state'] == 'FAULT'):
                    msg = ("M1D_AFC: T%d was not picked up, so the print stays"
                           " paused. Sovol's message is in the console." % head)
                elif self.resuming == 'checked' and self.empty(head):
                    # Sovol is content with filament at the feeder
                    msg = ("M1D_AFC: T%d is empty, so the print stays paused."
                           " Load it, then resume." % head)
                if msg is not None:
                    self.show_error(msg)
                    raise self.gcode.error(msg)
            return
        return self.afc_change_tool(gcmd)

    def set_temp(self, gcmd, wait):
        # Sovol's own M104 and M109, so its meaning stays: no T is T0's heater
        head = gcmd.get_int('T', None, minval=0)
        # MAP=0 is how Sovol's macros say that they mean the physical head
        # (Klipper reads "M104 T1 MAP=0" as MAP being "=0")
        use_map = gcmd.get('MAP', '1').lstrip('=') != '0'
        if head is not None and use_map and not self.depth:
            lane = self.afc.lanes.get(self.afc.tool_cmds.get('T%d' % head))
            if lane is not None:
                mapped = self.head_of(lane.extruder_obj.th_extruder_name)
                head = head if mapped is None else mapped
        self.sovol_temp('M109' if wait else 'M104', gcmd.get_float('S', 0.),
                        head, use_map)

    def sovol_temp(self, name, temp, head, use_map=True):
        # (_AFC_RENAMED_M104_ can't be run as G-code, but its handler takes its
        # parameters from the line)
        name = '_AFC_RENAMED_%s_' % name
        line = '%s S=%.3f' % (name, temp)
        if head is not None:
            line += ' T=%d' % head
        if not use_map:
            line += ' MAP=0'
        self.gcode.ready_gcode_handlers[name](
            self.gcode.create_gcode_command(name, line, {}))

    def cmd_m104(self, gcmd):
        self.set_temp(gcmd, False)

    def cmd_m109(self, gcmd, wait=True):
        self.set_temp(gcmd, wait)

    def run(self, script):
        self.gcode.run_script_from_command(script)

    def wait_feeder(self, gcmd):
        end = self.reactor.monotonic() + FEED_TIMEOUT
        run = self.feeder.runtime
        while run.loading or run.unloading or run.channel_change_in_progress:
            if self.printer.is_shutdown() or self.reactor.monotonic() > end:
                raise gcmd.error("M1D_AFC: Sovol's feeder did not finish")
            self.reactor.pause(self.reactor.monotonic() + .1)

    def begin(self, gcmd):
        """The head and temperature for a load or unload, or an error"""
        head = gcmd.get_int('HEAD', minval=0, maxval=HEADS)
        if self.current_head() != head:
            raise gcmd.error("M1D_AFC: T%d is not the active head" % head)
        heater = self.heater(head)
        temp = heater.get_temp(self.reactor.monotonic())[1]
        if temp < max(MIN_TEMP, heater.min_extrude_temp):
            raise gcmd.error("M1D_AFC: T%d is set to %d C, too cold to load or"
                             " unload" % (head, temp))
        return head, int(temp)

    # Moves to the head's purge place at its temperature, runs `steps` there
    # and parks again as Sovol's screen does it
    def at_purge(self, head, temp, steps):
        var = "SET_GCODE_VARIABLE MACRO=_global_var VARIABLE=%s VALUE=%s"
        self.depth += 1
        self.busy = True
        try:
            if head:
                self.run(var % ('flexible_head_heating_completed', 'False'))
                self.run(var % ('last_preheat_nozzle', '-1'))
                self.run("_AUX_PREHEAT T=%d N=%d" % (temp, head))
                park = "_CLEAR_EXTRUDER_FILAMENT_COOLING N=%d" % head
            else:
                self.run(var % ('fixed_head_heating_completed', 'False'))
                self.run("_HEATING_NOZZLE T=%d" % temp)
                park = "_CLEAR_EXTRUDER_COOLING"
            try:
                steps()
            except self.printer.command_error as e:
                # for AFC's panel: Sovol's own error is only in the console
                self.show_error("T%d: %s" % (head, e))
                raise
            finally:
                if not self.printer.is_shutdown():
                    self.run(park)
                    # (Sovol's macro turns the head off)
                    self.sovol_temp('M104', temp, head, False)
        finally:
            self.busy = False
            self.depth -= 1

    def cmd_load(self, gcmd):
        head, temp = self.begin(gcmd)

        def steps():
            if not head:
                self.run("_EXTRUDERF_LOAD")
                if self.empty(head):
                    raise gcmd.error("M1D_AFC: no filament at T0 after the"
                                     " load. Push it in as far as the head,"
                                     " then load again")
                return
            self.wait_feeder(gcmd)
            self.run("SELECT_CHANNEL NOZZLE=%d" % head)
            self.wait_feeder(gcmd)
            self.run("AUX_FEED_LOAD_FILAMENT")
            self.wait_feeder(gcmd)
            if not self.sensor('nozzle_filament_1'):
                raise gcmd.error("M1D_AFC: no filament at T%d after the load"
                                 % head)
            # Sovol's macro: its own load ends at once, then it purges
            self.run("_FLEXIBL_LOAD_FILAMENT")
            self.wait_feeder(gcmd)
        self.at_purge(head, temp, steps)
        self.extruders[head]._apply_virtual_tool_start_state(True)

    def cmd_unload(self, gcmd):
        head, temp = self.begin(gcmd)

        def steps():
            if not head:
                self.run("_EXTRUDERF_UNLOAD")
                return
            self.wait_feeder(gcmd)
            self.run("SELECT_CHANNEL NOZZLE=%d" % head)
            self.wait_feeder(gcmd)
            self.run("_FLEXIBL_UNLOAD_FILAMENT")
            self.wait_feeder(gcmd)
            if self.sensor('nozzle_filament_1'):
                raise gcmd.error("M1D_AFC: T%d still has filament after the"
                                 " unload" % head)
        self.at_purge(head, temp, steps)
        self.extruders[head]._apply_virtual_tool_start_state(False)

    def cmd_status(self, gcmd):
        out = ["head: %s" % self.current_extruder()]
        for head in sorted(self.extruders):
            ext = self.extruders[head]
            lane = ext.tc_lane
            out.append("T%d: feeder %s, nozzle sensor %s, loaded %s, map %s,"
                       " used %.1f mm" % (
                           head, self.feeder_sensor(head),
                           self.nozzle_sensor(head),
                           bool(lane is not None and lane.tool_loaded),
                           ",".join(lane.map) if lane is not None else "-",
                           self.standins[head].position if head else 0.))
        gcmd.respond_info("\n".join(out))


def load_config(config):
    return M1DAFC(config)
