"""python -m cozmonaute.simulateur: a simulated Cozmo to connect the console to (docs/simulateur.md)."""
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
        description='Cozmo simulé : la console s’y connecte comme à un vrai robot (UDP, port 5551).')
    parser.add_argument('--host', default='127.0.0.1',
                        help='adresse d’écoute (défaut 127.0.0.1 ; 127.0.0.2, 127.0.0.3… pour plusieurs robots)')
    parser.add_argument('--port', type=int, default=ROBOT_PORT, help=argparse.SUPPRESS)
    parser.add_argument('--serial', type=_integer, default=CONSOLE_SERIAL,
                        help='numéro de série du corps (défaut 0x{:08x}, propre au simulateur ; la console '
                             'garde une mémoire par numéro de série)'.format(CONSOLE_SERIAL))
    parser.add_argument('--battery', type=float, default=0.8, help='charge de la batterie, de 0 à 1 (défaut 0,8)')
    parser.add_argument('--charge-duration', type=float, default=1800.0,
                        help='durée de charge sur le chargeur, en secondes (défaut 1800)')
    parser.add_argument('--off-charger', action='store_true', help='démarrer posé sur la table, hors du chargeur')
    parser.add_argument('--cubes', type=int, default=3, choices=range(0, 4), help='nombre de cubes (défaut 3)')
    parser.add_argument('--cube-slots', type=int, default=3, choices=(1, 2, 3),
                        help='capacité simultanée (défaut 3 ; réduire pour simuler un défaut)')
    parser.add_argument('--markers', default=None,
                        help='bibliothèque de marqueurs (catalogue JSON de Cozmonaute ou markers.npz de PyCozmo)')
    parser.add_argument('--quiet', action='store_true', help='ne pas afficher l’état toutes les 5 s')
    return parser.parse_args(argv)


def describe(sim):
    snap = sim.snapshot()
    r = snap['robot']
    where = 'sur le chargeur' if snap['on_charger'] else 'x {:.0f} mm, y {:.0f} mm'.format(r['x'], r['y'])
    link = 'client connecté' if snap['connected'] else 'en attente d’un client'
    return '{} ; {} ; cap {:.0f}° ; tête {:.0f}° ; batterie {} V{}'.format(
        link, where, math.degrees(r['heading']), math.degrees(r['head_rad']), '{:.2f}'.format(r['voltage']).replace('.', ','),
        ' (en charge)' if snap['charging'] else '')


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
        print('Impossible d’écouter sur {}:{} : {}'.format(args.host, args.port, exc), file=sys.stderr)
        return 1
    print('Cozmo simulé à l’écoute sur {}:{} (série 0x{:08x}).'.format(args.host, args.port, args.serial))
    print('Dans la console : connecter le robot à l’adresse {}.'.format(args.host))
    if not sim.markers_available:
        print('Aucune bibliothèque de marqueurs : les cubes sont dessinés sans symbole.')
    print('Ctrl-C pour arrêter.')
    done = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: done.set())
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    while not done.wait(5.0):
        if not args.quiet:
            print(describe(sim), flush=True)
    sim.stop()
    print('Simulateur arrêté.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
