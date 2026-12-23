"""Otros datos del INDEC el día que se publican (16 h): actividad económica (EMAE) y balanza comercial (ICA).
Lee las planillas oficiales del INDEC y guarda data/indec.json. Si algo falla, deja lo que había.
Sin argumentos solo corre los días que la agenda marca alguno de estos datos; con --siempre corre igual."""
import json, os, re, sys
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "data", "indec.json")
AGENDA = os.path.join(RAIZ, "data", "agenda.json")
BASE = "https://www.indec.gob.ar/ftp/cuadros/economia/"
UA = {"User-Agent": "Mozilla/5.0 (mercadocontado.com.ar)"}
HOY = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date().isoformat()
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

# clave: (planilla, nombre en la agenda, {campo: columna}) — columnas contadas desde 0 (A = 0)
FUENTES = {
    # EMAE: A año, B mes, C índice original, D var. interanual, E desestacionalizado, F var. mensual desest.
    "emae": ("sh_emae_mensual_base2004.xls", "EMAE", {"ia": 3, "mm": 5}),
    # Balanza: A año, B mes, C expo, E var. expo, H impo, J var. impo, M saldo (millones de US$)
    "ica": ("balanmensual.xls", "Balanza comercial", {"expo": 2, "expo_ia": 4, "impo": 7, "impo_ia": 9, "saldo": 12}),
}


def leer(ruta):
    try:
        return json.load(open(ruta, encoding="utf-8"))
    except Exception:
        return None


def num(x):
    if isinstance(x, (int, float)): return float(x)
    try:
        return float(str(x).replace(",", "."))
    except Exception:
        return None


def ultimo(filas, cols):
    """filas: listas de celdas. Devuelve (periodo 'AAAA-MM', {campo: valor}) de la última fila con datos."""
    anio, res = None, None
    for f in filas:
        f = list(f) + [""] * 20
        m = re.match(r"^\s*(\d{4})", str(f[0]).replace(".0", ""))
        if m: anio = int(m.group(1))
        mes = str(f[1]).strip().lower()
        if anio and mes in MESES:
            vals = {k: num(f[c]) for k, c in cols.items()}
            if all(v is not None for v in vals.values()):
                res = (f"{anio}-{MESES.index(mes) + 1:02d}", vals)
    return res


def planilla(nombre):
    import xlrd
    r = requests.get(BASE + nombre, headers=UA, timeout=60)
    r.raise_for_status()
    hoja = xlrd.open_workbook(file_contents=r.content).sheet_by_index(0)
    return [hoja.row_values(i) for i in range(hoja.nrows)]


def main():
    previo = leer(SALIDA) or {}
    agenda = [x.get("dato", "") for x in (leer(AGENDA) or {}).get("datos") or [] if x.get("fecha") == HOY]
    nuevo = dict(previo)
    for clave, (archivo, en_agenda, cols) in FUENTES.items():
        if "--siempre" not in sys.argv and clave in previo and not any(en_agenda in d for d in agenda):
            continue
        try:
            u = ultimo(planilla(archivo), cols)
        except Exception as e:
            print(f"INDEC {clave}:", e); continue
        if not u:
            print(f"INDEC {clave}: no se encontró el último dato"); continue
        per, vals = u
        ant = previo.get(clave) or {}
        nuevo[clave] = {"periodo": per, **{k: round(v, 2) for k, v in vals.items()},
                        "publicado": ant.get("publicado") if ant.get("periodo") == per else HOY}
        print(f"INDEC {clave}:", nuevo[clave])
    if nuevo != previo:
        os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
        json.dump(nuevo, open(SALIDA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("INDEC: datos guardados")


if __name__ == "__main__":
    main()
