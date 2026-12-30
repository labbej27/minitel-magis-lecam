"""Relie un Pont au service WebSocket (../serveur.py)."""
import asyncio
import base64
import os


class Service:
    async def ouvre(self, port, hote="127.0.0.1"):
        self.r, self.w = await asyncio.wait_for(asyncio.open_connection(hote, port), 5)
        cle = base64.b64encode(os.urandom(16)).decode()
        self.w.write((f"GET /modem HTTP/1.1\r\nHost: {hote}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Key: {cle}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        if b" 101 " not in (await asyncio.wait_for(self.r.readuntil(b"\r\n\r\n"), 5)).split(b"\r\n")[0]:
            raise OSError("refus du service")

    def envoie(self, d, code=1):
        for i in range(0, len(d), 125):
            b, m = d[i:i + 125], os.urandom(4)
            self.w.write(bytes((0x80 | code, 0x80 | len(b))) + m + bytes(c ^ m[k & 3] for k, c in enumerate(b)))

    async def lit(self):
        """Octets suivants, ou None à la fermeture."""
        while True:
            try:
                a, b = await self.r.readexactly(2)
                n = b & 127
                if n > 125:
                    n = int.from_bytes(await self.r.readexactly(2 if n == 126 else 8), "big")
                d = await self.r.readexactly(n)
            except (asyncio.IncompleteReadError, OSError):
                return None
            if a & 15 == 8:
                return None
            if a & 15 < 3 and d:
                return d


async def relie(pont, port):
    """Dure jusqu'au raccroché ou à la fin du service."""
    s = Service()
    await s.ouvre(port)

    async def monte():
        while pont.etat != "fini":
            if d := pont.lit():
                s.envoie(d)
            await asyncio.sleep(.01)

    async def descend():
        while (d := await s.lit()) is not None:
            pont.ecrit(d)
        while pont.file and pont.etat != "fini":
            await asyncio.sleep(.1)
    t = [asyncio.create_task(monte()), asyncio.create_task(descend())]
    try:
        await asyncio.wait(t, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for x in t:
            x.cancel()
        await asyncio.gather(*t, return_exceptions=True)
        s.w.close()
