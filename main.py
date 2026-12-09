import os
import json
import random
import string
import hashlib
import unicodedata
from datetime import datetime, timedelta
from typing import List, Optional

import requests
from fastapi import FastAPI, Depends, HTTPException, Body
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from models import (
    SessionLocal,
    init_db,
    Usuari,
    Medicament,
    LotInventari,
    ReceptaQR,
    RegistreDispensacio,
    CatalegClinic,
    ComandaCua,
)

CIMA_BASE = "https://cima.aemps.es/cima/rest"

app = FastAPI(title="APOTHEKA · Sistema d'Autoservei Farmacèutic")

ESTAT_FARMACIA = {
    "robot_bloquejat": False,
    "intents_sense_estoc": 0,
}

init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- UTILITATS DE NORMALITZACIÓ I SEGURETAT ---

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def normalitzar_text(text: str) -> str:
    if not text:
        return ""
    norm = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in norm if unicodedata.category(c) != "Mn")


def requereix_majoria_edat(med: Medicament) -> bool:
    """Determina si el medicament requereix +18 anys (antigripals, dextrometorfà, pseudoefedrina, AINEs, etc.)."""
    if normalitzar_text(med.categoria) == "parafarmacia":
        return False
    return True


def inferir_contraindicacions_medicament(nom: str, principi_actiu: str, categoria: str) -> str:
    camp = normalitzar_text(f"{nom} {principi_actiu} {categoria}")
    contras = []

    regles = [
        (["ibuprofeno", "dexketoprofeno", "enantyum", "naproxeno", "diclofenaco", "voltaren", "aspirina", "acetilsalicilico", "acido acetilsalicilico", "aine", "espirdol", "neobrufen"],
         ["ulcera", "gastritis", "hipertension", "embarazo", "lactancia", "asma", "renal", "insuficiencia_cardiaca", "sintrom", "acenocumarol", "warfarina", "enalapril", "ibuprofeno", "aspirina"]),
        (["paracetamol", "gelocatil", "efferalgan", "termalgin", "apiretal", "dolocatil"],
         ["higado", "hepatica", "alcoholismo"]),
        (["pseudoefedrina", "fenilefrina", "frenadol", "couldina", "bisolgrip", "descongestivo", "oximetazolina", "utabon", "respibien", "vicks", "rinobanedif"],
         ["hipertension", "arritmia", "glaucoma", "embarazo", "lactancia", "tiroides", "hipertiroidismo", "diabetes"]),
        (["cetirizina", "loratadina", "ebastina", "bilastina", "dexclorfeniramina", "polaramine", "clorfenamina", "reactine", "alergical"],
         ["glaucoma", "embarazo", "lactancia", "prostata", "epilepsia"]),
        (["dextrometorfano", "romilar", "iniston", "acetilcisteina", "flumil", "ambroxol", "mucosan", "carbocisteina", "pectox", "bisolvon", "bromhexina"],
         ["asma", "ulcera", "embarazo", "lactancia", "insuficiencia_respiratoria"]),
        (["omeprazol", "esomeprazol", "pantoprazol", "lansoprazol", "rabeprazol"],
         ["embarazo", "lactancia", "higado", "osteoporosis", "sintrom", "clopidogrel"]),
        (["almagato", "almax", "magaldrato", "bicarbonato", "gaviscon", "famotidina", "ranitidina", "rennie"],
         ["hipertension", "renal", "embarazo"]),
        (["loperamida", "fortasec", "salvacolina", "racecadotrilo", "tiorfan"],
         ["embarazo", "lactancia", "higado", "colitis"]),
        (["lactulosa", "duphalac", "bisacodilo", "dulcolaxo", "picosulfato", "plantago"],
         ["diabetes", "obstruccion_intestinal", "embarazo"]),
        (["amoxicilina", "ampicilina", "penicilina", "augmentine", "clavulanico", "cefuroxima", "cefalexina"],
         ["penicilina", "amoxicilina", "lactancia"]),
        (["azitromicina", "claritromicina", "eritromicina"],
         ["arritmia", "higado", "embarazo", "simvastatina", "atorvastatina"]),
        (["ciprofloxacino", "levofloxacino", "moxifloxacino"],
         ["embarazo", "lactancia", "epilepsia", "arritmia"]),
        (["lorazepam", "orfidal", "diazepam", "diazepan", "valium", "alprazolam", "trankimazin", "bromazepam", "lexatin", "zolpidem", "stilnox", "lormetazepam", "ciclobenzaprina"],
         ["embarazo", "lactancia", "glaucoma", "asma", "apnea_sueno", "higado"]),
        (["tramadol", "adolonta", "pazital", "zaldar", "codeina", "morfina", "fentanilo"],
         ["embarazo", "lactancia", "asma", "epilepsia", "higado", "renal"]),
        (["enalapril", "ramipril", "lisinopril", "losartan", "valsartan", "amlodipino", "bisoprolol", "furosemida", "seguril"],
         ["embarazo", "lactancia", "renal", "ibuprofeno"]),
        (["acenocumarol", "sintrom", "warfarina", "adiro", "clopidogrel", "apixaban", "rivaroxaban"],
         ["ulcera", "embarazo", "higado", "ibuprofeno", "aspirina"]),
        (["simvastatina", "atorvastatina", "rosuvastatina", "pravastatina"],
         ["embarazo", "lactancia", "higado"]),
        (["metformina", "dianben", "gliclazida", "insulina", "sitagliptina"],
         ["renal", "higado", "embarazo"]),
        (["hidrocortisona", "betametasona", "prednisona", "prednisolona", "budesonida", "mometasona", "fluticasona"],
         ["diabetes", "hipertension", "ulcera", "glaucoma", "embarazo"]),
        (["tetrizolina", "vispring", "nafazolina", "timolol", "latanoprost"],
         ["glaucoma", "hipertension", "arritmia", "asma"]),
        (["clotrimazol", "canesten", "fluconazol", "miconazol", "terbinafina", "aciclovir"],
         ["embarazo", "higado", "sintrom"]),
        (["melatonina", "valeriana", "pasiflora", "aquilea", "dormidina", "doxilamina"],
         ["embarazo", "lactancia", "glaucoma", "epilepsia"]),
        (["ginseng", "jalea real", "cafeina", "guarana", "supradyn", "multicentrum"],
         ["hipertension", "arritmia", "embarazo"]),
        (["colageno", "magnesio", "epaplus"],
         ["renal"]),
        (["lactosa", "probiotico", "lactoflora"],
         ["lactosa", "inmunodepresion"]),
    ]

    for paraules_clau, llista_c in regles:
        if any(p in camp for p in paraules_clau):
            for c in llista_c:
                if c not in contras:
                    contras.append(c)

    if not contras and normalitzar_text(categoria) != "parafarmacia":
        contras.extend(["embarazo", "lactancia"])

    return ",".join(contras)


def es_psicotrop_o_estupefaent(med: Medicament) -> bool:
    camp = normalitzar_text(f"{med.nom_oficial} {med.principi_actiu} {med.categoria}")
    claus = [
        "diazepam", "diazepan", "lorazepam", "alprazolam", "bromazepam",
        "clonazepam", "lormetazepam", "zolpidem", "zopiclona", "tramadol",
        "codeina", "morfina", "fentanilo", "oxicodona", "metilfenidato",
        "psicotrop", "estupefaciente", "ansiolitico", "benzodiazepina",
    ]
    return any(k in camp for k in claus)


