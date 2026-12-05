import os
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

API = os.getenv("API_URL", "http://127.0.0.1:8000")
EN_COURS = ("à valider", "validé")
CAPTEURS_PAR_DEFAUT = ["Ps30", "P30", "phi"]

st.set_page_config(page_title="Maintenance prédictive", layout="wide")
st.title("Agent de maintenance prédictive")

auto = st.sidebar.checkbox("Actualisation automatique", value=True)
pas = st.sidebar.slider("Intervalle (secondes)", 1, 10, 2)
st.sidebar.text_input("Nom du technicien (inscrit au journal)", value="technicien", key="auteur")


def appel(methode, chemin, corps=None, **params):
    try:
        r = requests.request(methode, f"{API}{chemin}", params=params, json=corps, timeout=60)
    except requests.exceptions.ConnectionError:
        st.error("API injoignable : lance d'abord `python src/api/main.py`.")
        return None
    if r.status_code >= 400:
        st.error(r.json().get("detail", r.text))
        return None
    return r.json()


def afficher(d):
    msg = f"Niveau : {d['niveau']}" + (f" ({d['confiance']})" if d["confiance"] else "")
    {"critique": st.error, "avertissement": st.warning, "normal": st.success}[d["niveau"]](msg)
    a, b, c = st.columns(3)
    a.metric("RUL estimée (cycles)", f"{d['rul_estimee']} ± {d['rul_incertitude']}")
    b.metric("RUL pessimiste (cycles)", d["rul_pessimiste"])
    c.metric("Score d'anomalie", d["score_anomalie"],
             "alerte active" if d["alerte"] else "pas d'alerte", delta_color="off")
    st.write("Capteurs les plus écartés du comportement sain :")
    st.dataframe(pd.DataFrame(d["causes"]), hide_index=True)


def afficher_courbes(donnees, cle):
    """Courbes des capteurs (écart au comportement sain) et du score d'anomalie."""
    if not donnees:
        return
    disponibles = list(donnees["capteurs"])
    defaut = [c for c in CAPTEURS_PAR_DEFAUT if c in disponibles]
    choisis = st.multiselect("Capteurs à afficher", disponibles, default=defaut, key=f"capteurs_{cle}")
    cycles = donnees["cycles"]
    g1, g2 = st.columns(2)
    with g1:
        st.caption("Écart de chaque capteur au comportement sain, en écarts-types "
                   "(0 = comportement sain), selon le cycle")
        if choisis:
            df = pd.DataFrame({c: donnees["capteurs"][c] for c in choisis}, index=cycles)
            df.index.name = "cycle"
            st.line_chart(df)
        else:
            st.info("Choisis au moins un capteur.")
    with g2:
        st.caption("Score d'anomalie (lissé sur 10 cycles) et seuil d'alerte, selon le cycle")
        an = pd.DataFrame({"score d'anomalie": donnees["score_anomalie"],
                           "seuil d'alerte": donnees["seuil"]}, index=cycles)
        an.index.name = "cycle"
        st.line_chart(an)


