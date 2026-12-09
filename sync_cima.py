import re
import hashlib
import xml.etree.ElementTree as ET
import requests
from datetime import datetime, timedelta
from models import (
    init_db, SessionLocal, Medicament, LotInventari,
    Usuari, CatalegClinic
)

CIMA_BASE = "https://cima.aemps.es/cima/rest"
MEDLINE_ES_API = "https://wsearch.nlm.nih.gov/ws/query"


def hash_password(pwd: str) -> str:
    return hashlib.sha256(pwd.encode("utf-8")).hexdigest()


def netejar_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


def classificar_medicament_automaticament(nom: str, principi: str) -> tuple:
    """Assigna categoria comercial, contraindicacions clíniques i preu orientatiu segons nom i principi actiu."""
    text = f"{nom} {principi}".lower()

    if any(k in text for k in ["ibuprofeno", "dexketoprofeno", "naproxeno", "diclofenaco", "aspirina", "acetilsalicilico", "enantyum", "espidifen"]):
        return "Dolor y Fiebre", "ulcera,embarazo,hipertension,asma", 7.50
    if any(k in text for k in ["paracetamol", "gelocatil", "efferalgan", "antidol", "metamizol", "nolotil"]):
        return "Dolor y Fiebre", "higado,hepatica", 4.95
    if any(k in text for k in ["omeprazol", "esomeprazol", "pantoprazol", "almagato", "almax", "gaviscon", "loperamida", "fortasec", "famotidina", "simeticona", "aerored", "plantaben", "duphalac"]):
        return "Digestivo", "", 6.80
    if any(k in text for k in ["frenadol", "couldina", "bisolvon", "fluimucil", "acetilcisteina", "ambroxol", "dextrometorfano", "strepsils", "angileptol", "lizipaina", "flutox", "respir", "oximetazolina"]):
        return "Resfriado y Gripe", "hipertension,glaucoma", 8.60
    if any(k in text for k in ["loratadina", "cetirizina", "ebastina", "bilastina", "desloratadina", "reactine", "polaramine", "levocabastina"]):
        return "Alergias", "embarazo", 5.90
    if any(k in text for k in ["colirio", "carmelosa", "lagrima", "otico", "audispray", "rhinomer", "nasal"]):
        return "Cuidado Ocular y Nasal", "", 7.10
    if any(k in text for k in ["crema", "pomada", "gel", "cutanea", "clotrimazol", "canesten", "bactroban", "betadine", "cristalmina", "clorhexidina", "fenistil", "bepanthol"]):
        return "Dermatología y Botiquín", "", 6.40

    return "Otros Medicamentos", "", 6.50


def descarregar_patologies_espanyol_api(db):
    print("🌐 Descargando catálogo oficial de enfermedades en español (MedlinePlus NIH API)...")
    consultes = [
        "arritmia", "hipertension", "diabetes", "asma", "ulcera", "gastritis",
        "hepatitis", "higado", "renal", "epilepsia", "migrana", "glaucoma", "anemia",
        "artritis", "tiroides", "embarazo", "lactancia", "corazon", "bronquitis",
        "dermatitis", "psoriasis", "crohn", "colitis", "trombosis", "colesterol",
        "osteoporosis", "parkinson", "alzheimer", "ansiedad", "depresion", "insomnio",
        "alergia", "infeccion", "cancer", "coagulacion", "prostata", "vertigo"
    ]
    vistos = set()
    total = 0

    for terme in consultes:
        try:
            resp = requests.get(
                MEDLINE_ES_API,
                params={"db": "healthTopicsSpanish", "term": terme, "retmax": 25},
                timeout=8
            )
            if resp.status_code == 200:
                root = ET.fromstring(resp.text)
                for doc in root.findall(".//document"):
                    title_el = doc.find("./content[@name='title']")
                    if title_el is not None:
                        nom_net = netejar_html("".join(title_el.itertext()))
                        if nom_net and nom_net not in vistos:
                            clau = nom_net.lower().replace(",", "").replace(" ", "_")[:50]
                            db.add(CatalegClinic(tipus="patologia", nom_visible=nom_net, clau_clinica=clau))
                            vistos.add(nom_net)
                            total += 1
        except Exception as e:
            print(f"  ⚠️ Error MedlinePlus ({terme}): {e}")

    db.commit()
    print(f"  ✅ {total} patologías oficiales en español indexadas.")


