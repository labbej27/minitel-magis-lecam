"""Écrans du répertoire : liste, saisie, écriture sur la carte. La rangée 24 est laissée au lecteur."""
import carte

ENVOI, RETOUR, ANNULATION, SOMMAIRE, CORRECTION, SUITE = "\x41\x42\x45\x46\x47\x48"
PAR_PAGE = 15
NOM_MAX, NUMERO_MAX = 18, 16
CHIFFRES = "0123456789"
ECRITURE_NOM = "".join(map(chr, range(0x20, 0x7F)))


def texte(t):
    """Texte venu de la carte : seulement des caractères affichables sans séquence."""
    return "".join(c if " " <= c <= "~" else "?" for c in t).encode()


def en(rangee, colonne, t=b""):
    return bytes((0x1F, 0x40 + rangee, 0x40 + colonne)) + (texte(t) if isinstance(t, str) else t)


def ligne_de(rangee, t=""):
    return en(rangee, 1, t[:40]) + b"\x18"


class Quitte(Exception):
    """Sommaire, ou plus personne au clavier."""


async def saisie(ligne, rangee, titre, maxi, permis, valeur="", secret=False):
    """Champ d'une rangée. Rend le texte validé par Envoi, ou None (Annulation ou Retour)."""
    def champ():
        c = len(titre) + 2
        return ligne_de(rangee, titre + " " + valeur + "." * (maxi - len(valeur))) + en(rangee, c + len(valeur)) + b"\x11"
    ligne.recu.clear()
    ligne.secret = secret
    try:
        ligne.envoie(champ(), "saisie")
        while True:
            genre, t = await ligne.touche()
            if genre == "c":
                if t in permis and len(valeur) < maxi:
                    valeur += t
                    ligne.envoie(t.encode(), "écho")
            elif t == ENVOI:
                return valeur
            elif t == CORRECTION:
                valeur = valeur[:-1]
                ligne.envoie(champ(), "saisie")
            elif t in (ANNULATION, RETOUR):
                return None
            elif t == SOMMAIRE:
                raise Quitte
    finally:
        ligne.secret = False
        ligne.envoie(b"\x14", "curseur")


async def confirme(ligne, rangee, question):
    ligne.recu.clear()
    ligne.envoie(ligne_de(rangee, question) + ligne_de(rangee + 1, "Envoi = oui   Annulation = non"), "question")
    while True:
        genre, t = await ligne.touche()
        if genre == "f" and t == ENVOI:
            return True
        if genre == "f" and t in (ANNULATION, RETOUR, CORRECTION):
            return False
        if genre == "f" and t == SOMMAIRE:
            raise Quitte


async def demande_code(ligne, message, defaut):
    """Rend (code, d_office), ou None. Le code reste visible : la ligne peut abîmer une touche."""
    while True:
        ligne.envoie(ligne_de(19, message) + ligne_de(20, "Envoi seul : code 0000" if defaut else "4 a 8 chiffres, Annulation : abandon")
                     + ligne_de(22) + ligne_de(23, "Le code reste visible pour le verifier."), "code")
        code = await saisie(ligne, 21, "Code :", 8, CHIFFRES, secret=True)
        if code is None:
            return None
        if not code and defaut:
            return "0000", True
        if len(code) < 4:
            continue
        ligne.secret = True
        try:
            if await confirme(ligne, 21, f"Presenter le code {code} ?"):
                return code, False
        finally:
            ligne.secret = False