def cercar_medicaments_cima_temps_real(query: str, limit: int = 12) -> list:
    try:
        resp = requests.get(f"{CIMA_BASE}/medicamentos", params={"nombre": query}, timeout=5)
        if resp.status_code == 200:
            dades = resp.json()
            return (dades.get("resultados") or [])[:limit]
    except Exception:
        pass
    return []


# --- DADES INICIALS (SEED) I ACTUALITZACIÓ DE CONTRAINDICACIONS ---

def seed_dades_inicials():
    db = SessionLocal()
    try:
        if db.query(Usuari).count() == 0:
            usuaris_demo = [
                Usuari(
                    dni_nie="12345678A",
                    nom_complet="Marc Puig Soler",
                    edat=34,
                    password_hash=hash_password("1234"),
                    empremta_token="FP-12345678A",
                    alergies="penicilina,amoxicilina",
                    patologies="",
                    medicacio_habitual="",
                ),
                Usuari(
                    dni_nie="87654321B",
                    nom_complet="Laia Martínez Roca",
                    edat=29,
                    password_hash=hash_password("1234"),
                    empremta_token="FP-87654321B",
                    alergies="",
                    patologies="embarazo",
                    medicacio_habitual="acido_folico",
                ),
                Usuari(
                    dni_nie="X1234567C",
                    nom_complet="Josep Gómez Vidal",
                    edat=64,
                    password_hash=hash_password("1234"),
                    empremta_token="FP-X1234567C",
                    alergies="",
                    patologies="hipertension,ulcera,arritmia",
                    medicacio_habitual="enalapril",
                ),
                Usuari(
                    dni_nie="45678912D",
                    nom_complet="Clara Serra Pons",
                    edat=41,
                    password_hash=hash_password("1234"),
                    empremta_token="FP-45678912D",
                    alergies="",
                    patologies="",
                    medicacio_habitual="",
                ),
            ]
            db.add_all(usuaris_demo)
            db.commit()

        if db.query(CatalegClinic).count() == 0:
            entrades_cliniques = [
                CatalegClinic(tipus="alergies", nom_visible="Penicilina / Amoxicilina", clau_clinica="penicilina"),
                CatalegClinic(tipus="alergies", nom_visible="Ibuprofeno / AINEs", clau_clinica="ibuprofeno"),
                CatalegClinic(tipus="alergies", nom_visible="Aspirina (Ácido Acetilsalicílico)", clau_clinica="aspirina"),
                CatalegClinic(tipus="alergies", nom_visible="Gluten / Celiaquía", clau_clinica="gluten"),
                CatalegClinic(tipus="alergies", nom_visible="Lactosa", clau_clinica="lactosa"),
                CatalegClinic(tipus="patologies", nom_visible="Embarazo", clau_clinica="embarazo"),
                CatalegClinic(tipus="patologies", nom_visible="Hipertensión arterial", clau_clinica="hipertension"),
                CatalegClinic(tipus="patologies", nom_visible="Úlcera / Gastritis", clau_clinica="ulcera"),
                CatalegClinic(tipus="patologies", nom_visible="Arritmia cardíaca", clau_clinica="arritmia"),
                CatalegClinic(tipus="patologies", nom_visible="Glaucoma", clau_clinica="glaucoma"),
                CatalegClinic(tipus="patologies", nom_visible="Diabetes", clau_clinica="diabetes"),
                CatalegClinic(tipus="patologies", nom_visible="Asma", clau_clinica="asma"),
            ]
            db.add_all(entrades_cliniques)
            db.commit()

        if db.query(Medicament).count() == 0:
            meds_demo = [
                Medicament(
                    cn="52010",
                    nregistro="52010",
                    nom_oficial="GELOCATIL 650 mg COMPRIMIDOS",
                    principi_actiu="PARACETAMOL",
                    laboratori="Laboratorios Gelos",
                    categoria="Dolor y Fiebre",
                    requereix_recepta=False,
                    preu=4.50,
                    limit_unitats_venda=2,
                    contraindicacions="higado,hepatica",
                    recomanacio_creuada_cn="154890",
                ),
                Medicament(
                    cn="49269",
                    nregistro="49269",
                    nom_oficial="FRENADOL COMPLEX GRANULADO PARA SOLUCION ORAL",
                    principi_actiu="PARACETAMOL, CAFEINA CITRATO, ASCORBICO ACIDO, CLORFENAMINA, DEXTROMETORFANO",
                    laboratori="Johnson & Johnson",
                    categoria="Resfriado y Gripe",
                    requereix_recepta=False,
                    preu=9.80,
                    limit_unitats_venda=2,
                    contraindicacions="hipertension,glaucoma,embarazo",
                    recomanacio_creuada_cn="154890",
                ),
                Medicament(
                    cn="58242",
                    nregistro="58242",
                    nom_oficial="GELOCATIL GRIPE CON PSEUDOEFEDRINA COMPRIMIDOS",
                    principi_actiu="PARACETAMOL, PSEUDOEFEDRINA",
                    laboratori="Laboratorios Gelos",
                    categoria="Dolor y Fiebre",
                    requereix_recepta=False,
                    preu=4.95,
                    limit_unitats_venda=2,
                    contraindicacions="hipertension,arritmia,embarazo",
                ),
                Medicament(
                    cn="84216",
                    nregistro="84216",
                    nom_oficial="IBUPROFENO CINFA 400 mg COMPRIMIDOS RECUBIERTOS CON PELICULA EFG",
                    principi_actiu="IBUPROFENO",
                    laboratori="Laboratorios Cinfa S.A.",
                    categoria="Dolor y Fiebre",
                    requereix_recepta=False,
                    preu=3.90,
                    limit_unitats_venda=2,
                    contraindicacions="ulcera,gastritis,hipertension,embarazo,asma,ibuprofeno",
                    recomanacio_creuada_cn="154890",
                ),
                Medicament(
                    cn="154890",
                    nregistro="154890",
                    nom_oficial="LACTOFLORA PROTECTOR INTESTINAL 10 FRASCOS",
                    principi_actiu="LACTOBACILLUS, VITAMINAS",
                    laboratori="STADA",
                    categoria="Parafarmacia",
                    requereix_recepta=False,
                    preu=12.50,
                    limit_unitats_venda=3,
                    contraindicacions="",
                ),
                Medicament(
                    cn="654321",
                    nregistro="654321",
                    nom_oficial="AMOXICILINA CINFA 500 mg CAPSULAS DURAS EFG",
                    principi_actiu="AMOXICILINA",
                    laboratori="Laboratorios Cinfa S.A.",
                    categoria="Prescripción Médica",
                    requereix_recepta=True,
                    preu=3.12,
                    limit_unitats_venda=1,
                    contraindicacions="penicilina,amoxicilina",
                    recomanacio_creuada_cn="154890",
                ),
                Medicament(
                    cn="654322",
                    nregistro="654322",
                    nom_oficial="IBUPROFENO CINFA 600 mg COMPRIMIDOS RECUBIERTOS CON PELICULA EFG",
                    principi_actiu="IBUPROFENO",
                    laboratori="Laboratorios Cinfa S.A.",
                    categoria="Prescripción Médica",
                    requereix_recepta=True,
                    preu=4.20,
                    limit_unitats_venda=1,
                    contraindicacions="ulcera,gastritis,hipertension,embarazo,asma,ibuprofeno",
                ),
                Medicament(
                    cn="654323",
                    nregistro="654323",
                    nom_oficial="OMEPRAZOL CINFA 20 mg CAPSULAS DURAS GASTRORRESISTENTES EFG",
                    principi_actiu="OMEPRAZOL",
                    laboratori="Laboratorios Cinfa S.A.",
                    categoria="Digestivo",
                    requereix_recepta=False,
                    preu=3.50,
                    limit_unitats_venda=2,
                    contraindicacions="embarazo,higado",
                ),
                Medicament(
                    cn="654324",
                    nregistro="654324",
                    nom_oficial="LORAZEPAM CINFA 1 mg COMPRIMIDOS EFG",
                    principi_actiu="LORAZEPAM",
                    laboratori="Laboratorios Cinfa S.A.",
                    categoria="Prescripción Médica",
                    requereix_recepta=True,
                    preu=2.85,
                    limit_unitats_venda=1,
                    contraindicacions="embarazo,glaucoma,asma",
                ),
            ]
            db.add_all(meds_demo)
            db.commit()

            for idx, m in enumerate(meds_demo, start=1):
                db.add(
                    LotInventari(
                        cn=m.cn,
                        codi_lot=f"LOT-{m.cn}-A",
                        data_caducitat=(datetime.now() + timedelta(days=120 + idx * 30)).strftime("%Y-%m-%d"),
                        quantitat=15,
                        canal_robot=f"A-{idx:02d}",
                    )
                )
            db.commit()

        tots_meds = db.query(Medicament).all()
        for m in tots_meds:
            inferred = inferir_contraindicacions_medicament(m.nom_oficial, m.principi_actiu, m.categoria)
            actuals = [c.strip() for c in (m.contraindicacions or "").split(",") if c.strip()]
            noves = [c.strip() for c in inferred.split(",") if c.strip()]
            combinades = []
            for c in actuals + noves:
                if c not in combinades:
                    combinades.append(c)
            m.contraindicacions = ",".join(combinades)
        db.commit()
    finally:
        db.close()


