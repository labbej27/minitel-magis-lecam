#!/usr/bin/env python3
"""Serveur WebSocket du LECAM : lit et écrit le répertoire d'une carte Magis.

    python3 serveur.py [--port 8191] [--donnees DOSSIER]

DOSSIER reçoit journal.log et copies/ ; par défaut, celui de ce fichier.
"""
import argparse
import asyncio
import base64
import collections
import datetime
import hashlib
import pathlib
import time

import carte
import editeur
import lecam
from editeur import texte

COPIES = pathlib.Path(__file__).with_name("copies")
JOURNAL = pathlib.Path(__file__).with_name("journal.log")
JOURNAL_MAX = 5_000_000             # au-delà, le journal devient journal.log.1
PAGE = (b"\x0c\x1fBAREPERTOIRE DE LA CARTE MAGIS"
        b"\x1fDAInserez la carte, puis tapez :"
        b"\x1fFA1  Lire et modifier le repertoire"
        b"\x1fGA2  Lire et modifier le 2e repertoire"
        b"\x1fHA3  Essai du lecteur (BONJOUR)"
        b"\x1fIA4  Annuler la derniere ecriture"
        b"\x1fKASommaire : ")
PAGE_75 = (b"retour a l'accueil"
           b"\x1fMALa ligne est lente : comptez deux a cinq"
           b"\x1fNAminutes. Rien n'est ecrit sans le code.\x1fOA")
PAGE_1200 = (b"raccrocher"            # appel reçu par modem/modem.py
             b"\x1fMAModem retourne : reponses a 1200 bauds."
             b"\x1fNARien n'est ecrit sans le code.\x1fOA")
PAR_PAGE = 16
LENT = False


class Fini(Exception):
    pass