@st.fragment(run_every=pas if auto else None)
def panneau_direct():
    st.caption(f"Dernière mise à jour : {datetime.now():%H:%M:%S}")

    # --- Moteurs surveillés (flux en direct) ---
    st.subheader("Moteurs surveillés")
    flux = appel("GET", "/flux") or []
    if flux:
        st.dataframe(pd.DataFrame(flux), hide_index=True)
        st.subheader("Courbes d'un moteur")
        unite = st.selectbox("Moteur", [f["unit_id"] for f in flux], key="unite_courbes")
        afficher_courbes(appel("GET", f"/flux/{unite}/courbes"), "direct")
    else:
        st.info("Aucune mesure reçue pour l'instant. Lance le simulateur de capteurs.")

    # --- Ordres de travail ---
    st.subheader("Ordres de travail")
    tous = appel("GET", "/ordres") or []
    if not tous:
        st.info("Aucun ordre de travail.")
        return

    df_tous = pd.DataFrame(tous)
    immediat = df_tous["planification"].fillna("").str.startswith("arrêt")
    en_cours = df_tous["statut"].isin(EN_COURS)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ordres en cours", int(en_cours.sum()))
    c2.metric("Urgents", int((en_cours & (df_tous["urgence"] == "urgente")).sum()))
    c3.metric("À valider", int((df_tous["statut"] == "à valider").sum()))
    c4.metric("Arrêts d'urgence", int((en_cours & immediat).sum()))

    if st.checkbox("Afficher les ordres clos et refusés", key="termines"):
        ordres = tous
    else:
        ordres = [o for o in tous if o["statut"] in EN_COURS]
    if not ordres:
        st.info("Aucun ordre en cours.")
        return

    df = pd.DataFrame(ordres)
    df["marge"] = (df["rul_pessimiste"] - df["creneau"]).where(
        ~df["planification"].fillna("").str.startswith("arrêt"))
    st.dataframe(df[["id", "unit_id", "urgence", "statut", "rul_estimee",
                     "rul_pessimiste", "creneau", "marge", "planification"]],
                 hide_index=True)

    choix = st.selectbox(
        "Détail d'un ordre", df["id"].tolist(), key="ordre_choisi",
        format_func=lambda i: f"Ordre {i} - moteur {int(df.loc[df['id'] == i, 'unit_id'].iloc[0])}")
    o = next(x for x in ordres if x["id"] == choix)
    st.write(f"**Statut : {o['statut']}** · urgence {o['urgence']}")
    st.write(o["diagnostic"])
    st.write("Composants suspectés : " + ", ".join(o["pieces"]["composants"]))
    st.write("Pièces proposées (catalogue simulé) : " + ", ".join(o["pieces"]["pieces"]))

    # --- Décision du technicien ---
    action = None
    if o["statut"] in EN_COURS:
        with st.form(f"decision_{choix}", clear_on_submit=True):
            motif = st.text_input("Motif (obligatoire pour un refus)")
            if o["statut"] == "à valider":
                b1, b2 = st.columns(2)
                if b1.form_submit_button("Valider l'ordre"):
                    action = "valider"
                if b2.form_submit_button("Refuser l'ordre"):
                    action = "refuser"
            elif st.form_submit_button("Clore l'ordre (intervention faite)"):
                action = "clore"
    if action:
        corps = {"auteur": st.session_state.get("auteur", ""), "motif": motif}
        if appel("POST", f"/ordres/{choix}/{action}", corps=corps):
            st.rerun()

    # --- Journal des décisions de cet ordre ---
    st.write("Journal des décisions")
    lignes = appel("GET", f"/ordres/{choix}/journal") or []
    if lignes:
        st.dataframe(pd.DataFrame(lignes)[["cree_le", "action", "auteur", "motif", "cycle"]],
                     hide_index=True)


tab_direct, tab_moteur = st.tabs(["Surveillance en direct", "Diagnostic d'un moteur"])

with tab_direct:
    panneau_direct()

with tab_moteur:
    unit = int(st.number_input("Moteur", min_value=1, max_value=100, value=34, step=1))
    info = appel("GET", f"/moteurs/{unit}")
    if info:
        cycle = st.slider("Cycle d'observation", 1, info["cycle_max"], info["cycle_max"])
        g1, g2 = st.columns(2)
        if g1.button("Diagnostiquer (lecture seule)"):
            d = appel("GET", f"/moteurs/{unit}/diagnostic", cycle=cycle)
            if d:
                afficher(d)
        if g2.button("Évaluer et proposer l'ordre si critique"):
            res = appel("POST", f"/moteurs/{unit}/evaluer", cycle=cycle)
            if res:
                afficher(res["diagnostic"])
                st.info(f"Ordre : {res['action']}" +
                        (f" (n° {res['ordre_id']})" if res["ordre_id"] else ""))
        st.subheader("Courbes jusqu'au cycle choisi")
        afficher_courbes(appel("GET", f"/moteurs/{unit}/courbes", cycle=cycle), "diag")
