"""Run with dbus-run-session -- python3 test_venus.py on Venus OS."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import dbus
from gi.repository import GLib
import pymodbus.client.sync as sync


class SimulatedClient:
    def __init__(self, *args, **kwargs):
        self.reads = []

    def connect(self):
        return True

    def read_holding_registers(self, address, count, unit):
        self.reads.append(address)
        words = [0] * count
        if address == 40190:
            words[16:20] = [65536-300, 65536-200, 65536-150, 50]
        elif address == 40071:
            words[1], words[8], words[12], words[23] = 15, 232, 3600, 1000
        elif address == 0xF304:
            words[:] = [0, 0x4580]  # 4096 W
        elif address == 0xF001:
            words[0] = 50
        elif address in (40004, 40123):
            words[0] = 0x5345
        elif address != 0xF142:
            raise AssertionError(address)
        return SimpleNamespace(registers=words, isError=lambda: False)


def main(source):
    if not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        raise RuntimeError('Use dbus-run-session')
    bus = dbus.SessionBus()
    if any(n.startswith('com.victronenergy.') for n in bus.list_names()):
        raise RuntimeError('Expected an isolated bus')
    sync.ModbusTcpClient = SimulatedClient
    phase = os.getenv('SOLAREDGE_PV_PHASE', '').upper()
    readonly = os.getenv('SOLAREDGE_READ_ONLY') == '1'
    os.environ['SOLAREDGE_HOST'] = 'localhost'
    scope = {'__file__': 'dbus-solaredge.py', '__name__': '__main__'}

    def check():
        try:
            services = scope['dbusservice']
            pv = services['pvinverter.pv0']
            assert bus.name_has_owner('com.victronenergy.grid.grid_id00')
            assert bus.name_has_owner('com.victronenergy.pvinverter.pv0.pvinverter_id00')
            assert services['grid']['/Ac/Power'] == 300
            assert services['grid']['/Ac/L3/Power'] == -50
            assert pv['/Ac/Power'] == 3600
            for line in ('L1', 'L2', 'L3'):
                expected = 1200 if not phase else (3600 if phase == line else None)
                assert pv['/Ac/' + line + '/Power'] == expected
            reads = scope['modbusClient'].reads
            assert reads.count(40071) >= 2
            assert (0xF001 in reads) == (not readonly)
            if readonly:
                assert set(reads) == {40004, 40123, 40190, 40071}
            else:
                assert pv['/Ac/PowerLimit'] == 2048
            print('PASS', phase or 'three-phase', 'monitor' if readonly else 'control')
            scope['passed'] = True
        finally:
            scope['mainloop'].quit()
        return False

    GLib.timeout_add(1600, check)
    exec(compile(source, scope['__file__'], 'exec'), scope)
    assert scope.get('passed')


if __name__ == '__main__':
    main(Path(__file__).with_name('dbus-solaredge.py').read_text())