seed_dades_inicials()


# --- ESQUEMES PYDANTIC ---

class LoginRequest(BaseModel):
    dni_nie: str
    password: str


class EmpremtaRequest(BaseModel):
    empremta_token: str


class UsuariCreateRequest(BaseModel):
    dni_nie: str
    nom_complet: str
    edat: int
    password: str
    registrar_empremta: bool = True
    alergies: List[str] = []
    patologies: List[str] = []
    medicacio_habitual: List[str] = []


class UsuariUpdateRequest(BaseModel):
    nom_complet: str
    edat: int
    password: Optional[str] = None
    registrar_empremta: bool = True
    alergies: List[str] = []
    patologies: List[str] = []
    medicacio_habitual: List[str] = []


class UsuariDeleteRequest(BaseModel):
    password: str


class ItemCistella(BaseModel):
    cn: str
    quantitat: int


class DispensacioRequest(BaseModel):
    dni_nie: Optional[str] = None
    dni_recollida: Optional[str] = None
    items: List[ItemCistella]
    tipus_venda: str = "Sin Receta (OTC)"
    codi_qr: Optional[str] = None
    te_venda_creuada: bool = False
    es_per_tercer: bool = False
    es_menor_edat: bool = False


class SolicitudRevisioFarmaceuticRequest(BaseModel):
    dni_nie: Optional[str] = None
    pacient_nom: Optional[str] = None
    motiu_bloqueig: str
    items: List[ItemCistella]
    tipus_venda: str = "Sin Receta (OTC)"
    codi_qr: Optional[str] = None


class LiniaReceptaCreate(BaseModel):
    cn: str
    quantitat_prescrita: int = 1
    pauta: str = "1 comprimido cada 8 horas"


class ReceptaCreateRequest(BaseModel):
    dni_nie: str
    pacient_nom: str
    items: List[LiniaReceptaCreate]


# --- RUTES HTML ESTÀTIQUES ---

@app.get("/")
def serve_index():
    return FileResponse("static/index.html")


@app.get("/metge")
def serve_metge():
    return FileResponse("static/metge.html")


@app.get("/farmacia")
def serve_farmacia():
    return FileResponse("static/farmacia.html")


# --- ENDPOINTS D'AUTENTICACIÓ I PERFILS ---

def serialitzar_usuari(u: Usuari) -> dict:
    return {
        "dni_nie": u.dni_nie,
        "nom_complet": u.nom_complet,
        "edat": u.edat,
        "te_empremta": bool(u.empremta_token),
        "empremta_token": u.empremta_token,
        "alergies": u.alergies or "",
        "patologies": u.patologies or "",
        "medicacio_habitual": u.medicacio_habitual or "",
    }


@app.post("/api/login")
def login_credencials(dades: LoginRequest, db: Session = Depends(get_db)):
    dni = dades.dni_nie.strip().upper()
    u = db.query(Usuari).filter(Usuari.dni_nie == dni).first()
    if not u or u.password_hash != hash_password(dades.password.strip()):
        raise HTTPException(status_code=401, detail="DNI/NIE o contraseña incorrectos.")
    return serialitzar_usuari(u)


@app.post("/api/login-empremta")
def login_empremta(dades: EmpremtaRequest, db: Session = Depends(get_db)):
    u = db.query(Usuari).filter(Usuari.empremta_token == dades.empremta_token.strip()).first()
    if not u:
        raise HTTPException(status_code=404, detail="Huella no reconocida.")
    return serialitzar_usuari(u)


@app.post("/api/usuaris")
def registrar_usuari(dades: UsuariCreateRequest, db: Session = Depends(get_db)):
    dni = dades.dni_nie.strip().upper()
    if db.query(Usuari).filter(Usuari.dni_nie == dni).first():
        raise HTTPException(status_code=400, detail="Ya existe un usuario registrado con este DNI/NIE.")

    nou = Usuari(
        dni_nie=dni,
        nom_complet=dades.nom_complet.strip(),
        edat=dades.edat,
        password_hash=hash_password(dades.password.strip()),
        empremta_token=f"FP-{dni}" if dades.registrar_empremta else None,
        alergies=",".join(dades.alergies),
        patologies=",".join(dades.patologies),
        medicacio_habitual=",".join(dades.medicacio_habitual),
    )
    db.add(nou)
    db.commit()
    db.refresh(nou)
    return serialitzar_usuari(nou)


@app.put("/api/usuaris/{dni_nie}")
def actualitzar_usuari(dni_nie: str, dades: UsuariUpdateRequest, db: Session = Depends(get_db)):
    dni = dni_nie.strip().upper()
    u = db.query(Usuari).filter(Usuari.dni_nie == dni).first()
    if not u:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    u.nom_complet = dades.nom_complet.strip()
    u.edat = dades.edat
    if dades.password:
        u.password_hash = hash_password(dades.password.strip())
    u.empremta_token = f"FP-{dni}" if dades.registrar_empremta else None
    u.alergies = ",".join(dades.alergies)
    u.patologies = ",".join(dades.patologies)
    u.medicacio_habitual = ",".join(dades.medicacio_habitual)

    db.commit()
    db.refresh(u)
    return serialitzar_usuari(u)


@app.delete("/api/usuaris/{dni_nie}")
def eliminar_usuari(dni_nie: str, dades: UsuariDeleteRequest, db: Session = Depends(get_db)):
    dni = dni_nie.strip().upper()
    u = db.query(Usuari).filter(Usuari.dni_nie == dni).first()
    if not u:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    if u.password_hash != hash_password(dades.password.strip()):
        raise HTTPException(status_code=401, detail="Contraseña incorrecta.")
    db.delete(u)
    db.commit()
    return {"ok": True}


