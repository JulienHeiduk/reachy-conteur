"""Téléchargement du livre depuis le site officiel de Bôken, à la demande du joueur.

Le livre n'est pas redistribué avec l'application : chaque machine récupère sa propre copie
à l'adresse publiée par l'éditeur sur https://boken-jrpg.com/guilde
"""

from __future__ import annotations

import time

OFFICIAL_URL = "https://boken-jrpg.com/wp-content/uploads/2026/06/LivreAventure_OK_Numerique.pdf"


def download_book(url: str = OFFICIAL_URL, attempts: int = 3) -> bytes:
    import requests

    error: Exception | None = None
    for i in range(attempts):
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "reachy-conteur"})
            r.raise_for_status()
            if not r.content.startswith(b"%PDF"):
                raise ValueError("la réponse n'est pas un PDF")
            return r.content
        except (requests.RequestException, ValueError) as exc:
            error = exc
            if i + 1 < attempts:
                time.sleep(2)
    raise RuntimeError(f"téléchargement impossible ({error}). "
                       "Récupérez le PDF sur https://boken-jrpg.com/guilde puis chargez-le.")
