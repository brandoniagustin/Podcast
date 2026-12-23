"""Agenda económica para la cinta del Panel: baja el calendario de difusión del INDEC (PDF por semestre),
se queda con los datos más relevantes y guarda data/agenda.json. Si el INDEC no responde o el PDF cambia de
formato, conserva lo que ya había: nunca deja la cinta vacía."""
import io, json, os, re, unicodedata
from datetime import date
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "data", "agenda.json")
URL = "https://www.indec.gob.ar/ftp/cuadros/publicaciones/calendario_{s}sem{a}.pdf"
UA = {"User-Agent": "Mozilla/5.0 (mercadocontado.com.ar)"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = r"(LU|MA|MI|JU|VI|SA|DO)"

# (palabras a buscar en el título del INDEC, nombre corto para la cinta). El orden importa: gana la primera que coincide.
RELEVANTES = [
    ("indice de precios al consumidor", "Inflación de {mes} (IPC)"),
    ("estimador mensual de actividad economica", "Actividad económica (EMAE)"),
    ("intercambio comercial argentino", "Balanza comercial"),
    ("indice de salarios", "Índice de salarios"),
    ("produccion industrial manufacturero", "Producción industrial (IPI)"),
    ("mercado de trabajo. tasas", "Desempleo (mercado de trabajo)"),
    ("informe de avance del nivel de actividad", "PBI (informe de avance)"),
    ("balanza de pagos", "Balanza de pagos"),
    ("incidencia de la pobreza", "Pobreza e indigencia"),
    ("distribucion del ingreso", "Distribución del ingreso (EPH)"),
]


def sin_tildes(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def periodo(titulo):
    """'… Noviembre de 2026' -> ('noviembre', 'noviembre'); '… Tercer trimestre de 2026' -> (None, '3er trimestre')."""
    t = sin_tildes(titulo)
    m = re.search(r"\b(" + "|".join(MESES) + r") de (\d{4})", t)
    if m:
        return m.group(1), m.group(1)
    for n, c in (("primer", "1er"), ("segundo", "2do"), ("tercer", "3er"), ("cuarto", "4to")):
        if f"{n} trimestre" in t: return None, f"{c} trimestre"
        if f"{n} semestre" in t: return None, f"{c} semestre"
    return None, ""


def leer_pdf(s, a):
    r = requests.get(URL.format(s=s, a=a), headers=UA, timeout=60)
    if r.status_code != 200 or r.content[:4] != b"%PDF":
        return []
    from pypdf import PdfReader
    texto = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r.content)).pages)
    return parsear(texto, s, a)


def parsear(texto, s, a):
    out, mes, dia = [], None, None
    for linea in texto.splitlines():
        linea = " ".join(linea.split())
        if not linea: continue
        t = sin_tildes(linea)
        cab = re.match(r"^(" + "|".join(MESES) + r")(\s+(de\s+)?\d{4})?$", t)
        if cab:   # encabezado de mes
            mes, dia = MESES.index(cab.group(1)) + 1, None
            continue
        m = re.match(r"^(\d{1,2})\s*" + DIAS + r"?\s*(.*)$", linea)   # "14 JU Índice…", "14 JU" o "14" solo en su línea
        if m and int(m.group(1)) <= 31 and (m.group(2) or not m.group(3)):
            dia, linea = int(m.group(1)), m.group(3)
        elif re.match(r"^" + DIAS + r"$", linea):   # el día de la semana quedó solo en su línea
            continue
        if mes and dia and linea:
            out.append((mes, dia, linea))
    # el semestre define el año de cada mes (los PDF del 2do semestre a veces incluyen enero del año siguiente)
    datos = []
    for mes, dia, titulo in out:
        anio = a + 1 if (s == 2 and mes <= 6) else a
        try:
            f = date(anio, mes, dia).isoformat()
        except ValueError:
            continue
        tt = sin_tildes(titulo)
        for clave, corto in RELEVANTES:
            if clave in tt:
                mref, per = periodo(titulo)
                if "{mes}" in corto:
                    if not mref: break
                    corto, per = corto.format(mes=mref), ""
                datos.append({"fecha": f, "dato": corto, "periodo": per})
                break
    return datos


def main():
    hoy = date.today()
    previo = {}
    try:
        previo = json.load(open(SALIDA, encoding="utf-8"))
    except Exception:
        pass
    sem = 1 if hoy.month <= 6 else 2
    pedidos = [(sem, hoy.year), (2, hoy.year) if sem == 1 else (1, hoy.year + 1)]
    nuevos = []
    for s, a in pedidos:
        try:
            d = leer_pdf(s, a)
            print(f"INDEC {s}° semestre {a}: {len(d)} datos")
            nuevos += d
        except Exception as e:
            print(f"INDEC {s}° semestre {a}:", e)
    if len(nuevos) < 5:
        print("Agenda: no se pudo leer el calendario; se mantiene la anterior")
        return
    junto = {(x["fecha"], x["dato"]): x for x in (previo.get("datos") or []) + nuevos}
    datos = sorted((x for x in junto.values() if x["fecha"] >= (hoy.replace(day=1)).isoformat()), key=lambda x: (x["fecha"], x["dato"]))
    os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
    json.dump({"fuente": "Calendario de difusión del INDEC", "hora": "16 h", "actualizado": hoy.isoformat(), "datos": datos},
              open(SALIDA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Agenda: {len(datos)} datos guardados")


if __name__ == "__main__":
    main()