def descarregar_medicaments_i_alergies_cima(db):
    print("🌐 Descargando catálogo clínico de principios activos y excipientes desde CIMA (AEMPS)...")
    vistos_meds = set()
    vistos_alergies = set()
    total_meds = 0
    total_alergies = 0

    for pagina in range(1, 15):
        try:
            resp = requests.get(
                f"{CIMA_BASE}/medicamentos",
                params={"comerc": 1, "pagina": pagina},
                timeout=8
            )
            if resp.status_code == 200:
                for med in resp.json().get("resultados", []):
                    nom_oficial = med.get("nombre", "").strip()
                    nreg = med.get("nregistro", "")
                    if nom_oficial and nom_oficial not in vistos_meds:
                        clau_med = nom_oficial.split()[0].lower()
                        db.add(CatalegClinic(tipus="medicacio", nom_visible=nom_oficial, clau_clinica=clau_med))
                        vistos_meds.add(nom_oficial)
                        total_meds += 1

                    if nreg and total_meds % 4 == 0:
                        det = requests.get(f"{CIMA_BASE}/medicamento", params={"nregistro": nreg}, timeout=6).json()
                        for pa in det.get("principiosActivos", []):
                            nom_pa = pa.get("nombre", "").strip().capitalize()
                            if nom_pa and nom_pa not in vistos_alergies:
                                db.add(CatalegClinic(
                                    tipus="alergia",
                                    nom_visible=f"Alergia a principio activo: {nom_pa}",
                                    clau_clinica=nom_pa.lower().split()[0]
                                ))
                                vistos_alergies.add(nom_pa)
                                total_alergies += 1
                        for exc in det.get("excipientes", []):
                            nom_exc = exc.get("nombre", "").strip().capitalize()
                            if nom_exc and nom_exc not in vistos_alergies:
                                db.add(CatalegClinic(
                                    tipus="alergia",
                                    nom_visible=f"Intolerancia / Alergia a excipiente: {nom_exc}",
                                    clau_clinica=nom_exc.lower().split()[0]
                                ))
                                vistos_alergies.add(nom_exc)
                                total_alergies += 1
        except Exception:
            continue

    db.commit()
    print(f"  ✅ {total_meds} medicamentos indexados en historial clínico.")
    print(f"  ✅ {total_alergies} principios activos y excipientes indexados.")


def cercar_medicaments_cima_temps_real(query: str, limit: int = 12) -> list:
    try:
        resp = requests.get(f"{CIMA_BASE}/medicamentos", params={"nombre": query}, timeout=4)
        if resp.status_code == 200:
            return resp.json().get("resultados", [])[:limit]
    except Exception:
        pass
    return []


def cercar_malalties_espanyol_temps_real(query: str, limit: int = 12) -> list:
    resultats = []
    try:
        resp = requests.get(
            MEDLINE_ES_API,
            params={"db": "healthTopicsSpanish", "term": query, "retmax": limit},
            timeout=4
        )
        if resp.status_code == 200:
            root = ET.fromstring(resp.text)
            for doc in root.findall(".//document"):
                title_el = doc.find("./content[@name='title']")
                if title_el is not None:
                    nom_net = netejar_html("".join(title_el.itertext()))
                    if nom_net:
                        resultats.append(nom_net)
    except Exception:
        pass
    return resultats


