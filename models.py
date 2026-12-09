from sqlalchemy import create_engine, Column, Integer, String, Float, Boolean, DateTime, Text, text
from sqlalchemy.orm import declarative_base, sessionmaker
from datetime import datetime

DATABASE_URL = "sqlite:///./apotheka_v2.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class Usuari(Base):
    __tablename__ = "usuaris"

    dni_nie = Column(String, primary_key=True, index=True)
    nom_complet = Column(String, nullable=False)
    edat = Column(Integer, nullable=False)
    password_hash = Column(String, nullable=False)
    empremta_token = Column(String, unique=True, nullable=True, index=True)
    alergies = Column(String, default="")
    patologies = Column(String, default="")
    medicacio_habitual = Column(String, default="")
    data_registre = Column(DateTime, default=datetime.now)


class Medicament(Base):
    __tablename__ = "medicaments"

    cn = Column(String, primary_key=True, index=True)
    nregistro = Column(String, index=True)
    nom_oficial = Column(String, nullable=False)
    principi_actiu = Column(String, nullable=False)
    laboratori = Column(String, default="")
    categoria = Column(String, default="General")
    requereix_recepta = Column(Boolean, default=False)
    url_foto = Column(String, default="")
    url_prospecte = Column(String, default="")
    preu = Column(Float, default=6.50)
    limit_unitats_venda = Column(Integer, default=2)
    contraindicacions = Column(String, default="")
    recomanacio_creuada_cn = Column(String, nullable=True)


class LotInventari(Base):
    __tablename__ = "lots_inventari"

    id = Column(Integer, primary_key=True, index=True)
    cn = Column(String, index=True)
    codi_lot = Column(String, nullable=False)
    data_caducitat = Column(String, nullable=False)
    quantitat = Column(Integer, default=0)
    canal_robot = Column(String, default="A-01")


class ReceptaQR(Base):
    __tablename__ = "receptes_qr"

    codi_qr = Column(String, primary_key=True, index=True)
    dni_nie = Column(String, index=True)
    pacient_nom = Column(String, default="")
    cn = Column(String, nullable=True)
    quantitat_prescrita = Column(Integer, default=1)
    pauta = Column(String, default="Segons indicació mèdica")
    items_json = Column(Text, default="[]")
    dispensada = Column(Boolean, default=False)
    data_emissio = Column(DateTime, default=datetime.now)


class RegistreDispensacio(Base):
    __tablename__ = "registre_dispensacions"

    id = Column(Integer, primary_key=True, index=True)
    data_hora = Column(DateTime, default=datetime.now)
    dni_nie = Column(String)
    cn = Column(String)
    nom_medicament = Column(String)
    codi_lot = Column(String)
    data_caducitat = Column(String)
    quantitat = Column(Integer)
    tipus_venda = Column(String)


class CatalegClinic(Base):
    __tablename__ = "cataleg_clinic"

    id = Column(Integer, primary_key=True, index=True)
    tipus = Column(String, index=True)
    nom_visible = Column(String, nullable=False)
    clau_clinica = Column(String, nullable=False)


class ComandaCua(Base):
    __tablename__ = "cua_comandes"

    id = Column(Integer, primary_key=True, index=True)
    data_hora = Column(DateTime, default=datetime.now)
    origen = Column(String, default="Taulell / 24-7")
    dni_nie = Column(String, default="ANÓNIMO")
    codi_qr = Column(String, nullable=True)
    items_json = Column(Text, nullable=False)
    import_total = Column(Float, default=0.0)
    te_venda_creuada = Column(Boolean, default=False)
    requereix_validacio = Column(Boolean, default=False)
    validada_farmaceutic = Column(Boolean, default=True)
    estat = Column(String, default="Pendent")
    motiu_rebuig = Column(String, nullable=True)
    moviments_json = Column(Text, nullable=True)


def init_db():
    Base.metadata.create_all(bind=engine)
    # Migració segura per afegir columnes noves a receptes_qr si la BD ja existia
    with engine.begin() as conn:
        cols = [row[1] for row in conn.execute(text("PRAGMA table_info(receptes_qr)")).fetchall()]
        if "pacient_nom" not in cols:
            conn.execute(text("ALTER TABLE receptes_qr ADD COLUMN pacient_nom VARCHAR DEFAULT ''"))
        if "items_json" not in cols:
            conn.execute(text("ALTER TABLE receptes_qr ADD COLUMN items_json TEXT DEFAULT '[]'"))