@app.get("/api/cerca-clinica")
def cerca_clinica(tipus: str, q: str = "", db: Session = Depends(get_db)):
    q_norm = normalitzar_text(q.strip())
    resultats = []

    if tipus in ("alergies", "patologies"):
        entrades = db.query(CatalegClinic).filter(CatalegClinic.tipus == tipus).all()
        for e in entrades:
            if not q_norm or q_norm in normalitzar_text(f"{e.nom_visible} {e.clau_clinica}"):
                resultats.append({"clau": e.clau_clinica, "nom": e.nom_visible, "origen": "APOTHEKA"})
    elif tipus == "medicacio":
        meds = db.query(Medicament).all()
        for m in meds:
            if not q_norm or q_norm in normalitzar_text(f"{m.nom_oficial} {m.principi_actiu}"):
                resultats.append({"clau": normalitzar_text(m.principi_actiu), "nom": m.nom_oficial, "origen": "Catálogo"})
                if len(resultats) >= 12:
                    break
        if len(q_norm) >= 3 and len(resultats) < 12:
            for item in cercar_medicaments_cima_temps_real(q.strip(), limit=8):
                nom = item.get("nombre", "").strip()
                if nom and not any(r["nom"] == nom for r in resultats):
                    resultats.append({"clau": normalitzar_text(nom.split()[0]), "nom": nom, "origen": "CIMA AEMPS"})
    return resultats


# --- ENDPOINTS CATÀLEG OTC I FITXA FARMACÈUTICA ---

MOTIUS_CREUADA = {
    "154890": "Protege la flora intestinal y mejora la tolerancia gástrica durante el tratamiento.",
    "345120": "Limpia y descongestiona las fosas nasales para respirar mejor.",
    "210455": "Suaviza y alivia la irritación de garganta de forma local.",
}


@app.get("/api/medicaments/otc")
def obtenir_cataleg_otc(dni_nie: Optional[str] = None, db: Session = Depends(get_db)):
    meds = db.query(Medicament).filter(Medicament.requereix_recepta == False).all()
    lots = db.query(LotInventari).all()

    estoc_per_cn = {}
    for l in lots:
        estoc_per_cn[l.cn] = estoc_per_cn.get(l.cn, 0) + max(0, l.quantitat)

    med_per_cn = {m.cn: m for m in meds}

    sortida = []
    for m in meds:
        similars = [
            {"cn": s.cn, "nom_oficial": s.nom_oficial, "preu": s.preu}
            for s in meds
            if s.cn != m.cn and s.categoria == m.categoria and estoc_per_cn.get(s.cn, 0) > 0
        ][:3]

        rec_creuada = None
        cn_recomanat = m.recomanacio_creuada_cn

        if not cn_recomanat and normalitzar_text(m.categoria) != "parafarmacia":
            cat_norm = normalitzar_text(m.categoria)
            if "resfriado" in cat_norm or "gripe" in cat_norm:
                cn_recomanat = "345120"
            else:
                cn_recomanat = "154890"

        if cn_recomanat and cn_recomanat != m.cn and cn_recomanat in med_per_cn:
            rc = med_per_cn[cn_recomanat]
            if estoc_per_cn.get(rc.cn, 0) > 0:
                rec_creuada = {
                    "cn": rc.cn,
                    "nom_oficial": rc.nom_oficial,
                    "preu": rc.preu,
                    "url_foto": rc.url_foto,
                    "categoria": rc.categoria,
                    "principi_actiu": rc.principi_actiu,
                    "motiu": MOTIUS_CREUADA.get(
                        rc.cn,
                        "Complemento farmacéutico recomendado para potenciar tu tratamiento.",
                    ),
                }
        elif normalitzar_text(m.categoria) != "parafarmacia":
            alt_para = next(
                (
                    p for p in meds
                    if normalitzar_text(p.categoria) == "parafarmacia"
                    and p.cn != m.cn
                    and estoc_per_cn.get(p.cn, 0) > 0
                ),
                None,
            )
            if alt_para:
                rec_creuada = {
                    "cn": alt_para.cn,
                    "nom_oficial": alt_para.nom_oficial,
                    "preu": alt_para.preu,
                    "url_foto": alt_para.url_foto,
                    "categoria": alt_para.categoria,
                    "principi_actiu": alt_para.principi_actiu,
                    "motiu": MOTIUS_CREUADA.get(
                        alt_para.cn,
                        "Complemento de parafarmacia recomendado para cuidar tu bienestar.",
                    ),
                }

        contras_finals = m.contraindicacions or inferir_contraindicacions_medicament(
            m.nom_oficial, m.principi_actiu, m.categoria
        )

        sortida.append({
            "cn": m.cn,
            "nom_oficial": m.nom_oficial,
            "principi_actiu": m.principi_actiu,
            "laboratori": m.laboratori,
            "categoria": m.categoria,
            "url_foto": m.url_foto,
            "preu": m.preu,
            "limit_unitats_venda": m.limit_unitats_venda,
            "contraindicacions": contras_finals,
            "requereix_majoria_edat": requereix_majoria_edat(m),
            "estoc_total": estoc_per_cn.get(m.cn, 0),
            "similars": similars,
            "recomanacio_creuada": rec_creuada,
        })

    return sortida


@app.get("/api/medicaments/{cn}/fitxa")
def obtenir_fitxa_medicament(cn: str, db: Session = Depends(get_db)):
    med = db.query(Medicament).filter(Medicament.cn == cn.strip()).first()
    if not med:
        raise HTTPException(status_code=404, detail="Medicamento no encontrado.")

    contras_finals = med.contraindicacions or inferir_contraindicacions_medicament(
        med.nom_oficial, med.principi_actiu, med.categoria
    )

    indicacions = f"Tratamiento sintomático asociado a {med.categoria.lower()} ({med.principi_actiu})."
    com_prendre = "Tomar 1 comprimido o sobre cada 8 horas con un vaso de agua, preferiblemente después de las comidas. No superar 3 tomas al día salvo indicación médica."
    qui_no_pot = (
        f"No administrar en menores de 18 años sin supervisión ni en personas con: {contras_finals.replace(',', ', ').upper()}."
        if contras_finals
        else "No administrar en caso de alergia conocida a alguno de sus componentes."
    )

    if med.categoria == "Parafarmacia":
        indicacions = f"Cuidado y bienestar diario ({med.principi_actiu})."
        com_prendre = "Seguir las instrucciones indicadas en el envase (habitualmente 1 dosis o aplicación al día)."

    return {
        "cn": med.cn,
        "nom_oficial": med.nom_oficial,
        "principi_actiu": med.principi_actiu,
        "laboratori": med.laboratori,
        "categoria": med.categoria,
        "url_foto": med.url_foto,
        "url_prospecte": med.url_prospecte,
        "preu": med.preu,
        "contraindicacions_clau": contras_finals,
        "indicacions": indicacions,
        "com_prendre": com_prendre,
        "qui_no_pot": qui_no_pot,
        "observacions_cima": "Lee siempre el prospecto antes de usar este medicamento.",
    }


# --- ENDPOINTS PORTAL MÈDIC (CREACIÓ DE RECEPTA QR MULTI-MEDICAMENT) ---

