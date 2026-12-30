#!/usr/bin/env python3
"""Modem du service LECAM : Asterisk lui passe un appel par AudioSocket, il le relie à ../serveur.py.

  modem.py [--port 8192] [--service 8191] [--sans-retournement] [--sans-correction] [--sons DOSSIER]
"""
import argparse
import asyncio
import collections
import os
import signal
import time

from liaison import relie
from pont import Pont

FIN, SON, OCTETS = 0x00, 0x10, 320              # types de messages AudioSocket ; octets par trame de 20 ms
AVANCE, TROP = 3, 9                             # trames gardées d'avance contre la gigue, et maximum
APPELS = 4                                      # appels simultanés


def note(*a):
    print(*a, flush=True)


class Appel:
    def __init__(self, r, w, numero, options):
        self.r, self.w, self.o = r, w, options
        self.debut, self.numero = time.monotonic(), numero
        self.file, self.reste, self.coupe = collections.deque(), b"", False
        self.manque = self.saute = self.retard = 0
        self.p = Pont(note=self.dit, retourne=not options.sans_retournement, dbm=options.niveau,
                      correction=not options.sans_correction)
        self.sons = None
        if options.sons:
            nom = os.path.join(options.sons, time.strftime("%Y%m%d-%H%M%S-") + str(numero))
            self.sons = [open(nom + s, "wb") for s in ("-recu.raw", "-emis.raw")]

    def dit(self, *a):
        note(f"appel {self.numero} {time.monotonic() - self.debut:7.2f} ", *a)

    async def ecoute(self):
        """Range le son de l'appelant par trames de 20 ms, jusqu'au raccroché."""
        try:
            while True:
                t = await self.r.readexactly(3)
                d = await self.r.readexactly(int.from_bytes(t[1:], "big"))
                if t[0] == FIN:
                    break
                if t[0] == SON:
                    self.reste += d
                    while len(self.reste) >= OCTETS:
                        self.file.append(self.reste[:OCTETS])
                        self.reste = self.reste[OCTETS:]
        except (asyncio.IncompleteReadError, OSError):
            pass
        self.coupe = True

    async def horloge(self):
        """Une trame émise toutes les 20 ms, même s'il en manque une à la réception : la porteuse ne doit pas s'arrêter."""
        while len(self.file) < AVANCE and not self.coupe:
            await asyncio.sleep(.005)
        t = time.monotonic()
        while not self.coupe and self.p.etat != "fini":
            if len(self.file) > TROP:
                while len(self.file) > AVANCE:
                    self.file.popleft()
                    self.saute += 1
            if self.file:
                recu = self.file.popleft()
            else:
                recu = bytes(OCTETS)
                self.manque += 1
            emis = self.p.tic(recu)
            self.w.write(bytes((SON,)) + OCTETS.to_bytes(2, "big") + emis)
            if self.sons:
                self.sons[0].write(recu)
                self.sons[1].write(emis)
            t += .02
            self.retard = max(self.retard, time.monotonic() - t)
            await asyncio.sleep(max(0, t - time.monotonic()))
        if self.coupe:
            self.dit("l'appelant a raccroché")
            self.p.passe("fini")

    async def dure(self):
        taches = [asyncio.create_task(self.ecoute()), asyncio.create_task(self.horloge())]
        p = self.p
        try:
            while p.etat == "accueil":
                await asyncio.sleep(.05)
            if p.connecte:
                await relie(p, self.o.service)
        except OSError as e:
            self.dit("service injoignable :", e)
        finally:
            for x in taches:
                x.cancel()
            await asyncio.gather(*taches, return_exceptions=True)
            for f in self.sons or ():
                f.close()
            self.dit(f"fin | retournements {p.faits}, ratés {p.rates} | octets à 75 bauds {p.octets75}, à 1200 {p.octets1200}"
                     f" | trames manquantes {self.manque}, sautées {self.saute}, retard {max(0, self.retard) * 1000:.0f} ms | blocs {p.pce.emis}, répétés {p.pce.repetes}" + (f" | délai {p.delai:.0f} ms" if p.delai else ""))
            p.ferme()


async def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--port", type=int, default=8192, help="port AudioSocket, sur 127.0.0.1")
    a.add_argument("--adresse", default="127.0.0.1")
    a.add_argument("--service", type=int, default=8191, help="port du service LECAM")
    a.add_argument("--niveau", type=float, default=-22.0, help="niveau d'émission en dBm0")
    a.add_argument("--sans-retournement", action="store_true", help="reste à 1200/75, pour comparer")
    a.add_argument("--sans-correction", action="store_true", help="n'emploie pas la correction d'erreurs du Minitel")
    a.add_argument("--sons", help="garde le son des appels dans ce dossier ; on peut y retrouver le code de la carte")
    o = a.parse_args()
    actifs, compte = set(), 0

    async def entrant(r, w):
        nonlocal compte
        moi = asyncio.current_task()
        try:
            if len(actifs) >= APPELS:
                return note("appel refusé : trop d'appels à la fois")
            actifs.add(moi)
            try:                                 # si le service est arrêté, Asterisk reprend l'appel tout de suite
                _, s = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", o.service), 1)
                s.close()
            except (OSError, asyncio.TimeoutError):
                return note("appel refusé : le service LECAM ne répond pas")
            compte += 1
            note(f"appel {compte}")
            await Appel(r, w, compte, o).dure()
        except asyncio.CancelledError:
            pass
        finally:
            actifs.discard(moi)
            try:
                w.write(bytes((FIN, 0, 0)))
                w.close()
            except OSError:
                pass

    s = await asyncio.start_server(entrant, o.adresse, o.port)
    note(f"modem prêt sur {o.adresse}:{o.port}")
    fin = asyncio.Event()
    for x in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(x, fin.set)
    await fin.wait()
    s.close()
    for x in list(actifs):
        x.cancel()
    await asyncio.gather(*actifs, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
