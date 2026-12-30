"""Geltendes Schweizer Recht laden: Bund (Fedlex) und Kantone mit LexWork.

    from pathlib import Path
    import helvelex
    helvelex.fetch_federal(Path("recht/bund"))   # ganzes Landesrecht des Bundes
    helvelex.fetch_canton("GL", Path("recht"))    # ein Kanton
    helvelex.fetch_cantons(list(helvelex.CANTONS), Path("recht"))
"""

# Eigene Namen: «build» würde das Untermodul helvelex.build verdecken
from .build import build as fetch_federal, build_canton as fetch_canton, build_cantons as fetch_cantons
from .lexwork import CANTONS

__all__ = ["CANTONS", "fetch_canton", "fetch_cantons", "fetch_federal"]