@app.get("/api/metge/cercar-medicaments")
def cercar_medicaments_metge(q: str = "", db: Session = Depends(get_db)):
    q_norm = normalitzar_text(q.strip())
    paraules_q = [p for p in q_norm.split() if p]
    resultats = []
    vistos = set()

    meds_bd = db.query(Medicament).all()
    meds_bd.sort(key=lambda m: (not m.requereix_recepta, m.nom_oficial))

    for m in meds_bd:
        camp = normalitzar_text(f"{m.nom_oficial} {m.principi_actiu} {m.cn}")
        if not paraules_q or all(p in camp for p in paraules_q):
            resultats.append({
                "cn": m.cn,
                "nom_oficial": m.nom_oficial,
                "principi_actiu": m.principi_actiu,
                "laboratori": m.laboratori,
                "requereix_recepta": m.requereix_recepta,
                "origen": "BD Local",
            })
            vistos.add(m.cn)
            if len(resultats) >= 12:
                break

    if paraules_q and len(paraules_q[0]) >= 3 and len(resultats) < 15:
        terme_cima = paraules_q[0]
        consultes_cima = [terme_cima]
        if terme_cima == "diazepam":
            consultes_cima.append("diazepan")

        for consulta in consultes_cima:
            for item in cercar_medicaments_cima_temps_real(consulta, limit=25):
                nreg = str(item.get("nregistro", "")).strip()
                nom = item.get("nombre", "").strip()
                if not nreg or not nom or nreg in vistos:
                    continue

                vies = [v.get("nombre", "") for v in item.get("viasAdministracion", [])]
                pa = ", ".join(vies) if vies else nom.split()[0]
                camp_cima = normalitzar_text(f"{nom} {pa} {nreg}")

                if all(p in camp_cima or (p == "diazepam" and "diazepan" in camp_cima) for p in paraules_q):
                    resultats.append({
                        "cn": nreg,
                        "nom_oficial": nom,
                        "principi_actiu": pa,
                        "laboratori": item.get("labtitular", "CIMA AEMPS"),
                        "requereix_recepta": bool(item.get("receta", True)),
                        "origen": "CIMA AEMPS",
                    })
                    vistos.add(nreg)
                    if len(resultats) >= 15:
                        break

    return resultats


@app.post("/api/metge/crear-recepta")
def crear_recepta_qr(dades: ReceptaCreateRequest, db: Session = Depends(get_db)):
    dni_net = dades.dni_nie.strip().upper()
    nom_net = dades.pacient_nom.strip()
    if not dni_net or not nom_net:
        raise HTTPException(status_code=400, detail="Cal indicar el DNI/NIE i el nom complet del pacient.")
    if not dades.items or len(dades.items) == 0:
        raise HTTPException(status_code=400, detail="Cal afegir com a mínim un medicament a la recepta.")

    linies_guardades = []
    for item in dades.items:
        cn_net = item.cn.strip()
        med = db.query(Medicament).filter(Medicament.cn == cn_net).first()

        if not med:
            try:
                det_resp = requests.get(f"{CIMA_BASE}/medicamento", params={"nregistro": cn_net}, timeout=5)
                if det_resp.status_code == 200:
                    info = det_resp.json()
                    nom_of = info.get("nombre", "").strip()
                    pas = [p.get("nombre", "") for p in info.get("principiosActivos", [])]
                    pa_str = ", ".join(pas) if pas else nom_of.split()[0]
                    fotos = info.get("fotos", [])
                    url_foto = fotos[0]["url"] if fotos else ""
                    docs = info.get("docs", [])
                    url_prosp = next((d["urlHtml"] for d in docs if d.get("tipo") == 2 and d.get("urlHtml")), "")
                    req_rx = bool(info.get("receta", True))
                    cat_str = "Prescripción Médica" if req_rx else "Otros Medicamentos"

                    med = Medicament(
                        cn=cn_net,
                        nregistro=cn_net,
                        nom_oficial=nom_of,
                        principi_actiu=pa_str,
                        laboratori=info.get("labtitular", "Laboratorio Autorizado"),
                        categoria=cat_str,
                        requereix_recepta=req_rx,
                        url_foto=url_foto,
                        url_prospecte=url_prosp,
                        preu=6.90,
                        limit_unitats_venda=1 if req_rx else 2,
                        contraindicacions=inferir_contraindicacions_medicament(nom_of, pa_str, cat_str),
                    )
                    db.add(med)
                    db.add(
                        LotInventari(
                            cn=cn_net,
                            codi_lot=f"LOT-RX-{cn_net}",
                            data_caducitat=(datetime.now() + timedelta(days=365)).strftime("%Y-%m-%d"),
                            quantitat=12,
                            canal_robot="RX-01",
                        )
                    )
                    db.commit()
                    db.refresh(med)
            except Exception:
                pass

        if not med:
            raise HTTPException(status_code=404, detail=f"Medicament {cn_net} no trobat al catàleg.")

        linies_guardades.append({
            "cn": med.cn,
            "nom_oficial": med.nom_oficial,
            "principi_actiu": med.principi_actiu,
            "quantitat_prescrita": max(1, item.quantitat_prescrita),
            "pauta": item.pauta.strip() or "Según indicación médica",
        })

    sufix = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    codi_qr = f"QR-MED-{sufix}"
    while db.query(ReceptaQR).filter(ReceptaQR.codi_qr == codi_qr).first():
        sufix = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
        codi_qr = f"QR-MED-{sufix}"

    primer = linies_guardades[0]
    nova_recepta = ReceptaQR(
        codi_qr=codi_qr,
        dni_nie=dni_net,
        pacient_nom=nom_net,
        cn=primer["cn"],
        quantitat_prescrita=primer["quantitat_prescrita"],
        pauta=primer["pauta"],
        items_json=json.dumps(linies_guardades, ensure_ascii=False),
        dispensada=False,
    )
    db.add(nova_recepta)
    db.commit()

    return {
        "ok": True,
        "codi_qr": codi_qr,
        "pacient": nom_net,
        "dni_nie": dni_net,
        "items": linies_guardades,
    }


# --- VALIDACIÓ DE RECEPTA QR I DISPENSACIÓ ROBOTITZADA FEFO ---

