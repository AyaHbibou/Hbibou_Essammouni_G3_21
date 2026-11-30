import os
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
os.chdir(RACINE)   # les chemins data/... sont relatifs à la racine du projet
sys.path.insert(0, str(RACINE / "src" / "agent"))
sys.path.insert(0, str(RACINE / "src" / "gmao"))


@pytest.fixture
def base(tmp_path, monkeypatch):
    """Une base GMAO vide et temporaire : les tests ne touchent jamais data/gmao.db."""
    import gmao
    monkeypatch.setattr(gmao, "DB", str(tmp_path / "test.db"))
    return gmao


@pytest.fixture
def faux_diag():
    """Fabrique un diagnostic factice, sans passer par les modèles."""
    def _fabriquer(**modifs):
        d = {"unit_id": 1, "cycle": 100, "alerte": True, "score_anomalie": 0.6,
             "rul_estimee": 20, "rul_incertitude": 5, "rul_pessimiste": 10,
             "niveau": "critique", "confiance": "confirmée",
             "causes": [{"capteur": "Ps30", "ecart_sigma": 4.1, "sens": "hausse",
                         "description": "pression statique sortie compresseur HP"}]}
        d.update(modifs)
        return d
    return _fabriquer