def carregar_cataleg_massiu_quiosc(db):
    """Descarga dinámica de medicamentos OTC (receta=0) y con receta (receta=1) desde CIMA AEMPS."""
    avui = datetime.now()
    existents = {m.cn for m in db.query(Medicament.cn).all()}
    nous_meds = []
    nous_lots = []

    print("🌐 Descargando catálogo oficial de medicamentos SIN RECETA (receta=0) desde CIMA AEMPS...")
    total_otc_nous = 0
    for pagina in range(1, 25):
        try:
            resp = requests.get(
                f"{CIMA_BASE}/medicamentos",
                params={"comerc": 1, "receta": 0, "pagina": pagina},
                timeout=8
            )
            if resp.status_code != 200:
                break
            resultats = resp.json().get("resultados", [])
            if not resultats:
                break

            for item in resultats:
                nreg = str(item.get("nregistro", "")).strip()
                if not nreg or nreg in existents:
                    continue
                if item.get("receta") is True:
                    continue

                nom_oficial = item.get("nombre", "").strip()
                laboratori = item.get("labtitular", "Laboratorio Autorizado")
                vies = [v.get("nombre", "") for v in item.get("viasAdministracion", [])]
                principi_str = ", ".join(vies) if vies else nom_oficial.split()[0]
                fotos = item.get("fotos", [])
                url_foto = fotos[0]["url"] if fotos else ""
                docs = item.get("docs", [])
                url_prospecte = next((d["urlHtml"] for d in docs if d.get("tipo") == 2 and d.get("urlHtml")), "")

                cat, contra, preu_base = classificar_medicament_automaticament(nom_oficial, principi_str)

                nous_meds.append(Medicament(
                    cn=nreg, nregistro=nreg, nom_oficial=nom_oficial,
                    principi_actiu=principi_str, laboratori=laboratori,
                    categoria=cat, requereix_recepta=False,
                    url_foto=url_foto, url_prospecte=url_prospecte,
                    preu=preu_base, limit_unitats_venda=2,
                    contraindicacions=contra
                ))
                nous_lots.append(
                    LotInventari(
                        cn=nreg,
                        codi_lot=f"LOT-CIMA-{nreg}",
                        data_caducitat=(avui + timedelta(days=365)).strftime("%Y-%m-%d"),
                        quantitat=15,
                        canal_robot=f"R-{(total_otc_nous % 40) + 1:02d}"
                    )
                )
                existents.add(nreg)
                total_otc_nous += 1
        except Exception as e:
            print(f"  ⚠️ Error en página {pagina} de CIMA OTC: {e}")
            break

    print(f"  ✅ {total_otc_nous} medicamentos OTC oficiales añadidos desde CIMA AEMPS.")

    print("🌐 Descargando catálogo oficial de medicamentos CON RECETA MÉDICA (receta=1) desde CIMA AEMPS...")
    total_rx_nous = 0
    for pagina in range(1, 12):
        try:
            resp = requests.get(
                f"{CIMA_BASE}/medicamentos",
                params={"comerc": 1, "receta": 1, "pagina": pagina},
                timeout=8
            )
            if resp.status_code != 200:
                break
            resultats = resp.json().get("resultados", [])
            if not resultats:
                break

            for item in resultats:
                nreg = str(item.get("nregistro", "")).strip()
                if not nreg or nreg in existents:
                    continue

                nom_oficial = item.get("nombre", "").strip()
                laboratori = item.get("labtitular", "Laboratorio Autorizado")
                vies = [v.get("nombre", "") for v in item.get("viasAdministracion", [])]
                principi_str = ", ".join(vies) if vies else nom_oficial.split()[0]
                fotos = item.get("fotos", [])
                url_foto = fotos[0]["url"] if fotos else ""
                docs = item.get("docs", [])
                url_prospecte = next((d["urlHtml"] for d in docs if d.get("tipo") == 2 and d.get("urlHtml")), "")

                _, contra, preu_base = classificar_medicament_automaticament(nom_oficial, principi_str)
                if any(p in nom_oficial.lower() for p in ["amoxicilina", "augmentine", "penicilina", "ampicilina"]):
                    contra = "penicilina,amoxicilina"

                nous_meds.append(Medicament(
                    cn=nreg, nregistro=nreg, nom_oficial=nom_oficial,
                    principi_actiu=principi_str, laboratori=laboratori,
                    categoria="Prescripción Médica", requereix_recepta=True,
                    url_foto=url_foto, url_prospecte=url_prospecte,
                    preu=preu_base, limit_unitats_venda=1,
                    contraindicacions=contra
                ))
                nous_lots.append(
                    LotInventari(
                        cn=nreg,
                        codi_lot=f"LOT-RX-{nreg}",
                        data_caducitat=(avui + timedelta(days=365)).strftime("%Y-%m-%d"),
                        quantitat=12,
                        canal_robot=f"RX-{(total_rx_nous % 20) + 1:02d}"
                    )
                )
                existents.add(nreg)
                total_rx_nous += 1
        except Exception:
            break

    print(f"  ✅ {total_rx_nous} medicamentos con receta médica añadidos.")

    if nous_meds:
        db.add_all(nous_meds)
        db.commit()
    if nous_lots:
        db.add_all(nous_lots)
        db.commit()