@app.get("/api/recepta/{codi_qr}")
def validar_qr(codi_qr: str, db: Session = Depends(get_db)):
    rec = db.query(ReceptaQR).filter(ReceptaQR.codi_qr == codi_qr.strip().upper()).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Código QR no válido o no encontrado.")
    if rec.dispensada:
        raise HTTPException(status_code=400, detail="Esta receta QR ya ha sido dispensada.")

    usuari = db.query(Usuari).filter(Usuari.dni_nie == rec.dni_nie).first()

    linies_raw = []
    if rec.items_json:
        try:
            linies_raw = json.loads(rec.items_json)
        except Exception:
            linies_raw = []
    if not linies_raw and rec.cn:
        linies_raw = [{
            "cn": rec.cn,
            "quantitat_prescrita": rec.quantitat_prescrita,
            "pauta": rec.pauta or "Según indicación médica",
        }]

    items_detall = []
    incompatibilitats_globals = []
    requereix_dni_recollida = False

    historial = ""
    if usuari:
        historial = normalitzar_text(f"{usuari.alergies},{usuari.patologies},{usuari.medicacio_habitual}")

    for l in linies_raw:
        med = db.query(Medicament).filter(Medicament.cn == l["cn"]).first()
        if not med:
            continue

        es_ctrl = es_psicotrop_o_estupefaent(med)
        if es_ctrl:
            requereix_dni_recollida = True

        incomp_med = []
        contras_str = med.contraindicacions or inferir_contraindicacions_medicament(
            med.nom_oficial, med.principi_actiu, med.categoria
        )
        if usuari and contras_str:
            contras = [normalitzar_text(c.strip()) for c in contras_str.split(",") if c.strip()]
            for c in contras:
                if c in historial:
                    incomp_med.append(c.upper())
                    msg_alerta = f"{med.nom_oficial} ↔ {c.upper()}"
                    if msg_alerta not in incompatibilitats_globals:
                        incompatibilitats_globals.append(msg_alerta)

        items_detall.append({
            "quantitat_prescrita": l.get("quantitat_prescrita", 1),
            "pauta": l.get("pauta") or "Según indicación médica",
            "es_controlat": es_ctrl,
            "incompatibilitats": incomp_med,
            "medicament": med,
        })

    nom_titular = usuari.nom_complet if usuari else (rec.pacient_nom or f"Paciente ({rec.dni_nie})")

    return {
        "codi_qr": rec.codi_qr,
        "te_perfil_farmacia": bool(usuari),
        "requereix_dni_recollida": requereix_dni_recollida,
        "incompatibilitats_detectades": incompatibilitats_globals,
        "titular_recepta": {
            "dni_nie": rec.dni_nie,
            "nom_complet": nom_titular,
        },
        "usuari_perfil": {
            "dni_nie": usuari.dni_nie,
            "nom_complet": usuari.nom_complet,
            "edat": usuari.edat,
            "alergies": usuari.alergies,
            "patologies": usuari.patologies,
            "medicacio_habitual": usuari.medicacio_habitual,
        }
        if usuari
        else None,
        "items": items_detall,
    }


def executar_extraccio_fefo(
    db: Session,
    items_list: list,
    dni_registres: str,
    tipus_venda: str,
    codi_qr: Optional[str] = None,
) -> list:
    moviments = []

    for item in items_list:
        cn = item["cn"]
        cant_restant = item["quantitat"]
        med = db.query(Medicament).filter(Medicament.cn == cn).first()
        if not med:
            continue

        lots = (
            db.query(LotInventari)
            .filter(LotInventari.cn == cn, LotInventari.quantitat > 0)
            .order_by(LotInventari.data_caducitat.asc())
            .all()
        )

        for lot in lots:
            if cant_restant <= 0:
                break
            agafat = min(lot.quantitat, cant_restant)
            lot.quantitat -= agafat
            cant_restant -= agafat

            db.add(
                RegistreDispensacio(
                    dni_nie=dni_registres,
                    cn=med.cn,
                    nom_medicament=med.nom_oficial,
                    codi_lot=lot.codi_lot,
                    data_caducitat=lot.data_caducitat,
                    quantitat=agafat,
                    tipus_venda=tipus_venda,
                )
            )
            moviments.append({
                "cn": med.cn,
                "nom_medicament": med.nom_oficial,
                "quantitat": agafat,
                "codi_lot": lot.codi_lot,
                "data_caducitat": lot.data_caducitat,
                "canal_robot": lot.canal_robot,
            })

    if codi_qr:
        rec = db.query(ReceptaQR).filter(ReceptaQR.codi_qr == codi_qr.strip().upper()).first()
        if rec:
            cns_dispensats = {item["cn"] for item in items_list}
            try:
                linies_actuals = json.loads(rec.items_json) if rec.items_json else []
            except Exception:
                linies_actuals = []

            if linies_actuals:
                pendents = [l for l in linies_actuals if l.get("cn") not in cns_dispensats]
                if pendents:
                    rec.items_json = json.dumps(pendents, ensure_ascii=False)
                    rec.cn = pendents[0]["cn"]
                    rec.quantitat_prescrita = pendents[0].get("quantitat_prescrita", 1)
                    rec.pauta = pendents[0].get("pauta", "Según indicación médica")
                    rec.dispensada = False
                else:
                    rec.dispensada = True
            else:
                rec.dispensada = True

    db.commit()
    return moviments


@app.post("/api/solicitar-revisio-farmaceutic")
def solicitar_revisio_farmaceutic(dades: SolicitudRevisioFarmaceuticRequest, db: Session = Depends(get_db)):
    """Envia al mostrador de farmàcia una operació bloquejada per incompatibilitat o minoria d'edat."""
    items_normalitzats = []
    import_total = 0.0

    for item in dades.items:
        med = db.query(Medicament).filter(Medicament.cn == item.cn.strip()).first()
        if not med:
            continue
        import_total += med.preu * item.quantitat
        items_normalitzats.append({
            "cn": med.cn,
            "nom": med.nom_oficial,
            "quantitat": item.quantitat,
            "preu": med.preu,
        })

    if not items_normalitzats:
        raise HTTPException(status_code=400, detail="No hay productos válidos en la solicitud.")

    dni_registre = dades.dni_nie.strip().upper() if dades.dni_nie else "ANÓNIMO"
    comanda = ComandaCua(
        origen=dades.tipus_venda,
        dni_nie=dni_registre,
        codi_qr=dades.codi_qr,
        items_json=json.dumps(items_normalitzats, ensure_ascii=False),
        import_total=round(import_total, 2),
        te_venda_creuada=False,
        requereix_validacio=True,
        validada_farmaceutic=False,
        estat="Pendent validació",
        motiu_rebuig=dades.motiu_bloqueig.strip(),
    )
    db.add(comanda)
    db.commit()
    db.refresh(comanda)
    return {"ok": True, "comanda_cua_id": comanda.id}


