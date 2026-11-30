import json


def lignes(gmao):
    con = gmao.connexion()
    rows = con.execute("SELECT * FROM ordres_travail ORDER BY id").fetchall()
    con.close()
    return rows


def test_pas_d_ordre_si_le_niveau_n_est_pas_critique(base, faux_diag):
    for niveau in ("normal", "avertissement"):
        oid, _ = base.creer_ordre(faux_diag(niveau=niveau, confiance=None))
        assert oid is None
    assert lignes(base) == []


def test_critique_confirmee_donne_un_ordre_urgent_et_ouvert(base, faux_diag):
    oid, action = base.creer_ordre(faux_diag())
    o = lignes(base)[0]
    assert action == "créé"
    assert (o["urgence"], o["statut"]) == ("urgente", "ouvert")


def test_critique_a_confirmer_attend_la_validation(base, faux_diag):
    base.creer_ordre(faux_diag(confiance="à confirmer"))
    o = lignes(base)[0]
    assert (o["urgence"], o["statut"]) == ("haute", "à valider")


def test_un_seul_ordre_ouvert_par_moteur(base, faux_diag):
    id1, _ = base.creer_ordre(faux_diag(rul_pessimiste=20))
    id2, action = base.creer_ordre(faux_diag(cycle=101, rul_pessimiste=15))
    assert id1 == id2 and action == "mis à jour"
    assert len(lignes(base)) == 1
    assert lignes(base)[0]["rul_pessimiste"] == 15


def test_un_ordre_confirme_ne_redescend_pas(base, faux_diag):
    base.creer_ordre(faux_diag())                          # confirmée
    base.creer_ordre(faux_diag(confiance="à confirmer"))   # puis une mesure plus hésitante
    o = lignes(base)[0]
    assert (o["urgence"], o["statut"]) == ("urgente", "ouvert")


def test_un_ordre_clos_laisse_place_a_un_nouvel_ordre(base, faux_diag):
    oid, _ = base.creer_ordre(faux_diag())
    con = base.connexion()
    con.execute("UPDATE ordres_travail SET statut = 'clos' WHERE id = ?", (oid,))
    con.commit()
    con.close()
    oid2, action = base.creer_ordre(faux_diag(cycle=120))
    assert action == "créé" and oid2 != oid


def test_les_pieces_suivent_les_capteurs_en_cause(base, faux_diag):
    causes = [{"capteur": "Ps30", "ecart_sigma": 4.0, "sens": "hausse", "description": "x"},
              {"capteur": "T50", "ecart_sigma": 3.0, "sens": "hausse", "description": "x"}]
    base.creer_ordre(faux_diag(causes=causes))
    pieces = json.loads(lignes(base)[0]["pieces"])
    assert "compresseur HP" in pieces["composants"]
    assert "turbine BP" in pieces["composants"]