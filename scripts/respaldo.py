"""Copia propia de los datos de ArgentinaDatos que usa la solapa Pesos (plazo fijo por banco y FCI money market).
Si ArgentinaDatos deja de responder, la página lee esta copia del último día. Si la descarga falla, deja la copia anterior."""
import json, os
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = "https://api.argentinadatos.com/v1/finanzas/"
UA = {"User-Agent": "Mozilla/5.0 (mercadocontado.com.ar)"}
AHORA = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).isoformat(timespec="minutes")


def bajar(ruta):
    r = requests.get(AD + ruta, headers=UA, timeout=60)
    r.raise_for_status()
    return r.json()


def guardar(nombre, datos):
    ruta = os.path.join(RAIZ, "data", nombre)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    json.dump(datos, open(ruta, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"Respaldo {nombre}: guardado")


def main():
    try:
        pf = bajar("tasas/plazoFijo")
        if isinstance(pf, list) and len(pf) >= 5:
            guardar("plazofijo.json", {"actualizado": AHORA, "datos": pf})
        else:
            print("Respaldo plazo fijo: respuesta vacía, se mantiene la copia anterior")
    except Exception as e:
        print("Respaldo plazo fijo:", e)
    try:
        campos = ("fondo", "fecha", "vcp", "patrimonio")
        u, p = bajar("fci/mercadoDinero/ultimo"), bajar("fci/mercadoDinero/penultimo")
        corto = lambda L: [{k: x.get(k) for k in campos} for x in L if x.get("vcp")]
        if len(u) >= 20 and len(p) >= 20:
            guardar("fci_mm.json", {"actualizado": AHORA, "ultimo": corto(u), "penultimo": corto(p)})
        else:
            print("Respaldo FCI: respuesta incompleta, se mantiene la copia anterior")
    except Exception as e:
        print("Respaldo FCI:", e)


if __name__ == "__main__":
    main()