@app.post("/api/dispensar")
def dispensar_medicaments(dades: DispensacioRequest, db: Session = Depends(get_db)):
    if ESTAT_FARMACIA["robot_bloquejat"]:
        return {
            "ok": False,
            "alertes": ["El robot dispensador está en revisión técnica. Espera a que la farmacia lo habilite."],
        }

    usuari = None
    if dades.dni_nie:
        usuari = db.query(Usuari).filter(Usuari.dni_nie == dades.dni_nie.strip().upper()).first()

    historial = ""
    if usuari:
        historial = normalitzar_text(f"{usuari.alergies},{usuari.patologies},{usuari.medicacio_habitual}")

    es_menor = dades.es_menor_edat or (usuari is not None and usuari.edat < 18)

    alertes = []
    items_normalitzats = []
    import_total = 0.0

    for item in dades.items:
        med = db.query(Medicament).filter(Medicament.cn == item.cn.strip()).first()
        if not med:
            alertes.append(f"Medicamento {item.cn} no encontrado.")
            continue

        lots = db.query(LotInventari).filter(LotInventari.cn == med.cn, LotInventari.quantitat > 0).all()
        estoc_total = sum(l.quantitat for l in lots)
        if estoc_total < item.quantitat:
            ESTAT_FARMACIA["intents_sense_estoc"] += 1
            alertes.append(f"Stock insuficiente de '{med.nom_oficial}' (disponibles: {estoc_total} u.).")
            continue

        # 1. Validació de majoria d'edat (+18)
        if es_menor and requereix_majoria_edat(med) and not dades.codi_qr:
            alertes.append(
                f"MENOR DE EDAD (+18): '{med.nom_oficial}' requiere supervisión farmacéutica para menores de 18 años."
            )

        # 2. Validació d'incompatibilitats clíniques
        contras_str = med.contraindicacions or inferir_contraindicacions_medicament(
            med.nom_oficial, med.principi_actiu, med.categoria
        )
        if usuari and contras_str and not dades.es_per_tercer:
            contras = [normalitzar_text(c.strip()) for c in contras_str.split(",") if c.strip()]
            for c in contras:
                if c in historial:
                    alertes.append(
                        f"BLOQUEO CLÍNICO: '{med.nom_oficial}' ({med.principi_actiu}) es incompatible con '{c.upper()}' registrado en el historial de {usuari.nom_complet} ({usuari.dni_nie})."
                    )

        # 3. Control legal de psicòtrops / estupefaents
        if es_psicotrop_o_estupefaent(med) and dades.codi_qr:
            if not dades.dni_recollida or len(dades.dni_recollida.strip()) < 6:
                alertes.append(
                    f"CONTROL LEGAL: '{med.nom_oficial}' requiere registrar el DNI/NIE de la persona que lo recoge."
                )

        import_total += med.preu * item.quantitat
        items_normalitzats.append({
            "cn": med.cn,
            "nom": med.nom_oficial,
            "quantitat": item.quantitat,
            "preu": med.preu,
        })

    if alertes:
        return {"ok": False, "alertes": alertes}

    dni_registre = dades.dni_nie.strip().upper() if dades.dni_nie else "ANÓNIMO"
    if dades.dni_recollida and dades.dni_recollida.strip().upper() != dni_registre:
        dni_registre = f"{dni_registre} (Retira: {dades.dni_recollida.strip().upper()})"

    # Dispensació robotitzada directa per a totes les compres sense incidències
    moviments = executar_extraccio_fefo(db, items_normalitzats, dni_registre, dades.tipus_venda, dades.codi_qr)
    comanda = ComandaCua(
        origen=dades.tipus_venda,
        dni_nie=dni_registre,
        codi_qr=dades.codi_qr,
        items_json=json.dumps(items_normalitzats, ensure_ascii=False),
        import_total=round(import_total, 2),
        te_venda_creuada=dades.te_venda_creuada,
        requereix_validacio=False,
        validada_farmaceutic=True,
        estat="Dispensada",
        moviments_json=json.dumps(moviments, ensure_ascii=False),
    )
    db.add(comanda)
    db.commit()

    return {"ok": True, "pendent_guardia": False, "moviments": moviments}


