"""python -m cozmonaute.simulateur: a simulated Cozmo to connect the console to (docs/simulator.md)."""
import argparse
import math
import signal
import sys
import threading

from .simulateur import SimulatedCozmo
from .transport import ROBOT_PORT


# Not the serial of a real robot: the console keeps one memory per serial, and a person trying
# the simulator must not write into the memory of their own Cozmo (--serial to impersonate one).
CONSOLE_SERIAL = 0x51C0DE00


def _integer(text):
    return int(text, 0)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m cozmonaute.simulateur',
        description='Simulated Cozmo: the console connects to it like to a real robot (UDP, port 5551).')
    parser.add_argument('--host', default='127.0.0.1',
                        help='listening address (default 127.0.0.1; 127.0.0.2, 127.0.0.3... for several robots)')
    parser.add_argument('--port', type=int, default=ROBOT_PORT, help=argparse.SUPPRESS)
    parser.add_argument('--serial', type=_integer, default=CONSOLE_SERIAL,
                        help='body serial number (default 0x{:08x}, specific to the simulator; the console '
                             'keeps one memory per serial number)'.format(CONSOLE_SERIAL))
    parser.add_argument('--battery', type=float, default=0.8, help='battery charge, from 0 to 1 (default 0.8)')
    parser.add_argument('--charge-duration', type=float, default=1800.0,
                        help='charging time on the charger, in seconds (default 1800)')
    parser.add_argument('--off-charger', action='store_true', help='start on the table, off the charger')
    parser.add_argument('--cubes', type=int, default=3, choices=range(0, 4), help='number of cubes (default 3)')
    parser.add_argument('--cube-slots', type=int, default=3, choices=(1, 2, 3),
                        help='simultaneous capacity (default 3; reduce to simulate a fault)')
    parser.add_argument('--markers', default=None,
                        help='marker library (Cozmonaute JSON catalog or PyCozmo markers.npz)')
    parser.add_argument('--quiet', action='store_true', help='do not print the state every 5 s')
    return parser.parse_args(argv)


def describe(sim):
    snap = sim.snapshot()
    r = snap['robot']
    where = 'on the charger' if snap['on_charger'] else 'x {:.0f} mm, y {:.0f} mm'.format(r['x'], r['y'])
    link = 'client connected' if snap['connected'] else 'waiting for a client'
    return '{}; {}; heading {:.0f}°; head {:.0f}°; battery {} V{}'.format(
        link, where, math.degrees(r['heading']), math.degrees(r['head_rad']), '{:.2f}'.format(r['voltage']),
        ' (charging)' if snap['charging'] else '')


def main(argv=None):
    args = parse_args(argv)
    sim = SimulatedCozmo(args.host, args.port, serial=args.serial, cubes=tuple(range(1, args.cubes + 1)),
                         markers=args.markers, cube_slots=args.cube_slots)
    sim.world.charge_duration = args.charge_duration
    sim.set_battery(charge=args.battery)
    if args.off_charger:
        sim.place_robot(100.0, 0.0, 0.0)
    try:
        sim.start()
    except OSError as exc:
        print('Cannot listen on {}:{}: {}'.format(args.host, args.port, exc), file=sys.stderr)
        return 1
    print('Simulated Cozmo listening on {}:{} (serial 0x{:08x}).'.format(args.host, args.port, args.serial))
    print('In the console: connect the robot to address {}.'.format(args.host))
    if not sim.markers_available:
        print('No marker library: the cubes are drawn without a symbol.')
    print('Ctrl-C to stop.')
    done = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: done.set())
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    while not done.wait(5.0):
        if not args.quiet:
            print(describe(sim), flush=True)
    sim.stop()
    print('Simulator stopped.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
