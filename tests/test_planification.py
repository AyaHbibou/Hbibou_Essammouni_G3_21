from planification import CAPACITE, DUREE, planifier


def test_sans_ordre_rien_a_planifier(base):
    assert planifier().empty


def test_echeance_nulle_donne_un_arret_d_urgence(base, faux_diag):
    base.creer_ordre(faux_diag(rul_pessimiste=0))
    ligne = planifier().iloc[0]
    assert ligne["planification"] == "arrêt d'urgence immédiat"
    assert ligne["creneau"] == 0


def test_l_intervention_finit_avant_l_echeance(base, faux_diag):
    base.creer_ordre(faux_diag(unit_id=3, rul_pessimiste=30))
    ligne = planifier().iloc[0]
    assert ligne["planification"].startswith("planifié")
    assert ligne["creneau"] + DUREE <= 30


def test_la_capacite_de_l_atelier_est_respectee(base, faux_diag):
    # ces moteurs partagent les mêmes créneaux (même reste modulo 5)
    for u in (1, 6, 11, 16, 21, 26):
        base.creer_ordre(faux_diag(unit_id=u, rul_pessimiste=40))
    df = planifier()
    planifies = df[df["planification"].str.startswith("planifié")]
    assert planifies.groupby("creneau").size().max() <= CAPACITE
    assert (planifies["creneau"] + DUREE <= planifies["echeance"]).all()


def test_replanifier_deux_fois_donne_le_meme_resultat(base, faux_diag):
    for u in (2, 7, 12):
        base.creer_ordre(faux_diag(unit_id=u, rul_pessimiste=25))
    premier = planifier()[["id", "creneau"]]
    second = planifier()[["id", "creneau"]]
    assert premier.equals(second)

def test_un_ordre_refuse_n_est_pas_planifie(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    base.decider(oid, "refuser", "Technicien", "fausse alerte")
    df = planifier()
    assert df["creneau"].isna().all()