def descarregar_parafarmacia_massiva(db):
    """Descarga dinámica de productos de parafarmacia desde Open Beauty Facts y Open Food Facts."""
    avui = datetime.now()
    existents = {m.cn for m in db.query(Medicament.cn).all()}
    nous_meds = []
    nous_lots = []

    marques_dermofarmacia = [
        "isdin", "la roche-posay", "avene", "eucerin", "bioderma",
        "neutrogena", "vichy", "sesderma", "rilastil", "cumlaude",
        "martiderm", "a-derma", "ducray", "klorane", "uriage",
        "svr", "babe", "mustela", "suavinex", "bepanthol",
        "cristalmina", "fisiocrem", "compeed", "rhinomer", "systane", "bexident"
    ]

    print("🌐 Descargando catálogo masivo de Dermofarmacia y Botiquín (Open Beauty Facts API)...")
    total_pf_api = 0
    for marca in marques_dermofarmacia:
        try:
            resp = requests.get(
                "https://world.openbeautyfacts.org/cgi/search.pl",
                params={
                    "search_terms": marca,
                    "search_simple": 1,
                    "action": "process",
                    "json": 1,
                    "page_size": 30,
                    "fields": "code,product_name,product_name_es,brands,categories,ingredients_text_es"
                },
                headers={"User-Agent": "APOTHEKA-Kiosk-UAB/1.0"},
                timeout=8
            )
            if resp.status_code != 200:
                continue

            for p in resp.json().get("products", []):
                codi = str(p.get("code", "")).strip()
                nom = (p.get("product_name_es") or p.get("product_name") or "").strip()
                if not codi or not nom or len(nom) < 4:
                    continue

                cn_pf = f"1{abs(hash(codi)) % 90000 + 10000}"
                if cn_pf in existents:
                    continue

                brand = (p.get("brands") or marca.title()).split(",")[0].strip()
                nom_complet = nom.upper() if brand.lower() in nom.lower() else f"{brand.upper()} · {nom.upper()}"
                nom_complet = nom_complet[:95]

                ing = (p.get("ingredients_text_es") or p.get("categories") or "Fórmula dermatológica de farmacia")[:110]
                preu_est = round(6.50 + (abs(hash(cn_pf)) % 1800) / 100.0, 2)

                nous_meds.append(Medicament(
                    cn=cn_pf, nregistro=cn_pf, nom_oficial=nom_complet,
                    principi_actiu=ing, laboratori=brand,
                    categoria="Parafarmacia", requereix_recepta=False,
                    url_foto="", url_prospecte="",
                    preu=preu_est, limit_unitats_venda=4,
                    contraindicacions=""
                ))
                nous_lots.append(LotInventari(
                    cn=cn_pf, codi_lot=f"LOT-DF-{cn_pf}",
                    data_caducitat=(avui + timedelta(days=600)).strftime("%Y-%m-%d"),
                    quantitat=20, canal_robot=f"DF-{(total_pf_api % 35) + 1:02d}"
                ))
                existents.add(cn_pf)
                total_pf_api += 1
        except Exception:
            continue

    marques_suplements = [
        "aquilea", "arkopharma", "lactoflora", "blevit", "almiron",
        "epaplus", "multicentrum", "redoxon", "supradyn", "juanola"
    ]

    print("🌐 Descargando suplementos, probióticos y nutrición infantil (Open Food Facts API)...")
    for marca in marques_suplements:
        try:
            resp = requests.get(
                "https://es.openfoodfacts.org/cgi/search.pl",
                params={
                    "search_terms": marca,
                    "search_simple": 1,
                    "action": "process",
                    "json": 1,
                    "page_size": 25,
                    "fields": "code,product_name,product_name_es,brands,ingredients_text_es,allergens"
                },
                headers={"User-Agent": "APOTHEKA-Kiosk-UAB/1.0"},
                timeout=8
            )
            if resp.status_code != 200:
                continue

            for p in resp.json().get("products", []):
                codi = str(p.get("code", "")).strip()
                nom = (p.get("product_name_es") or p.get("product_name") or "").strip()
                if not codi or not nom or len(nom) < 4:
                    continue

                cn_pf = f"2{abs(hash(codi)) % 90000 + 10000}"
                if cn_pf in existents:
                    continue

                brand = (p.get("brands") or marca.title()).split(",")[0].strip()
                nom_complet = nom.upper() if brand.lower() in nom.lower() else f"{brand.upper()} · {nom.upper()}"
                nom_complet = nom_complet[:95]
                ing = (p.get("ingredients_text_es") or "Complemento alimenticio / Parafarmacia")[:110]
                allergens_raw = (p.get("allergens") or "").lower()
                contras = []
                if "milk" in allergens_raw or "lact" in allergens_raw or "leche" in allergens_raw:
                    contras.append("lactosa")
                if "gluten" in allergens_raw or "wheat" in allergens_raw or "trigo" in allergens_raw:
                    contras.append("gluten")
                if "soy" in allergens_raw or "soja" in allergens_raw:
                    contras.append("soja")

                preu_est = round(7.90 + (abs(hash(cn_pf)) % 1500) / 100.0, 2)

                nous_meds.append(Medicament(
                    cn=cn_pf, nregistro=cn_pf, nom_oficial=nom_complet,
                    principi_actiu=ing, laboratori=brand,
                    categoria="Parafarmacia", requereix_recepta=False,
                    url_foto="", url_prospecte="",
                    preu=preu_est, limit_unitats_venda=4,
                    contraindicacions=",".join(contras)
                ))
                nous_lots.append(LotInventari(
                    cn=cn_pf, codi_lot=f"LOT-SUP-{cn_pf}",
                    data_caducitat=(avui + timedelta(days=480)).strftime("%Y-%m-%d"),
                    quantitat=20, canal_robot=f"SP-{(total_pf_api % 35) + 1:02d}"
                ))
                existents.add(cn_pf)
                total_pf_api += 1
        except Exception:
            continue

    if nous_meds:
        db.add_all(nous_meds)
        db.commit()
    if nous_lots:
        db.add_all(nous_lots)
        db.commit()

    print(f"  ✅ {len(nous_meds)} productos dinámicos de Parafarmacia añadidos a la base de datos.")


