#!/usr/bin/env python3
"""Essais du modem sans téléphone : un faux Magis (modem retournable, lecteur, carte) parle au vrai modem.py
par AudioSocket, à travers une ligne simulée.

  essais_modem.py                                                toute la série, en parallèle (environ 90 s)
  essais_modem.py CAS ALLER_RETOUR_MS ÉCHO PERTES [sourd=N] [friture=P] [sans] [brut]
CAS : bonjour, lit, ecrit. sourd=N : le Minitel ignore les N premiers ordres de retournement.

friture=P : une trame sur 1/P arrive au Minitel avec 4 ms de bruit, sans couper la porteuse.
sans : sans retournement. brut : sans correction d'erreurs.
"""
import array
import asyncio
import collections
import os
import random
import signal
import socket
import subprocess
import sys
import tempfile
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [ICI, os.path.dirname(ICI)]
import pce                                                      # noqa: E402
import v23                                                      # noqa: E402
import essais_ecriture as EE                                    # noqa: E402
import lecam as L                                               # noqa: E402
from essais import Carte                                        # noqa: E402

SERIE = ["bonjour 100 0.1 0", "lit 100 0.1 0", "ecrit 100 0.1 0", "ecrit 240 0.3 0", "lit 240 0.1 0 sourd=1",
         "bonjour 100 0.1 0 sourd=9", "ecrit 240 0.2 0.001 friture=0.01", "bonjour 100 0.1 0 sans"]
TRAME, VIDE, t0 = 160, bytes(320), time.monotonic()


def note(*a):
    print(f"{time.monotonic() - t0:7.2f}", *a, flush=True)


class FauxModem:
    """Le modem du Minitel, STUM 1B. Maître : émet à 75. Trames de 20 ms coupées en deux pour les durées."""

    def __init__(self, sourd):
        self.m, self.sourd = v23.Modem(), sourd
        self.etat, self.t, self.d, self.perte, self.vu = "attend1300", 0, 0, 0, 0
        self.pce = pce.Recepteur(self.write)
        self.recu, self.deja, self.prot, self.faits, self.intempestifs = asyncio.Queue(), False, b"", 0, 0

    def passe(self, e):
        self.etat, self.d, self.vu = e, self.t, 0

    def write(self, d):
        self.m.ecrit(d)

    def close(self):
        pass

    def tic(self, pcm):
        for k in (0, 160):
            self.t += 10
            self.pas(pcm[k:k + 160])
        return self.m.son(TRAME) if self.etat in ("maitre", "esclave", "vers_esclave", "vers_maitre", "t4") else VIDE

    def pas(self, p):
        a, b, c, d, tout = v23.niveaux(p, 390, 450, 1300, 2100)
        bas, haut = max(a, b), max(c, d)
        bas, haut = bas > 150 and bas > haut * .7, haut > 150 and haut > bas * .7
        e = self.etat
        if e == "attend1300":
            self.vu = self.vu + 10 if tout > 100 and c > .9 * tout else 0
            if self.vu >= 300:
                self.m.regle(0); self.passe("maitre"); self.write(b"\x13S")
        elif e == "maitre":
            self.perte = 0 if haut else self.perte + 10
            if self.perte > 440:
                return self.coupe("perte du 1200 bauds")
            self.recoit(self.m.recoit(p))
        elif e == "esclave":
            self.perte = 0 if bas else self.perte + 10
            if self.perte >= 20:
                self.m.regle(0); self.passe("vers_maitre")
        elif e == "vers_esclave":                               # émet 1300, cherche 390 pendant 440 ms
            self.vu = self.vu + 10 if bas else 0
            if self.vu >= 40:
                self.passe("esclave"); self.perte = 0; self.deja = True; self.faits += 1; self.write(b"\x13Q")
            elif self.t - self.d > 440:
                self.coupe("pas de 390 Hz après retournement")
        elif e == "vers_maitre":
            self.vu = self.vu + 10 if haut else 0; self.m.recoit(p)
            if self.vu >= 40:
                self.passe("t4")
            elif self.t - self.d > 220:
                self.intempestifs += 1; self.vers_esclave()
        elif e == "t4":
            self.recoit(self.m.recoit(p))
            if self.t - self.d >= 90:
                self.etat, self.perte = "maitre", 0; self.write(b"\x13Q")

    def vers_esclave(self):
        self.pce.debut(); self.m.vide(); self.m.regle(1); self.passe("vers_esclave")

    def coupe(self, pourquoi):
        note("LE MINITEL COUPE :", pourquoi); self.passe("coupe"); self.recu.put_nowait(b"")

    def recoit(self, d):
        o = b""
        if self.pce.actif:
            self.pce.horloge(10)
            d = self.pce.recoit(d)
        else:                                                   # SUB pour chaque caractère de parité fausse
            for c in d:
                if c != v23.pair(c):
                    self.write(b"\x1a")
        for c in d:
            self.prot += bytes((c & 127,))
            if self.prot == pce.MARCHE:
                self.prot = b""; self.pce.actif = True; self.pce.debut(); self.write(pce.ACCORD + b"\x44")
                continue
            if self.prot == b"\x1b\x39\x6c":
                self.prot = b""; self.sourd -= 1
                if self.sourd < 0:
                    self.vers_esclave(); break
            elif not b"\x1b\x39\x6c".startswith(self.prot) and not pce.MARCHE.startswith(self.prot):
                o += self.prot; self.prot = b""
        if o:
            self.recu.put_nowait(o)

    async def read(self, n):
        """Regroupe jusqu'à 60 ms de silence : le faux lecteur veut des messages entiers."""
        d = await self.recu.get()
        while d:
            try:
                d += await asyncio.wait_for(self.recu.get(), .06)
            except asyncio.TimeoutError:
                break
        return d


