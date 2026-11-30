from pathlib import Path

import pandas as pd
import pytest

RACINE = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (RACINE / "data/processed/anomalies_iso.joblib").exists(),
    reason="modèles absents : lancer d'abord le pipeline et l'entraînement")

CLES = {"unit_id", "cycle", "alerte", "score_anomalie", "rul_estimee", "rul_incertitude",
        "rul_pessimiste", "niveau", "confiance", "causes"}
NIVEAUX = {"normal", "avertissement", "critique"}


@pytest.fixture(scope="module")
def diag():
    import diagnostic
    return diagnostic


@pytest.fixture(scope="module")
def donnees_test():
    return pd.read_parquet(RACINE / "data/processed/test.parquet")


def historique(df, unit, cycle=None):
    g = df[df["unit_id"] == unit]
    return g if cycle is None else g[g["cycle"] <= cycle]


def test_structure_du_diagnostic(diag, donnees_test):
    d = diag.diagnostiquer(historique(donnees_test, 34))
    assert CLES <= set(d)
    assert d["niveau"] in NIVEAUX
    assert len(d["causes"]) == 3
    assert d["rul_pessimiste"] >= 0


def test_moteur_en_fin_de_vie_est_critique(diag, donnees_test):
    assert diag.diagnostiquer(historique(donnees_test, 34))["niveau"] == "critique"


def test_moteur_34_est_normal_au_debut_de_sa_vie(diag, donnees_test):
    assert diag.diagnostiquer(historique(donnees_test, 34, cycle=50))["niveau"] == "normal"


@pytest.mark.parametrize("unit", [19, 25])
def test_moteurs_sains_restent_normaux(diag, donnees_test, unit):
    assert diag.diagnostiquer(historique(donnees_test, unit))["niveau"] == "normal"


def test_les_reglages_ne_sont_pas_des_causes(diag, donnees_test):
    d = diag.diagnostiquer(historique(donnees_test, 34))
    assert all(c["capteur"] not in ("setting_1", "setting_2") for c in d["causes"])


def test_une_seule_mesure_ne_fait_pas_planter(diag, donnees_test):
    d = diag.diagnostiquer(historique(donnees_test, 34, cycle=1))
    assert d["niveau"] in NIVEAUX


def test_le_resultat_est_deterministe(diag, donnees_test):
    g = historique(donnees_test, 31)
    assert diag.diagnostiquer(g) == diag.diagnostiquer(g)


def test_l_agent_n_utilise_pas_la_vraie_rul(diag, donnees_test):
    g = historique(donnees_test, 34)
    g_trafique = g.copy()
    g_trafique["RUL"] = 0
    g_trafique["RUL_clip"] = 0
    assert diag.diagnostiquer(g) == diag.diagnostiquer(g_trafique)


@pytest.mark.parametrize("unit", [1, 10, 20, 34, 52, 60, 77, 91, 100])
def test_la_rul_n_est_jamais_negative(diag, donnees_test, unit):
    d = diag.diagnostiquer(historique(donnees_test, unit))
    assert 0 <= d["rul_pessimiste"] <= d["rul_estimee"]