def executar_sincronitzacio_completa():
    print("🔄 Inicializando base de datos APOTHEKA...")
    init_db()
    db = SessionLocal()

    if db.query(CatalegClinic).count() == 0:
        descarregar_patologies_espanyol_api(db)
        descarregar_medicaments_i_alergies_cima(db)

    if db.query(Medicament).filter(Medicament.categoria != "Parafarmacia").count() < 50:
        carregar_cataleg_massiu_quiosc(db)

    if db.query(Medicament).filter_by(categoria="Parafarmacia").count() < 20:
        descarregar_parafarmacia_massiva(db)

    if db.query(Usuari).count() == 0:
        db.add_all([
            Usuari(dni_nie="12345678A", nom_complet="Marc Puig Soler", edat=42, password_hash=hash_password("1234"), empremta_token="FP-12345678A", alergies="penicilina,amoxicilina", patologies="", medicacio_habitual=""),
            Usuari(dni_nie="87654321B", nom_complet="Laia Martínez Roca", edat=33, password_hash=hash_password("1234"), empremta_token="FP-87654321B", alergies="", patologies="embarazo", medicacio_habitual=""),
            Usuari(dni_nie="X1234567C", nom_complet="Josep Gómez Vidal", edat=67, password_hash=hash_password("1234"), empremta_token="FP-X1234567C", alergies="", patologies="hipertension,ulcera,arritmia", medicacio_habitual="enalapril"),
            Usuari(dni_nie="45678912D", nom_complet="Clara Serra Pons", edat=26, password_hash=hash_password("1234"), empremta_token="FP-45678912D", alergies="", patologies="", medicacio_habitual=""),
        ])
        db.commit()

    db.close()
    print("🎉 Base de datos APOTHEKA completa y lista!")


if __name__ == "__main__":
    executar_sincronitzacio_completa()