def frit(o):
    k = random.randrange(256)
    return o[:k & ~1] + array.array("h", (random.randrange(-3000, 3000) for _ in range(32))).tobytes() + o[(k & ~1) + 64:]


async def ligne(mg, r, w, rtt, echo, pertes, friture):
    """Joue Asterisk et le réseau : une trame de 20 ms dans chaque sens."""
    n, recu = rtt // 40 + 1, collections.deque()

    async def lit():
        reste = b""
        while True:
            t = await r.readexactly(3)
            reste += await r.readexactly(int.from_bytes(t[1:], "big"))
            while len(reste) >= 320:
                recu.append(reste[:320]); reste = reste[320:]
    x = asyncio.create_task(lit())
    vers, de, ech = (collections.deque([VIDE] * k) for k in (n, n, 2 * n))
    w.write(b"\x01\x00\x10" + os.urandom(16))
    d, i = time.monotonic(), 0
    try:
        while True:
            s = array.array("h", (int(v * .35) for v in array.array("h", mg.tic(vers.popleft())))).tobytes()
            de.append(VIDE if random.random() < pertes else s)
            mel = array.array("h", (max(-32768, min(32767, int(u + echo * v + random.gauss(0, 25))))
                                    for u, v in zip(array.array("h", de.popleft()), array.array("h", ech.popleft())))).tobytes()
            w.write(b"\x10\x01\x40" + mel)
            o = recu.popleft() if recu else VIDE
            ech.append(o)
            vers.append(VIDE if random.random() < pertes else frit(o) if random.random() < friture else o)
            i += 1
            if w.is_closing() or x.done():
                break
            await asyncio.sleep(max(0, d + i * .02 - time.monotonic()))
    except OSError:
        pass                                                    # le modem a raccroché
    finally:
        x.cancel()


async def lecteur(mg, sortie, verrou):
    """Le lecteur : demande le premier retournement, puis se retourne de lui-même avant chaque réponse."""
    refus = False

    async def attend(e, delai):
        for _ in range(int(delai * 100)):
            if mg.etat == e:
                return True
            await asyncio.sleep(.01)
        return False
    while True:
        await verrou.wait(); verrou.clear()
        while sortie:
            d = sortie.popleft().lstrip(b"\r")
            if not d.startswith(b"\x1f\x3c") or d.startswith(L.REPETER) or refus:
                mg.write(d); continue
            if mg.deja:
                mg.vers_esclave(); await attend("esclave", 1)
            else:
                mg.write(b"\x13\x4c"); refus = not await attend("esclave", 5)
            await asyncio.sleep(.03); mg.write(d)
            if not refus:
                mg.write(b"\x13\x4d"); await asyncio.sleep(.05); await attend("maitre", 5)