@app.get("/api/comanda/{comanda_id}/estat")
def obtenir_estat_comanda(comanda_id: int, db: Session = Depends(get_db)):
    c = db.query(ComandaCua).filter(ComandaCua.id == comanda_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Pedido no encontrado.")
    return {
        "id": c.id,
        "estat": c.estat,
        "motiu_rebuig": c.motiu_rebuig,
        "moviments": json.loads(c.moviments_json) if c.moviments_json else [],
    }


# --- ENDPOINTS PANEL INTERNO FARMACIA (/farmacia) ---

@app.get("/api/robot/estat")
def obtenir_estat_robot():
    return {
        "robot_bloquejat": ESTAT_FARMACIA["robot_bloquejat"],
    }


@app.get("/api/farmacia/estat")
def obtenir_estat_farmacia(db: Session = Depends(get_db)):
    totes_comandes = db.query(ComandaCua).order_by(ComandaCua.id.desc()).all()
    usuaris_tots = db.query(Usuari).all()
    usuaris_map = {u.dni_nie: u for u in usuaris_tots}
    meds_tots = db.query(Medicament).all()
    meds_map = {m.cn: m for m in meds_tots}

    avui = datetime.now()
    inici_avui = avui.replace(hour=0, minute=0, second=0, microsecond=0)
    fa_7_dies = avui - timedelta(days=7)

    pendents_sortida = []
    historial_sortida = []

    # Estadístiques acumulades
    vendes_avui_eur = 0.0
    comandes_avui_count = 0
    dispensades_totals = 0
    rebutjades_totals = 0
    amb_recepta_count = 0
    sense_recepta_count = 0
    venda_creuada_count = 0
    identificats_count = 0
    anonims_count = 0

    consum_per_cn = {}        # Total unitats venudes
    vendes_7d_per_cn = {}     # Unitats venudes últims 7 dies per calcular rotació
    franges_horaries = {"Mañana (08-14h)": 0, "Tarde (14-20h)": 0, "Noche/Guardia (20-08h)": 0}

    for c in totes_comandes:
        dni_base = c.dni_nie.split()[0] if c.dni_nie else ""
        u = usuaris_map.get(dni_base)
        items_list = json.loads(c.items_json) if c.items_json else []

        item_dict = {
            "id": c.id,
            "data_hora": c.data_hora.strftime("%d/%m %H:%M") if c.data_hora else "",
            "hora_simple": c.data_hora.strftime("%H:%M") if c.data_hora else "",
            "es_avui": bool(c.data_hora and c.data_hora >= inici_avui),
            "origen": c.origen,
            "dni_nie": c.dni_nie,
            "codi_qr": c.codi_qr,
            "pacient_nom": u.nom_complet if u else ("Cliente sin perfil" if dni_base == "ANÓNIMO" else dni_base),
            "edat_pacient": u.edat if u else None,
            "alergies_pacient": u.alergies if u else "",
            "patologies_pacient": u.patologies if u else "",
            "items": items_list,
            "import_total": c.import_total,
            "te_venda_creuada": bool(c.te_venda_creuada),
            "estat": c.estat,
            "motiu_alerta": c.motiu_rebuig or "",
        }

        if c.estat == "Pendent validació":
            pendents_sortida.append(item_dict)
        else:
            historial_sortida.append(item_dict)

        if c.estat == "Rebutjada":
            rebutjades_totals += 1
        elif c.estat == "Dispensada":
            dispensades_totals += 1
            if c.data_hora and c.data_hora >= inici_avui:
                vendes_avui_eur += c.import_total
                comandes_avui_count += 1

            orig_norm = normalitzar_text(c.origen or "")
            if c.codi_qr or ("receta" in orig_norm and "sin receta" not in orig_norm):
                amb_recepta_count += 1
            else:
                sense_recepta_count += 1

            if c.te_venda_creuada or len(items_list) > 1:
                venda_creuada_count += 1

            if dni_base == "ANÓNIMO" or not dni_base:
                anonims_count += 1
            else:
                identificats_count += 1

            if c.data_hora:
                h = c.data_hora.hour
                if 8 <= h < 14:
                    franges_horaries["Mañana (08-14h)"] += 1
                elif 14 <= h < 20:
                    franges_horaries["Tarde (14-20h)"] += 1
                else:
                    franges_horaries["Noche/Guardia (20-08h)"] += 1

            for it in items_list:
                cn_it = it.get("cn")
                q_it = int(it.get("quantitat", 1))
                consum_per_cn[cn_it] = consum_per_cn.get(cn_it, 0) + q_it
                if c.data_hora and c.data_hora >= fa_7_dies:
                    vendes_7d_per_cn[cn_it] = vendes_7d_per_cn.get(cn_it, 0) + q_it

    # --- CÀLCUL INTEL·LIGENT D'ESTOC BASAT EN ROTACIÓ DIÀRIA ---
    lots = db.query(LotInventari).all()
    estoc_total_per_cn = {}
    for l in lots:
        estoc_total_per_cn[l.cn] = estoc_total_per_cn.get(l.cn, 0) + max(0, l.quantitat)

    lots_sortida = []
    for l in lots:
        m = meds_map.get(l.cn)
        estoc_global = estoc_total_per_cn.get(l.cn, 0)

        # Mitjana de vendes diàries (últims 7 dies). Si no s'ha venut, assumim 0.15 u/dia (1 cada ~7 dies)
        venuts_7d = vendes_7d_per_cn.get(l.cn, 0)
        demanda_diaria = round(venuts_7d / 7.0, 2) if venuts_7d > 0 else 0.15

        # Dies estimats de cobertura amb l'estoc actual del medicament
        dies_cobertura = round(estoc_global / demanda_diaria, 1) if demanda_diaria > 0 else 999.0

        # Criteri general de prioritat de reposició:
        # 0 = Esgotat (0 u.)
        # 1 = Risc crític de trencament (< 3 dies de cobertura segons ritme de vendes)
        # 2 = Atenció / Stock moderat (< 7 dies de cobertura)
        # 3 = Cobertura òptima
        if estoc_global <= 0:
            nivell_risc = 0
            etiqueta_risc = "Agotado"
        elif dies_cobertura < 3.0:
            nivell_risc = 1
            etiqueta_risc = "Crítico (Alta rotación)"
        elif dies_cobertura < 7.0:
            nivell_risc = 2
            etiqueta_risc = "Stock bajo"
        else:
            nivell_risc = 3
            etiqueta_risc = "Óptimo"

        try:
            dies_cad = (datetime.strptime(l.data_caducitat, "%Y-%m-%d") - avui).days
        except Exception:
            dies_cad = 365

        lots_sortida.append({
            "id": l.id,
            "cn": l.cn,
            "nom_medicament": m.nom_oficial if m else l.cn,
            "categoria": m.categoria if m else "General",
            "codi_lot": l.codi_lot,
            "data_caducitat": l.data_caducitat,
            "dies_caducitat": dies_cad,
            "quantitat": l.quantitat,
            "estoc_total_med": estoc_global,
            "canal_robot": l.canal_robot,
            "demanda_diaria": demanda_diaria,
            "dies_cobertura": dies_cobertura,
            "nivell_risc": nivell_risc,
            "etiqueta_risc": etiqueta_risc,
            "proper_caducar": dies_cad <= 60,
        })

    # Ordenem primer pels més urgents segons la rotació i dies de cobertura (i després FEFO)
    lots_sortida.sort(key=lambda x: (x["nivell_risc"], x["dies_cobertura"], x["data_caducitat"]))

    # --- ESTADÍSTIQUES AGREGADES I LEGALS (RGPD COMPLIANT) ---
    franges_edat = {"< 18 años": 0, "18 - 35 años": 0, "36 - 60 años": 0, "> 60 años": 0}
    comptador_patologies = {}
    comptador_alergies = {}

    for u in usuaris_tots:
        if u.edat < 18:
            franges_edat["< 18 años"] += 1
        elif u.edat <= 35:
            franges_edat["18 - 35 años"] += 1
        elif u.edat <= 60:
            franges_edat["36 - 60 años"] += 1
        else:
            franges_edat["> 60 años"] += 1

        for p in (u.patologies or "").split(","):
            p_net = p.strip().capitalize()
            if p_net:
                comptador_patologies[p_net] = comptador_patologies.get(p_net, 0) + 1

        for a in (u.alergies or "").split(","):
            a_net = a.strip().capitalize()
            if a_net:
                comptador_alergies[a_net] = comptador_alergies.get(a_net, 0) + 1

    top_medicaments = sorted(
        [
            {
                "cn": cn,
                "nom": meds_map[cn].nom_oficial if cn in meds_map else cn,
                "categoria": meds_map[cn].categoria if cn in meds_map else "",
                "unitats": u_venudes,
            }
            for cn, u_venudes in consum_per_cn.items()
        ],
        key=lambda x: x["unitats"],
        reverse=True,
    )[:6]

    top_patologies = sorted(comptador_patologies.items(), key=lambda x: x[1], reverse=True)[:5]
    top_alergies = sorted(comptador_alergies.items(), key=lambda x: x[1], reverse=True)[:5]

    tiquet_mitja_avui = round(vendes_avui_eur / comandes_avui_count, 2) if comandes_avui_count > 0 else 0.0
    taxa_venda_creuada = round((venda_creuada_count / dispensades_totals) * 100, 1) if dispensades_totals > 0 else 0.0

    return {
        "robot_bloquejat": ESTAT_FARMACIA["robot_bloquejat"],
        "kpis": {
            "pendents_revisio": len(pendents_sortida),
            "facturacio_avui": round(vendes_avui_eur, 2),
            "operacions_avui": comandes_avui_count,
            "tiquet_mitja_avui": tiquet_mitja_avui,
            "risc_trencament_estoc": sum(1 for x in lots_sortida if x["nivell_risc"] in (0, 1)),
            "rebutjades_substituidas": rebutjades_totals,
        },
        "pendents": pendents_sortida,
        "historial": historial_sortida[:60],
        "lots_fefo": lots_sortida,
        "estadistiques": {
            "total_perfils_registrats": len(usuaris_tots),
            "identificats_vs_anonims": {
                "identificats": identificats_count,
                "anonims": anonims_count,
            },
            "franges_edat": franges_edat,
            "top_patologies": [{"nom": k, "total": v} for k, v in top_patologies],
            "top_alergies": [{"nom": k, "total": v} for k, v in top_alergies],
            "recepta_vs_otc": {
                "amb_recepta": amb_recepta_count,
                "sense_recepta": sense_recepta_count,
            },
            "taxa_venda_creuada": taxa_venda_creuada,
            "venda_creuada_total": venda_creuada_count,
            "franges_horaries": franges_horaries,
            "top_medicaments": top_medicaments,
        },
    }


@app.post("/api/farmacia/cua/{comanda_id}/aprovar-i-dispensar")
def aprovar_i_dispensar_incidencia(comanda_id: int, db: Session = Depends(get_db)):
    """Un sol clic del farmacèutic: valida la incidència i ordena al robot dispensar a l'instant."""
    if ESTAT_FARMACIA["robot_bloquejat"]:
        raise HTTPException(status_code=400, detail="El robot está bloqueado. Libéralo antes de dispensar.")
    c = db.query(ComandaCua).filter(ComandaCua.id == comanda_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    items_list = json.loads(c.items_json) if c.items_json else []
    moviments = executar_extraccio_fefo(db, items_list, c.dni_nie, c.origen, c.codi_qr)
    c.validada_farmaceutic = True
    c.estat = "Dispensada"
    c.moviments_json = json.dumps(moviments, ensure_ascii=False)
    db.commit()
    return {"ok": True, "moviments": moviments}


@app.post("/api/farmacia/cua/{comanda_id}/rebutjar")
def rebutjar_comanda_guardia(comanda_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    c = db.query(ComandaCua).filter(ComandaCua.id == comanda_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada.")
    c.estat = "Rebutjada"
    c.motiu_rebuig = payload.get("motiu", "Sustituido por alternativa segura en mostrador.")
    db.commit()
    return {"ok": True}


@app.post("/api/farmacia/lots/{lot_id}/reabastir")
def reabastir_lot(lot_id: int, payload: dict = Body(...), db: Session = Depends(get_db)):
    lot = db.query(LotInventari).filter(LotInventari.id == lot_id).first()
    if not lot:
        raise HTTPException(status_code=404, detail="Lot no trobat.")
    quantitat = int(payload.get("quantitat_afegida", 20))
    lot.quantitat += max(1, quantitat)
    db.commit()
    return {"ok": True, "nova_quantitat": lot.quantitat}


if os.path.isdir("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")