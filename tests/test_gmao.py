import json

import pytest


def lignes(gmao):
    con = gmao.connexion()
    rows = con.execute("SELECT * FROM ordres_travail ORDER BY id").fetchall()
    con.close()
    return rows


def actions(gmao, oid):
    return [j["action"] for j in gmao.journal(oid=oid)]


def test_pas_d_ordre_si_le_niveau_n_est_pas_critique(base, faux_diag):
    for niveau in ("normal", "avertissement"):
        oid, _ = base.creer_ordre(faux_diag(niveau=niveau, confiance=None))
        assert oid is None
    assert lignes(base) == []


def test_un_ordre_est_toujours_propose_a_valider(base, faux_diag):
    base.creer_ordre(faux_diag(unit_id=1, confiance="confirmée"))
    base.creer_ordre(faux_diag(unit_id=2, confiance="à confirmer"))
    o1, o2 = lignes(base)
    assert (o1["urgence"], o1["statut"]) == ("urgente", "à valider")
    assert (o2["urgence"], o2["statut"]) == ("haute", "à valider")


def test_un_seul_ordre_ouvert_par_moteur(base, faux_diag):
    id1, _ = base.creer_ordre(faux_diag(rul_pessimiste=20))
    id2, action = base.creer_ordre(faux_diag(cycle=101, rul_pessimiste=15))
    assert id1 == id2 and action == "mis à jour"
    assert len(lignes(base)) == 1
    assert lignes(base)[0]["rul_pessimiste"] == 15


def test_une_urgence_confirmee_ne_redescend_pas(base, faux_diag):
    base.creer_ordre(faux_diag())                          # confirmée
    base.creer_ordre(faux_diag(confiance="à confirmer"))   # puis une mesure plus hésitante
    assert lignes(base)[0]["urgence"] == "urgente"


def test_un_ordre_valide_reste_valide_apres_une_nouvelle_mesure(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    base.decider(oid, "valider", "Technicien")
    base.creer_ordre(faux_diag(cycle=101))
    assert lignes(base)[0]["statut"] == "validé"
    assert len(lignes(base)) == 1


def test_valider_puis_clore_est_journalise(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    base.decider(oid, "valider", "Technicien")
    assert lignes(base)[0]["statut"] == "validé"
    base.decider(oid, "clore", "Technicien", "pièces remplacées")
    assert lignes(base)[0]["statut"] == "clos"
    assert actions(base, oid) == ["création", "validation", "clôture"]
    assert base.journal(oid=oid)[-1]["motif"] == "pièces remplacées"


def test_on_ne_peut_pas_clore_un_ordre_non_valide(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    with pytest.raises(base.DecisionImpossible):
        base.decider(oid, "clore", "Technicien")
    assert lignes(base)[0]["statut"] == "à valider"


def test_un_refus_demande_un_motif(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    with pytest.raises(base.DecisionImpossible):
        base.decider(oid, "refuser", "Technicien", "   ")
    base.decider(oid, "refuser", "Technicien", "fausse alerte")
    assert lignes(base)[0]["statut"] == "refusé"
    assert actions(base, oid) == ["création", "refus"]


def test_un_refus_bloque_la_re_proposition_puis_l_autorise(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag(cycle=100))
    base.decider(oid, "refuser", "Technicien", "fausse alerte")
    assert base.creer_ordre(faux_diag(cycle=105))[0] is None
    assert len(lignes(base)) == 1
    nouvel, action = base.creer_ordre(faux_diag(cycle=100 + base.DELAI_REEXAMEN))
    assert action == "créé" and nouvel != oid
    assert len(lignes(base)) == 2


def test_decision_sur_un_ordre_inconnu(base):
    with pytest.raises(base.OrdreIntrouvable):
        base.decider(999, "valider", "Technicien")


def test_le_nom_du_technicien_est_obligatoire(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    with pytest.raises(base.DecisionImpossible):
        base.decider(oid, "valider", "")


def test_un_ordre_clos_laisse_place_a_un_nouvel_ordre(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    base.decider(oid, "valider", "Technicien")
    base.decider(oid, "clore", "Technicien")
    oid2, action = base.creer_ordre(faux_diag(cycle=120))
    assert action == "créé" and oid2 != oid


def test_les_pieces_suivent_les_capteurs_en_cause(base, faux_diag):
    causes = [{"capteur": "Ps30", "ecart_sigma": 4.0, "sens": "hausse", "description": "x"},
              {"capteur": "T50", "ecart_sigma": 3.0, "sens": "hausse", "description": "x"}]
    base.creer_ordre(faux_diag(causes=causes))
    pieces = json.loads(lignes(base)[0]["pieces"])
    assert "compresseur HP" in pieces["composants"]
    assert "turbine BP" in pieces["composants"]