async def un(cas, rtt, echo, pertes, port, sourd, friture):
    mg, sortie, verrou = FauxModem(sourd), collections.deque(), asyncio.Event()

    def key(w, d):
        if d != L.RETOURNEMENT:
            sortie.append(d); verrou.set()
    EE.key = key
    fiches = [("ALPHA", "0261910000"), ("BETA (I)", "0261910001"), ("GAMMA", "3615"), ("DELTA", "12"), ("EPSILON", "0199000002")]
    m = EE.Magis(0, Carte(EE.image(fiches), code="0000"), 0)
    m.puce.traine, m.r, m.w = False, mg, mg
    taches = [asyncio.create_task(x) for x in (ligne(mg, *await asyncio.open_connection("127.0.0.1", port), rtt, echo, pertes, friture),
                                               lecteur(mg, sortie, verrou), m.tourne())]
    await m.attend(b"\x1fOA"); await asyncio.sleep(1); t = time.monotonic()
    if cas == "bonjour":
        await m.tape(b"3"); await m.attend(b"Programme execute", delai=80)
    else:
        await m.tape(b"1"); await m.attend(b"E Ecrire", delai=90); note(f"5 fiches lues en {time.monotonic() - t:.1f} s")
    if cas == "ecrit":
        await m.attend(b"menu"); await m.tape(b"a"); await m.attend(b"Nom"); await m.tape(b"Z", b"o", b"e", EE.ENVOI)
        await m.attend(b"Numero :"); await m.tape(b"1", b"2", EE.ENVOI); await m.attend(b"Ajoutee"); await m.tape(b"E")
        await m.attend(b"Code :"); await m.tape(EE.ENVOI); t = time.monotonic(); await m.attend(b"ecrite et verifiee", delai=90)
        assert m.puce.fichiers[0x6F11] == EE.image(fiches + [("Zoe", "12")]) and len(m.puce.presentations) == 1
    note(f"OK {cas} en {time.monotonic() - t:.1f} s, {mg.faits} retournements, {mg.intempestifs} intempestifs, {mg.pce.demandes} blocs redemandés")
    for x in taches:
        x.cancel()


def libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def seul(a):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    options = dict(x.split("=") for x in a[4:] if "=" in x)
    a1, a2 = libre(), libre()
    with tempfile.TemporaryDirectory() as d:
        p = [subprocess.Popen([sys.executable, "-B", os.path.join(ICI, "../serveur.py"), "--port", str(a1), "--donnees", d], stdout=subprocess.DEVNULL),
             subprocess.Popen([sys.executable, "-B", os.path.join(ICI, "modem.py"), "--port", str(a2), "--service", str(a1)]
                              + ["--sans-retournement"] * ("sans" in a) + ["--sans-correction"] * ("brut" in a))]
        try:
            time.sleep(1.5)
            asyncio.run(un(a[0], int(a[1]), float(a[2]), float(a[3]), a2, int(options.get("sourd", 0)), float(options.get("friture", 0))))
        finally:
            for x in p:
                x.terminate()
            for x in p:
                x.wait()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        seul(sys.argv[1:])
        sys.exit()
    p = [(s, subprocess.Popen([sys.executable, "-B", __file__, *s.split()], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for s in SERIE]
    rates = 0
    for s, x in p:
        o = x.communicate()[0].strip().split("\n")
        bon = x.returncode == 0 and any(" OK " in y for y in o)
        rates += not bon
        print("ok   " if bon else "RATÉ ", s, "|", next((y.strip() for y in o if " OK " in y), "\n".join(o[-12:])))
    sys.exit(rates)
