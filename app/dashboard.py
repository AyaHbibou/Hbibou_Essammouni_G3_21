import os
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

API = os.getenv("API_URL", "http://127.0.0.1:8000")
st.set_page_config(page_title="Maintenance prédictive", layout="wide")
st.title("Agent de maintenance prédictive")

auto = st.sidebar.checkbox("Actualisation automatique", value=True)
pas = st.sidebar.slider("Intervalle (secondes)", 1, 10, 2)


def appel(methode, chemin, **params):
    try:
        r = requests.request(methode, f"{API}{chemin}", params=params, timeout=60)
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


@st.fragment(run_every=pas if auto else None)
def panneau_direct():
    st.caption(f"Dernière mise à jour : {datetime.now():%H:%M:%S}")

    # --- Moteurs surveillés (flux en direct) ---
    st.subheader("Moteurs surveillés")
    flux = appel("GET", "/flux") or []
    if flux:
        st.dataframe(pd.DataFrame(flux), hide_index=True)
    else:
        st.info("Aucune mesure reçue pour l'instant. Lance le simulateur de capteurs.")

    # --- Ordres de travail ---
    st.subheader("Ordres de travail")
    ordres = appel("GET", "/ordres") or []
    if not st.checkbox("Afficher les ordres clos", key="clos"):
        ordres = [o for o in ordres if o["statut"] != "clos"]

    if not ordres:
        st.info("Aucun ordre de travail.")
        return

    df = pd.DataFrame(ordres)
    immediat = df["planification"].fillna("").str.startswith("arrêt")
    df["marge"] = (df["rul_pessimiste"] - df["creneau"]).where(~immediat)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Ordres en cours", len(df))
    c2.metric("Urgents", int((df["urgence"] == "urgente").sum()))
    c3.metric("À valider", int((df["statut"] == "à valider").sum()))
    c4.metric("Arrêts d'urgence", int(immediat.sum()))

    st.dataframe(df[["id", "unit_id", "urgence", "statut", "rul_estimee",
                     "rul_pessimiste", "creneau", "marge", "planification"]],
                 hide_index=True)

    choix = st.selectbox(
        "Détail d'un ordre", df["id"].tolist(), key="ordre_choisi",
        format_func=lambda i: f"Ordre {i} - moteur {int(df.loc[df['id'] == i, 'unit_id'].iloc[0])}")
    o = next(x for x in ordres if x["id"] == choix)
    st.write(o["diagnostic"])
    st.write("Composants suspectés : " + ", ".join(o["pieces"]["composants"]))
    st.write("Pièces proposées (catalogue simulé) : " + ", ".join(o["pieces"]["pieces"]))

    b1, b2 = st.columns(2)
    if o["statut"] == "à valider" and b1.button("Valider l'ordre (technicien)"):
        if appel("POST", f"/ordres/{choix}/valider"):
            st.rerun()
    if o["statut"] != "clos" and b2.button("Clore l'ordre"):
        if appel("POST", f"/ordres/{choix}/clore"):
            st.rerun()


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
        if g2.button("Évaluer et créer l'ordre si critique"):
            res = appel("POST", f"/moteurs/{unit}/evaluer", cycle=cycle)
            if res:
                afficher(res["diagnostic"])
                st.info(f"Ordre : {res['action']}" +
                        (f" (n° {res['ordre_id']})" if res["ordre_id"] else ""))