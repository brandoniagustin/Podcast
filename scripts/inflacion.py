"""Inflación (IPC) directo del INDEC, apenas se publica (16 h), sin esperar a que la cargue el BCRA.
Lee la serie oficial serie_ipc_divisiones.csv y guarda data/inflacion.json con el último mes:
mensual, interanual y núcleo (nacional). Si el INDEC no responde, deja el archivo como estaba.
Sin argumentos solo corre los días que la agenda marca IPC; con --siempre corre igual."""
import csv, io, json, os, sys
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "data", "inflacion.json")
AGENDA = os.path.join(RAIZ, "data", "agenda.json")
URL = "https://www.indec.gob.ar/ftp/cuadros/economia/serie_ipc_divisiones.csv"
UA = {"User-Agent": "Mozilla/5.0 (mercadocontado.com.ar)"}
HOY = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date().isoformat()


def leer(ruta):
    try:
        return json.load(open(ruta, encoding="utf-8"))
    except Exception:
        return None


def num(x):
    try:
        return float(x.replace(",", "."))
    except Exception:
        return None


def dia_de_ipc():
    A = leer(AGENDA) or {}
    return any(x.get("fecha") == HOY and "IPC" in x.get("dato", "") for x in A.get("datos") or [])


def main():
    previo = leer(SALIDA) or {}
    if "--siempre" not in sys.argv and previo and not dia_de_ipc():
        print("Inflación: hoy no publica el INDEC")
        return
    r = requests.get(URL, headers=UA, timeout=60)
    r.raise_for_status()
    filas = list(csv.DictReader(io.StringIO(r.content.decode("latin-1")), delimiter=";"))
    nac = [f for f in filas if (f.get("Region") or "").strip() == "Nacional"]
    gral = sorted((f for f in nac if f["Codigo"].strip() == "0"), key=lambda f: f["Periodo"])
    if not gral:
        print("Inflación: el CSV del INDEC no trae el nivel general; se mantiene el anterior")
        return
    u = gral[-1]
    per = u["Periodo"].strip()                       # 202612
    nucleo = next((num(f["v_m_IPC"]) for f in nac if f["Codigo"].strip().lower().startswith("n") and f["Periodo"].strip() == per), None)
    dato = {"periodo": f"{per[:4]}-{per[4:6]}", "mensual": num(u["v_m_IPC"]), "interanual": num(u["v_i_a_IPC"]), "nucleo": nucleo,
            "fuente": "INDEC", "hora": "16 h"}
    if dato["mensual"] is None:
        print("Inflación: dato mensual vacío; se mantiene el anterior")
        return
    if previo.get("periodo") == dato["periodo"]:
        dato["publicado"] = previo.get("publicado")      # el mismo mes: conserva el día en que salió
    else:
        dato["publicado"] = HOY                          # mes nuevo: salió hoy
    if dato == previo:
        print(f"Inflación: sin novedades ({dato['periodo']} {dato['mensual']}%)")
        return
    os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
    json.dump(dato, open(SALIDA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Inflación guardada:", dato)


if __name__ == "__main__":
    main()