class Editeur:
    """Répertoire 6F11. EditeurAdn, plus bas, traite 6F3A."""
    titre, nom_max = "REPERTOIRE", NOM_MAX

    def __init__(self, ligne, data, taille, ecrire):
        """data : octets lus ; ecrire(avant, connus, cible) écrit sur la carte et rend un bilan."""
        self.ligne, self.taille, self.ecrire = ligne, taille, ecrire
        self.avant, self.connus = data.ljust(taille, b"\xff"), len(data)
        self.fiches = carte.fiches(self.avant)
        self.modifiable = self.fiches is not None
        if not self.modifiable:
            self.fiches = [carte.Fiche(n, t, brut=b"") for n, t, _ in carte.decode_repertoire(data)]
        self.page, self.message = 0, "" if self.modifiable else "Format inconnu : lecture seule."

    def image(self):
        return b"".join(f.brut for f in self.fiches).ljust(self.taille, b"\xff")

    def place(self):
        return f"{self.taille - sum(len(f.brut) for f in self.fiches)} octets libres"

    def cree(self, nom, numero, f):
        return carte.Fiche(nom, numero, *((f.attribut, f.suite) if f else ()))

    @property
    def modifie(self):
        return self.modifiable and self.image() != self.avant

    def ecran(self):
        pages = max(1, -(-len(self.fiches) // PAR_PAGE))
        self.page = min(max(self.page, 0), pages - 1)
        p = b"\x0c" + en(1, 1, f"{self.titre} : {len(self.fiches)} fiche(s)   {self.page + 1}/{pages}")
        if self.modifiable:
            p += en(2, 1, self.place() + ("   NON ENREGISTRE" if self.modifie else ""))
        debut = self.page * PAR_PAGE
        for i, f in enumerate(self.fiches[debut:debut + PAR_PAGE]):
            p += en(4 + i, 1, f"{debut + i + 1:2} {f.nom[:NOM_MAX]}") + en(4 + i, 23, f.numero[:18])
        if self.modifiable:
            p += en(20, 1, "A Ajouter  M Modifier  S Supprimer") + en(21, 1, "E Ecrire sur la carte")
        return p + en(22, 1, "Suite Retour : pages   Sommaire : menu") + en(23, 1, self.message[:40])

    async def boucle(self):
        l, abandon = self.ligne, False
        while True:
            l.recu.clear()
            l.envoie(self.ecran(), "fiches")
            self.message = ""
            while True:                         # une touche sans effet ne redessine rien
                genre, t = await l.touche()
                if genre == "f" and t in (SOMMAIRE, SUITE, RETOUR) or genre == "c" and self.modifiable and t.upper() in "AMSE":
                    break
            if (genre, t) == ("f", SOMMAIRE):
                if not self.modifie or abandon:
                    return
                abandon, self.message = True, "Non enregistre ! Sommaire : abandonner"
                continue
            abandon = False
            if genre == "f":
                self.page += (t == SUITE) - (t == RETOUR)
                continue
            l.envoie(b"".join(ligne_de(r) for r in range(19, 24)), "zone de saisie")
            try:
                await {"A": self.ajoute, "M": self.modifier, "S": self.supprime, "E": self.enregistre}[t.upper()]()
            except Quitte:
                self.message = "Abandonne."

    async def _edite(self, f=None):
        """Saisit une fiche ; None si abandon ou refus."""
        nom = await saisie(self.ligne, 20, "Nom    :", self.nom_max, ECRITURE_NOM, f.nom if f else "")
        if nom is None or not nom.strip():
            return None
        numero = await saisie(self.ligne, 21, "Numero :", NUMERO_MAX, CHIFFRES, f.numero if f else "")
        if not numero:
            return None
        return self.cree(nom.strip(), numero, f)

    async def _choisit(self, titre):
        n = await saisie(self.ligne, 19, titre, 3, CHIFFRES)
        if n and 1 <= int(n) <= len(self.fiches):
            return int(n) - 1
        self.message = "Pas de fiche choisie."
        return None

    def _remplace(self, fiches, message):
        if sum(len(f.brut) for f in fiches) > self.taille:
            self.message = "Plus assez de place sur la carte."
        else:
            self.fiches, self.message = fiches, message

    async def ajoute(self):
        if f := await self._edite():
            self._remplace(self.fiches + [f], "Ajoutee. Tapez E pour ecrire.")
            self.page = len(self.fiches) // PAR_PAGE

    async def modifier(self):
        i = await self._choisit("Modifier la fiche numero :")
        if i is None:
            return
        if not all(" " <= c <= "~" for c in self.fiches[i].nom) or len(self.fiches[i].nom) > self.nom_max \
                or not getattr(self.fiches[i], "modifiable", True) \
                or not self.fiches[i].numero.isdigit() and self.fiches[i].numero or len(self.fiches[i].numero) > NUMERO_MAX:
            self.message = "Fiche non modifiable ici."
        elif f := await self._edite(self.fiches[i]):
            self._remplace(self.fiches[:i] + [f] + self.fiches[i + 1:], "Modifiee. Tapez E pour ecrire.")

    async def supprime(self):
        i = await self._choisit("Supprimer la fiche numero :")
        if i is not None and await confirme(self.ligne, 20, f"Supprimer {self.fiches[i].nom[:NOM_MAX]} ?"):
            self._remplace(self.fiches[:i] + self.fiches[i + 1:], "Supprimee. Tapez E pour ecrire.")

    async def enregistre(self):
        if not self.modifie:
            self.message = "Rien a ecrire."
            return
        cible = self.image()
        try:
            if await self.ecrire(self.avant, self.connus, cible):
                self.connus = max(self.connus, carte.fin_utile(cible))
                self.avant, self.message = cible, "Carte ecrite et verifiee."
            else:
                self.message = "Rien n'a ete ecrit."
        except carte.Interrompue as e:
            self.ligne.note(f"   ÉCRITURE INTERROMPUE : {e}")
            self.avant, self.modifiable = self.image(), False       # il faut relire la carte
            self.message = "Interrompue ! Menu, choix 4 : remettre"
        except carte.Refus as e:
            self.ligne.note(f"   {e}")
            self.message = str(e)


class EditeurAdn(Editeur):
    """Second répertoire : des fiches de longueur fixe, chacune à son rang."""
    titre = "2e REPERTOIRE"

    def __init__(self, ligne, image, n, ecrire):
        self.ligne, self.taille, self.ecrire, self.n = ligne, len(image), ecrire, n
        self.avant, self.connus, self.nom_max = image, len(image), n - 14
        self.fiches, self.modifiable = carte.fiches_adn(image, n), True
        self.page, self.message = 0, ""

    def image(self):
        image = bytearray(b"\xff" * self.taille)
        for f in self.fiches:
            image[(f.rang - 1) * self.n:f.rang * self.n] = f.brut
        return bytes(image)

    def place(self):
        return f"{self.taille // self.n - len(self.fiches)} fiches libres"

    def cree(self, nom, numero, f):
        pris = {x.rang for x in self.fiches}
        rang = f.rang if f else next(r for r in range(1, self.taille // self.n + 1) if r not in pris)
        return carte.FicheAdn.neuve(rang, nom, numero, self.n, f)

    def _remplace(self, fiches, message):
        self.fiches, self.message = sorted(fiches, key=lambda f: f.rang), message

    async def ajoute(self):
        if len(self.fiches) >= self.taille // self.n:
            self.message = "Plus de fiche libre."
        elif f := await self._edite():
            self._remplace(self.fiches + [f], "Ajoutee. Tapez E pour ecrire.")
            self.page = self.fiches.index(f) // PAR_PAGE