class Ligne:
    def __init__(self, reader, writer):
        self.r, self.w, self.recu, self.debut = reader, writer, bytearray(), time.monotonic()
        self.retournement, self.dernier, self.crc = False, 0, False
        self.secret = self.crc_serveur = self.rapide = self.modem = False
        self.heures = collections.deque(maxlen=20)      # arrivée des derniers octets, pour mesurer le débit
        self.paires = set()                 # copies faites pendant cet appel

    def note(self, texte):
        ligne = f"{time.strftime('%d/%m %H:%M:%S')} {time.monotonic() - self.debut:7.2f}  {texte}"
        print(ligne, flush=True)
        with JOURNAL.open("a") as f:
            f.write(ligne + "\n")

    def trame(self, opcode, data):
        n = len(data)
        assert n < 65536
        self.w.write(bytes((0x80 | opcode,)) + (bytes((n,)) if n < 126 else b"\x7e" + n.to_bytes(2, "big")) + data)

    def envoie(self, data, quoi, secret=False):
        """secret : le code de la carte ne doit jamais entrer dans le journal."""
        self.note(f"-> {quoi} : " + ("(masqué)" if secret or self.secret else data.hex(" ")))
        self.trame(2, data)

    async def poignee(self):
        entete = (await asyncio.wait_for(self.r.readuntil(b"\r\n\r\n"), 5)).decode("latin1")
        self.modem = entete.startswith("GET /modem ")
        cle = next(l.split(":", 1)[1].strip() for l in entete.split("\r\n") if l.lower().startswith("sec-websocket-key"))
        ok = base64.b64encode(hashlib.sha1((cle + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.w.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {ok}\r\n\r\n").encode())

    async def ecoute(self):
        """Tâche de fond : range tout ce qui vient du Minitel dans self.recu."""
        while True:
            a, b = await self.r.readexactly(2)
            n = b & 127
            if n > 125:
                n = int.from_bytes(await self.r.readexactly(2 if n == 126 else 8), "big")
            masque = await self.r.readexactly(4) if b & 128 else bytes(4)
            data = bytes(c ^ masque[i & 3] for i, c in enumerate(await self.r.readexactly(n)))
            if a & 15 == 8:
                return
            if a & 15 == 9:
                self.trame(10, data)
            elif a & 15 < 3:
                data = bytes(c & 127 for c in data)
                self.note("<- (masqué)" if self.secret else f"<- {data.hex(' ')}   {''.join(chr(c) if 32 <= c < 127 else '.' for c in data)}")
                # MiniPavi retire le CR qui termine un message : il reste une trame vide.
                self.recu += data or b"\r"
                self.dernier = time.monotonic()
                self.heures.extend([self.dernier] * max(1, len(data)))
                self.retournement |= lecam.RETOURNEMENT in self.recu

    async def attend(self, test, delai):
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            if (r := test(self.recu)) is not None:
                return r
            if self.tache.done():
                raise Fini
            await asyncio.sleep(0.02)
        return None

    async def calme(self):
        """Jette la fin d'une réponse du lecteur, qui passerait sinon pour des touches."""
        debut = time.monotonic()
        await asyncio.sleep(0.3)
        while time.monotonic() - max(self.dernier, debut) < 1.2 and time.monotonic() - debut < 20:
            if self.tache.done():
                raise Fini
            await asyncio.sleep(0.05)
        self.recu.clear()

    async def touche(self, delai=170):
        """Prochaine touche : ("c", caractère) ou ("f", lettre de la touche de fonction)."""
        async def octet(d):
            o = await self.attend(lambda r: r.pop(0) if r else None, d)
            if o is None:
                raise Fini
            return o
        while True:
            o = await octet(delai)
            try:
                if o == 0x13:
                    return "f", chr(await octet(3))
                if o == 0x1F:                       # message du lecteur en retard
                    await self.calme()
                elif o in (0x19, 0x1B):               # accent ou séquence : on ignore l'octet suivant
                    await octet(3)
                elif 0x20 <= o < 0x7F:
                    return "c", chr(o)
            except Fini:
                if self.tache.done():
                    raise

    async def serie(self, consignes, quoi):
        """Réponse en plusieurs blocs. Rend les éléments, ou None ; seule une lecture passe par ici."""
        bons, vains = {}, 0                 # blocs justes déjà reçus, à leur rang
        self.recu.clear()
        self.envoie(lecam.message(consignes, None, self.crc_serveur), quoi)
        def test(recu):
            i = recu.find(lecam.REPETER)
            if i >= 0 and len(recu) > i + 3:
                return recu[i + 3]
            if lecam.FIN_LECTEUR + b"\r" in recu or len(recu) > 8 and time.monotonic() - self.dernier > 2:
                return bytes(recu)
        while True:
            m = await self.attend(test, 12)
            self.recu.clear()
            if m is None:
                break
            if isinstance(m, int):
                vains += 1
                if vains == 4:
                    break
                self.note(f"   le lecteur redemande le bloc {m & 15}")
                self.envoie(lecam.message(consignes, m, self.crc_serveur), quoi + " (répété)")
                continue
            avant = len(bons)
            bons = lecam.lit_blocs(m) | bons
            vains = 0 if len(bons) > avant else vains + 1
            bloc = next(n for n in range(17) if n not in bons)
            # Le dernier bloc est un en-tête sans données, ou un compte rendu d'erreur.
            if bloc and bloc == len(bons) and (bons[bloc - 1][-1][0] != 0x78 or len(bons[bloc - 1][-1][1]) == carte.ENTETE):
                self.crc = True
                return [e for n in range(bloc) for e in bons[n]]
            if bloc > 14 or vains == 4:
                break
            self.envoie(lecam.redemande(bloc), f"bloc {bloc} abîmé ou absent, redemandé")
        # Une réponse encore en route passerait pour celle de la lecture suivante.
        await self.calme()
        self.note("   lecture en série abandonnée")
        return None

    async def transaction(self, consignes, quoi, delai, unique=False):
        """unique : consigne à ne jamais exécuter deux fois et à cacher (présentation du code).

        Redemander une réponse abîmée ne réexécute rien. Le message lui-même n'est renvoyé que
        si le lecteur redemande le bloc, donc avant de l'avoir exécuté."""
        def message(repete=None):
            return lecam.message(consignes, repete, self.crc_serveur)
        def test(recu):
            """Bloc redemandé (entier) ou message complet (octets), même mal terminé."""
            i = recu.find(lecam.REPETER)
            if i >= 0 and len(recu) > i + 3 and not unique:
                return recu[i + 3]
            m = bytes(recu).lstrip(b"\r")
            m = m[m.find(lecam.RETOURNEMENT) + 2:] if lecam.RETOURNEMENT in m else m
            fini = lecam.FIN_LECTEUR in m or b"\r" in m or time.monotonic() - self.dernier > 2.5
            if unique and fini and m.rstrip(b"\r")[:-1] == lecam.REPETER:
                return m[3]                         # la demande et rien d'autre
            return m.rstrip(b"\r") if len(m) >= 8 and fini else None
        copies = []
        self.recu.clear()
        self.envoie(message(), quoi, unique)
        for _ in range(9):
            m = await self.attend(test, delai)
            self.recu.clear()
            if m is None:
                return None
            if isinstance(m, int):
                self.note(f"   le lecteur redemande le bloc {m & 15}")
                self.envoie(message(m), quoi + " (répété)", unique)
                continue
            if isinstance(r := lecam.lit_reponse(m, self.crc), list):
                self.crc |= bool(m[m.find(lecam.DEBUT) + 2] & 2)
                return r
            copies.append(m)
            if r := lecam.recoupe(copies):
                self.note(f"   reconstitué avec {len(copies)} copies")
                self.crc = True
                return r
            if len(copies) == 8:
                return None
            self.envoie(lecam.REDEMANDE, f"copie {len(copies)} abîmée, redemandée")
        return None


def acquitte(recu):
    """ESC 2/3 3/9, en acceptant un octet abîmé par la ligne."""
    for i in range(len(recu) - 2):
        if sum(a == b for a, b in zip(recu[i:i + 3], lecam.ACQUITTEMENT)) >= 2:
            return True


async def ouvre(ligne):
    """Session avec le lecteur ; rend True si une carte a répondu."""
    ligne.recu.clear()
    ligne.retournement = False
    ligne.envoie(lecam.CONNEXION, "demande de connexion")
    if not await ligne.attend(acquitte, 6):
        # On continue : l'acquittement peut ne pas atteindre le serveur (STUCAM p. 64).
        ligne.note("   pas d'acquittement")
    r = await ligne.transaction(lecam.mise_en_mode(lecam.GERE_MINITEL | lecam.AVEC_CRC), "mise en mode", 25)
    if r is None:
        raise carte.Refus("Le lecteur ne repond pas.")
    # 20 octets en 2,7 s à 75 bauds, en 0,17 s si le modem du Minitel s'est retourné.
    ligne.rapide = not LENT and len(ligne.heures) == 20 and ligne.heures[-1] - ligne.heures[0] < 1
    ligne.crc_serveur = ligne.rapide        # un ordre abîmé est redemandé par le lecteur, au lieu d'être exécuté
    ligne.note("   réponses à " + ("1200" if ligne.rapide else "75") + " bauds")
    for e in r:
        ligne.note("   " + lecam.explique(*e))
    await asyncio.sleep(0.4 if ligne.rapide else 1.5)       # le lecteur remet ses aiguillages en place
    return any(g == 0x76 for g, _ in r)


def lecteur(ligne):
    async def executer(programme, quoi, unique=False):
        r = await ligne.transaction(lecam.charge(0, programme) + lecam.execute(0), quoi, 25, unique)
        for e in r or []:
            ligne.note("   " + lecam.explique(*e))
        return r

    async def serie(programme, quoi):
        r = await ligne.serie(lecam.charge(0, programme) + lecam.execute(0), quoi)
        for e in r or []:
            ligne.note("   " + lecam.explique(*e))
        return r
    return carte.Carte(executer, lambda t: ligne.envoie(b"\x1fUA" + t.encode() + b"\x18", "avancement"), serie if ligne.rapide else None)


async def ouvre_carte(ligne):
    if not await ouvre(ligne):
        raise carte.Refus("Pas de carte dans le lecteur.")
    return lecteur(ligne)


async def second_repertoire(ligne):
    image, n = await (await ouvre_carte(ligne)).adn()
    copie(ligne, "6f3a", image)

    async def ecrire(avant, _, cible):
        return await ecriture_adn(ligne, avant, cible, n)
    await editeur.EditeurAdn(ligne, image, n, ecrire).boucle()


async def repertoire(ligne):
    data, taille = await (await ouvre_carte(ligne)).repertoire()
    copie(ligne, "6f11", data.ljust(taille, b"\xff"))

    async def ecrire(avant, connus, cible):
        return await ecriture_image(ligne, avant, connus, cible)
    await editeur.Editeur(ligne, data, taille, ecrire).boucle()


def ecriture_image(ligne, avant, connus, cible):
    return ecriture(ligne, avant, cible, "", lambda c, *code: c.ecrit_image(avant, connus, cible, *code))


def ecriture_adn(ligne, avant, cible, n):
    return ecriture(ligne, avant, cible, "-6f3a", lambda c, *code: c.ecrit_adn(avant, cible, n, *code))


async def ecriture(ligne, avant, cible, sorte, ecrit):
    """Demande le code et écrit ; False si l'utilisateur renonce. Lève carte.Refus.
    ecrit(carte, code, d_office, pret) fait l'écriture."""
    refuses, message, defaut = set(), "Code de la carte", True
    while True:
        r = await editeur.demande_code(ligne, message, defaut)
        if r is None:
            return False
        code, d_office = r
        if code in refuses:
            message = "Ce code vient d'etre refuse. Un autre :"
            continue
        ligne.envoie(b"".join(editeur.ligne_de(i) for i in range(19, 24)), "zone effacée")

        def pret():
            # Les deux images vont ensemble : le choix 4 y reconnaît la carte, même à moitié écrite.
            nom = nom_copie()
            copie(ligne, "avant" + sorte, avant, nom)
            copie(ligne, "apres" + sorte, cible, nom)
            ligne.paires.add(nom)
        ligne.crc_serveur = True
        try:
            await ecrit(await ouvre_carte(ligne), code, d_office, pret)
            ligne.note("   ÉCRITURE VÉRIFIÉE")
            return True
        except carte.CodeRefuse as e:
            ligne.note(f"   code refusé, reste {e.reste}")
            if e.reste < 2:
                raise carte.Refus(f"Code refuse, reste {e.reste} essai : j'arrete.") from None
            refuses.add(code)
            message, defaut = f"Code {code} refuse, reste {e.reste} essais." if d_office else f"Code refuse, reste {e.reste} essais.", False
        except carte.CodeADemander as e:
            message, defaut = str(e), False
        finally:
            ligne.crc_serveur = ligne.rapide
            await ligne.calme()


def nom_copie():
    """Date et microsecondes : deux appels simultanés ne doivent pas écraser leurs copies."""
    while True:
        nom = f"{datetime.datetime.now():%Y%m%d-%H%M%S-%f}"
        if not any(COPIES.glob(nom + "-*")):
            return nom


def paires(sorte, taille):
    """[(nom, avant, après)] des écritures passées, la dernière d'abord."""
    r = []
    for p in sorted(COPIES.glob(f"*-avant{sorte}.bin"), reverse=True):
        q = p.with_name(p.name.replace("avant", "apres"))
        if q.exists() and p.stat().st_size == q.stat().st_size == taille:
            r.append((p.name.split("-avant")[0], p.read_bytes(), q.read_bytes()))
    return r


INCONNUE = "Pas d'ecriture connue sur cette carte."


async def annule(ligne):
    """Remet la carte comme avant la dernière écriture. La carte est reconnue octet par octet :
    chacun doit valoir l'image d'avant ou celle d'après. Une carte vide ne prouve rien : elle
    n'est acceptée que si l'écriture date de cet appel."""
    ligne.envoie(b"\x0c" + editeur.en(8, 1, "Annuler la derniere ecriture :") + editeur.en(10, 1, "1  du repertoire")
                 + editeur.en(11, 1, "2  du 2e repertoire") + editeur.en(13, 1, "Sommaire : menu"), "question")
    t = None
    while t not in (("c", "1"), ("c", "2")):
        t = await ligne.touche()
        if t[0] == "f" and t[1] in (editeur.SOMMAIRE, editeur.RETOUR, editeur.ANNULATION):
            raise editeur.Quitte
    ligne.envoie(b"\x1fUALecture en cours...\x18", "avancement")
    if t[1] == "1":
        actuel, avant, connus = await _trouve_image(ligne)
        titre, fiches = "CONTENU A REMETTRE", carte.decode_repertoire(avant)
        ecrit = lambda: ecriture_image(ligne, actuel, connus, avant)
    else:
        actuel, avant, n = await _trouve_adn(ligne)
        titre, fiches = "FICHES A REMETTRE", []
        a, b = carte.tranches(actuel, n), carte.tranches(avant, n)
        for r in a:
            if a[r] != b[r]:
                f = carte.FicheAdn(r, b[r])
                fiches.append((f.nom or "(vide)", f.numero, f"no {r}"))
        ecrit = lambda: ecriture_adn(ligne, actuel, avant, n)
    await montre(ligne, titre, fiches, b"Suite Retour : pages   Sommaire : fin")
    ligne.envoie(b"\x0c", "page")
    if not await editeur.confirme(ligne, 10, "Remettre ce contenu sur la carte ?") or not await ecrit():
        raise carte.Refus("Rien n'a ete ecrit.")
    raise carte.Refus("Carte remise comme avant, verifiee.")


async def _trouve_image(ligne):
    c = await ouvre_carte(ligne)
    taille = await c.ouvre_repertoire()
    lu, possibles = b"", paires("", taille)
    while possibles and len(lu) < max(carte.fin_utile(x) for p in possibles for x in p[1:]):
        c.avance(f"Lecture : {len(lu)} octets")
        lu += await c.relit(len(lu), taille)
        possibles = [p for p in possibles if all(o in (a, b) for o, a, b in zip(lu, *p[1:]))]
    if not carte.fin_utile(lu):
        possibles = [p for p in possibles if p[0] in ligne.paires]
    if not possibles:
        raise carte.Refus(INCONNUE)
    actuel = lu.ljust(taille, b"\xff")
    # Une remise interrompue laisse une paire dont l'« avant » est la carte abîmée : on la saute.
    avant = next((a for _, a, _ in possibles if a != actuel and carte.fiches(a) is not None), None)
    if avant is None:
        raise carte.Refus("La carte est deja comme avant.")
    return actuel, avant, len(lu)


async def _trouve_adn(ligne):
    """Relit les fiches changées par chaque écriture passée, et deux autres pour reconnaître la carte."""
    c = await ouvre_carte(ligne)
    nombre, n = await c.ouvre_adn()
    lues, deja = {}, False
    for nom, avant, apres in paires("-6f3a", nombre * n)[:20]:
        a, b = carte.tranches(avant, n), carte.tranches(apres, n)
        changees = [r for r in a if a[r] != b[r]]
        temoins = [r for r in a if a[r] == b[r] and carte.fin_utile(a[r])][:2]
        for r in temoins + changees:
            if r not in lues:
                c.avance(f"Lecture : fiche {r}")
                lues[r] = await c.relit_fiche(r, n)
            if not all(o in (x, y) for o, x, y in zip(lues[r], a[r], b[r])):
                break
        else:
            if not any(carte.fin_utile(lues[r]) for r in temoins + changees) and nom not in ligne.paires:
                continue
            if all(lues[r] == a[r] for r in changees):
                deja = True
                continue
            if any(carte.fin_utile(a[r]) and not carte.FicheAdn(r, a[r]).lisible for r in changees):
                continue                        # « avant » d'une remise interrompue
            actuel = b"".join(lues[r] if r in changees else a[r] for r in a)
            return actuel, avant, n
    raise carte.Refus("La carte est deja comme avant." if deja else INCONNUE)


def copie(ligne, fichier, data, nom=None):
    COPIES.mkdir(mode=0o700, exist_ok=True)
    p = COPIES / f"{nom or nom_copie()}-{fichier}.bin"
    p.write_bytes(data)
    p.chmod(0o600)
    ligne.note(f"   copie : {p.name}, {len(data)} octets")


def page_fiches(titre, fiches, page, bas):
    pages = max(1, -(-len(fiches) // PAR_PAGE))
    p = b"\x0c\x1fBA" + f"{titre} : {len(fiches)} fiche(s)   {page + 1}/{pages}".encode()
    for i, (nom, numero, service) in enumerate(fiches[page * PAR_PAGE:][:PAR_PAGE]):
        p += bytes((0x1f, 0x44 + i, 0x41)) + texte(nom[:18]) + bytes((0x1f, 0x44 + i, 0x41 + 19)) + texte((numero + " " + service)[:21])
    return p + b"\x1fUA" + bas + b"\x1fVA"


async def montre(ligne, titre, fiches, bas=b"Suite Retour : pages   Sommaire : menu"):
    page, pages = 0, max(1, -(-len(fiches) // PAR_PAGE))
    while True:
        ligne.recu.clear()
        ligne.envoie(page_fiches(titre, fiches, page, bas), "fiches")
        t = await ligne.attend(lambda r: next((c for c in (b"\x13F", b"\x13H", b"\x13B") if c in r), None), 170)
        if t is None or t == b"\x13F":
            return
        page = min(max(page + (1 if t == b"\x13H" else -1), 0), pages - 1)


async def essai(ligne):
    await ouvre(ligne)
    # Sans SEND ni erreur, le lecteur ne répond que par CR (STUCAM p. 115) : le programme se signale.
    r = await ligne.transaction(lecam.charge(0, lecam.LONG[:-1] + lecam.VU + lecam.STOP) + lecam.execute(0), "programme", 25)
    for e in r or []:
        ligne.note("   " + lecam.explique(*e))
    if not r:
        return "Programme : pas de reponse."
    return "Programme execute." if (0x78, b"OK") in r else lecam.explique(*r[0])


async def service(ligne):
    message = ""
    while True:
        ligne.recu.clear()
        ligne.envoie(PAGE + (PAGE_1200 if ligne.modem else PAGE_75) + (b"\x1fPA" + texte(message[:40]) if message else b""), "page")
        message = ""
        genre, choix = await ligne.touche()
        if (genre, choix) == ("f", editeur.SOMMAIRE):
            return
        if genre != "c" or choix not in "1234":
            continue
        ligne.note(f"=== choix {choix}")
        ligne.envoie(b"\x1fPA\x18\x1fUALecture en cours...\x18", "avancement")
        try:
            message = await {"1": repertoire, "2": second_repertoire, "3": essai, "4": annule}[choix](ligne) or ""
        except editeur.Quitte:
            message = "Abandonne."
        except carte.Interrompue as e:
            message = "Interrompue ! Refaites le choix 4."
            ligne.note(f"   ÉCRITURE INTERROMPUE : {e}")
        except carte.Refus as e:
            message = str(e)
        if message:
            ligne.note("   " + message)
            await ligne.calme()


async def client(reader, writer):
    ligne = Ligne(reader, writer)
    try:
        await ligne.poignee()
        if JOURNAL.exists() and JOURNAL.stat().st_size > JOURNAL_MAX:
            JOURNAL.replace(JOURNAL.with_name("journal.log.1"))
        ligne.note("##### connexion")
        ligne.tache = asyncio.create_task(ligne.ecoute())
        await asyncio.sleep(0.5)            # sinon MiniPavi avale la page avec l'en-tête de connexion
        try:
            await service(ligne)
        except Fini:
            pass
        ligne.trame(8, b"\x03\xe8")
        await writer.drain()
    except (Fini, OSError, asyncio.IncompleteReadError, asyncio.TimeoutError, StopIteration):
        pass
    finally:
        ligne.note("##### fin")
        if hasattr(ligne, "tache"):
            ligne.tache.cancel()
        writer.close()


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8191)
    p.add_argument("--donnees", type=pathlib.Path)
    p.add_argument("--lent", action="store_true", help="un bloc par réponse, même si la ligne est rapide")
    options = p.parse_args()
    port = options.port
    global LENT
    LENT = options.lent
    if options.donnees:
        global COPIES, JOURNAL
        COPIES, JOURNAL = options.donnees / "copies", options.donnees / "journal.log"
    async with await asyncio.start_server(client, "127.0.0.1", port) as s:
        print(f"en attente sur 127.0.0.1:{port}", flush=True)
        await s.serve_forever()

if __name__ == "__main__":
    asyncio.run(main())
