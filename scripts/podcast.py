"""Podcast diario "Mercado Contado": arma el guion con los datos del Panel, lo graba con la voz
argentina de Microsoft (Tomás, es-AR) y le pone campanita de apertura y de cierre.

Publica en el repo:
  episodios/AAAA-MM-DD.mp3   cada episodio (se guardan los últimos MAX_EPISODIOS)
  ultimo.mp3                 copia del episodio más reciente (lo usa el Panel)
  episodios.json             lista con fecha, título, duración y guion
  feed.xml                   feed RSS para suscribirse desde apps de podcast

Uso:  python scripts/podcast.py            (solo si hubo rueda hoy)
      python scripts/podcast.py --forzar   (genera igual, con los últimos datos)
      python scripts/podcast.py --solo-guion   (imprime el guion y no graba)
"""
import asyncio, json, os, re, shutil, subprocess, sys, wave
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime

import numpy as np
import requests
from num2words import num2words

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = "https://raw.githubusercontent.com/brandoniagustin"
SITIO = "https://mercadocontado.com.ar"
VOZ = os.environ.get("PODCAST_VOZ", "es-AR-TomasNeural")
VELOCIDAD = os.environ.get("PODCAST_VELOCIDAD", "+15%")
MAX_EPISODIOS = 30
AR = timezone(timedelta(hours=-3))
HOY = datetime.now(AR).date()
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (podcast Mercado Contado)"

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
EMPRESAS = {
    "GGAL": "Grupo Galicia", "YPFD": "YPF", "PAMP": "Pampa Energía", "BMA": "Banco Macro", "BBAR": "BBVA", "TXAR": "Ternium",
    "ALUA": "Aluar", "CEPU": "Central Puerto", "TGSU2": "Transportadora de Gas del Sur", "TGNO4": "Transportadora de Gas del Norte",
    "TECO2": "Telecom", "EDN": "Edenor", "METR": "Metrogas", "LOMA": "Loma Negra", "CRES": "Cresud", "SUPV": "Supervielle",
    "BYMA": "BYMA", "COME": "Sociedad Comercial del Plata", "VALO": "Grupo Financiero Valores", "TRAN": "Transener",
    "ECOG": "Ecogas", "IRSA": "IRSA", "MIRG": "Mirgor", "HARG": "Holcim", "CVH": "Cablevisión", "BHIP": "Banco Hipotecario",
    "MOLA": "Molinos Agro", "MOLI": "Molinos Río de la Plata", "A3": "A3 Mercados", "CGPA2": "Camuzzi Gas Pampeana", "AGRO": "Agrometal",
    "BPAT": "Banco Patagonia", "CAPX": "Capex", "CELU": "Celulosa Argentina", "DGCU2": "Distribuidora de Gas Cuyana", "GCLA": "Grupo Clarín",
    "LEDE": "Ledesma", "MORI": "Morixe", "PATA": "Importadora y Exportadora de la Patagonia", "RICH": "Laboratorios Richmond",
    "SEMI": "Molinos Juan Semino", "VIST": "Vista Energy", "YPFD": "YPF", "GBAN": "Gas Natural Ban", "INVJ": "Inversora Juramento",
}


# ------------------------------------------------------------ lectura de datos
def get_json(url, **kw):
    for verificar in (True, False):          # la API del BCRA a veces falla con la cadena de certificados
        try:
            r = S.get(url, timeout=40, verify=verificar, **kw)
            if r.ok:
                return r.json()
        except requests.exceptions.SSLError:
            continue
        except Exception as e:
            print("No se pudo leer", url, e)
            return None
    return None


def repo(ruta):
    """Archivo de uno de los repos del sitio (rama main)."""
    return get_json(f"{RAW}/{ruta}")


def bcra(id_, dias=40):
    desde = (HOY - timedelta(days=dias)).isoformat()
    j = get_json(f"https://api.bcra.gob.ar/estadisticas/v4.0/monetarias/{id_}?desde={desde}&hasta={HOY}&limit=3000")
    det = ((j or {}).get("results") or [{}])[0].get("detalle") or []
    return sorted([(x["fecha"][:10], float(x["valor"])) for x in det if x.get("valor") is not None])


def cierre_guardado():
    """Foto del último cierre de BYMA guardada por el bot (data/byma_cierre.json). Se usa si hoy BYMA no tiene precios."""
    ruta = os.path.join(RAIZ, "data", "byma_cierre.json")
    try:
        return json.load(open(ruta, encoding="utf-8"))
    except Exception:
        return {}


def cauciones(dia):
    """Caución más corta operada en pesos y en dólares (BYMA). Si hoy no hubo rueda, usa la foto del último cierre.
    Devuelve {"ARS": (días, promedio, cierre), "USD": (días, promedio, cierre)}: promedio ponderado por monto (VWAP) y último operado."""
    from datetime import date as _d
    L = [x for x in byma_lista("cauciones", True, False, False)
         if (x.get("volumeAmount") or 0) > 0 and (x.get("daysToMaturity") or 0) > 0]
    base = dia
    F = cierre_guardado()
    if not L:
        L, base = F.get("cauciones") or [], F.get("fecha") or dia
    elif F.get("fecha", dia)[:10] < dia[:10]:   # BYMA a veces sigue mostrando la rueda anterior: si es idéntica a la foto guardada, hoy no hubo caución
        clave = lambda xs: sorted((x.get("symbol"), x.get("vwap"), x.get("volumeAmount")) for x in xs)
        if clave(L) == clave(F.get("cauciones") or []):
            L, base = F.get("cauciones") or [], F.get("fecha")
    if base[:10] != dia[:10]:   # sin caución hoy (24/12, 31/12 o feriado): no se repite la tasa de la rueda anterior
        print("Cauciones: hoy no operaron, no se informan."); return {}
    out = {}
    for mon in ("ARS", "USD"):
        c = [x for x in L if x.get("denominationCcy") == mon and (x.get("closingPrice") or x.get("vwap") or 0) > 0 and x.get("maturityDate")]
        if not c: continue
        x = min(c, key=lambda x: x["maturityDate"])
        dd = (_d.fromisoformat(x["maturityDate"][:10]) - _d.fromisoformat(base[:10])).days
        def pct(t):   # BYMA a veces informa la tasa como fracción (0,215 = 21,5%)
            return t * 100 if (mon == "ARS" and t < 2) or (mon == "USD" and t < 0.2) else t
        v = pct(x.get("vwap") or x.get("closingPrice"))
        c = pct(x.get("closingPrice") or x.get("vwap"))
        if dd > 0: out[mon] = (dd, v, c)
    return out


def byma_bonos(simbolos):
    url = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/public-bonds"
    out = {}
    for pg in range(1, 5):
        try:
            j = S.post(url, json={"excludeZeroPxAndQty": False, "T2": False, "T1": True, "T0": False, "page_number": pg}, timeout=40).json()
        except Exception as e:
            print("BYMA:", e)
            break
        for x in j.get("data") or []:
            if x.get("symbol") in simbolos:
                out[x["symbol"]] = x.get("trade") or x.get("closingPrice") or x.get("previousClosingPrice")
        if all(s in out for s in simbolos) or pg >= (j.get("content") or {}).get("page_count", 1):
            break
    if not any(out.values()):            # fin de semana o feriado: precios del último cierre guardado
        for x in cierre_guardado().get("bonos", []):
            if x.get("symbol") in simbolos:
                out[x["symbol"]] = x.get("trade") or x.get("closingPrice") or x.get("previousClosingPrice")
    return out


def byma_lista(ep, t0=False, t1=True, excluir=True):
    """Lista de especies de un endpoint público de BYMA (acciones, cedears)."""
    url = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/" + ep
    try:
        j = S.post(url, json={"excludeZeroPxAndQty": excluir, "T2": False, "T1": t1, "T0": t0}, timeout=40).json()
    except Exception as e:
        print("BYMA", ep, e)
        return []
    return j if isinstance(j, list) else (j.get("data") or [])


def vol_acciones():
    """Volumen en pesos de acciones: panel líder + general, contado inmediato y 24 hs."""
    tot = 0.0
    for ep in ("leading-equity", "general-equity"):
        for t0, t1 in ((True, False), (False, True)):
            tot += sum(x.get("volumeAmount") or 0 for x in byma_lista(ep, t0, t1) if x.get("denominationCcy") == "ARS")
    if not tot:                          # fin de semana o feriado: volumen del último cierre guardado
        tot = (cierre_guardado().get("acciones") or {}).get("total") or 0
    return tot


CEDEARS_NOM = {
    "AAPL": "Apple", "MSFT": "Microsoft", "NVDA": "Nvidia", "GOOGL": "Alphabet", "AMZN": "Amazon", "META": "Meta", "TSLA": "Tesla",
    "AVGO": "Broadcom", "AMD": "AMD", "INTC": "Intel", "MU": "Micron", "ORCL": "Oracle", "IBM": "IBM", "CSCO": "Cisco", "QCOM": "Qualcomm",
    "TSM": "TSMC", "ASML": "ASML", "ADBE": "Adobe", "CRM": "Salesforce", "NFLX": "Netflix", "PLTR": "Palantir", "UBER": "Uber",
    "SHOP": "Shopify", "SPOT": "Spotify", "PYPL": "PayPal", "COIN": "Coinbase", "MSTR": "Strategy", "MELI": "Mercado Libre",
    "GLOB": "Globant", "NU": "Nubank", "DESP": "Despegar", "BABA": "Alibaba", "JD": "JD punto com", "ARM": "Arm", "SMCI": "Super Micro",
    "SNOW": "Snowflake", "ABNB": "Airbnb", "TWLO": "Twilio", "HOOD": "Robinhood", "SOFI": "SoFi", "SNDK": "SanDisk", "NBIS": "Nebius",
    "CRWV": "CoreWeave", "RGTI": "Rigetti", "SATL": "Satellogic", "BB": "BlackBerry", "ONDS": "Ondas", "OKLO": "Oklo",
    "ADI": "Analog Devices", "ADP": "ADP", "AI": "C3 punto ai", "ALAB": "Astera Labs", "AMAT": "Applied Materials", "ANET": "Arista",
    "BIDU": "Baidu", "CRWD": "CrowdStrike", "DELL": "Dell", "DOCU": "DocuSign", "EBAY": "eBay", "ERIC": "Ericsson", "ETSY": "Etsy",
    "FISV": "Fiserv", "GLW": "Corning", "HPQ": "HP", "IBKR": "Interactive Brokers", "INFY": "Infosys", "KLAC": "KLA",
    "LRCX": "Lam Research", "MRVL": "Marvell", "MSI": "Motorola Solutions", "NOKA": "Nokia", "NOW": "ServiceNow", "NTES": "NetEase",
    "PANW": "Palo Alto Networks", "PATH": "UiPath", "PDD": "PDD, la dueña de Temu", "PINS": "Pinterest", "RBLX": "Roblox", "SAP": "SAP",
    "SE": "Sea Limited", "SKHY": "SK Hynix", "SNAP": "Snap", "SONY": "Sony", "SWKS": "Skyworks", "TCOM": "Trip punto com",
    "TEAM": "Atlassian", "TEM": "Tempus", "TXN": "Texas Instruments", "UPST": "Upstart", "VRSN": "Verisign", "WDC": "Western Digital",
    "XYZ": "Block", "YELP": "Yelp", "ZM": "Zoom", "CLS": "Celestica", "STNE": "StoneCo", "PAGS": "PagSeguro", "XP": "XP",
    "TRIP": "Tripadvisor", "JOYY": "JOYY", "XROX": "Xerox", "IREN": "IREN", "HUT": "Hut ocho", "RIOT": "Riot Platforms", "BMNR": "BitMine",
    "ASTS": "AST Space Mobile", "RKLB": "Rocket Lab", "SPCE": "Virgin Galactic", "SPCX": "SpaceX", "LAR": "Lithium Argentina",
    "LAC": "Lithium Americas", "MP": "MP Materials", "TV": "Televisa", "BIOX": "Bioceres", "ADGO": "Adecoagro", "AGRO": "Adecoagro",
    "CAAP": "Corporación América", "GPRK": "GeoPark", "TGS": "TGS", "TEN": "Tenaris", "TS": "Tenaris", "TXR": "Ternium",
    "ARCO": "Arcos Dorados", "JMIA": "Jumia", "NIO": "NIO", "XPEV": "XPeng", "MUX": "McEwen", "KEEL": "Keel", "ANT": "Anterix",
    "PKS": "Posco", "NG": "NovaGold", "NXE": "NexGen", "CCJ": "Cameco", "CEG": "Constellation Energy", "VST": "Vistra",
    "TLN": "Talen Energy", "GEV": "GE Vernova", "FSLR": "First Solar", "HIMS": "Hims and Hers", "DECK": "Deckers", "RACE": "Ferrari",
    "STLA": "Stellantis", "TM": "Toyota", "HMC": "Honda", "MBG": "Mercedes-Benz", "BAYN": "Bayer", "PHG": "Philips", "VOD": "Vodafone",
    "TMUS": "T-Mobile", "T": "AT and T", "VZ": "Verizon", "AMX": "América Móvil", "TIMB": "TIM", "VIV": "Telefónica Brasil",
    "JPM": "JPMorgan", "BAC": "Bank of America", "C": "Citigroup", "GS": "Goldman Sachs", "MS": "Morgan Stanley", "WFC": "Wells Fargo",
    "USB": "US Bancorp", "V": "Visa", "MA": "Mastercard", "AXP": "American Express", "BRKB": "Berkshire Hathaway",
    "SCHW": "Charles Schwab", "BX": "Blackstone", "SPGI": "S and P Global", "BNY": "BNY Mellon", "AIG": "AIG", "MRSH": "Marsh",
    "EFX": "Equifax", "HSBC": "HSBC", "SAN": "Santander", "BBV": "BBVA", "BCS": "Barclays", "ING": "ING", "LYG": "Lloyds",
    "MUFG": "Mitsubishi UFJ", "MFG": "Mizuho", "NMR": "Nomura", "KB": "KB Financial", "HDB": "HDFC Bank", "IBN": "ICICI Bank",
    "ITUB": "Itaú", "BBD": "Bradesco", "BSBR": "Santander Brasil", "AEG": "Aegon", "BBAS3": "Banco do Brasil", "B3SA3": "B3",
    "O": "Realty Income", "WELL": "Welltower", "PLD": "Prologis", "KO": "Coca-Cola", "PEP": "Pepsico", "MCD": "McDonald's",
    "WMT": "Walmart", "COST": "Costco", "NKE": "Nike", "DISN": "Disney", "DIS": "Disney", "PG": "Procter and Gamble", "MDLZ": "Mondelez",
    "HSY": "Hershey", "CL": "Colgate", "KMB": "Kimberly-Clark", "MO": "Altria", "PM": "Philip Morris", "SBUX": "Starbucks",
    "TGT": "Target", "HD": "Home Depot", "ROST": "Ross", "TJX": "TJX", "URBN": "Urban Outfitters", "ANF": "Abercrombie", "BKNG": "Booking",
    "CCL": "Carnival", "DAL": "Delta", "UAL": "United Airlines", "AAL": "American Airlines", "LVS": "Las Vegas Sands", "DEO": "Diageo",
    "UL": "Unilever", "ABEV": "Ambev", "FMX": "Femsa", "KOFM": "Coca-Cola Femsa", "AKO": "Andina", "BAK": "Braskem", "SYY": "Sysco",
    "CAH": "Cardinal Health", "ORLY": "O'Reilly", "AAP": "Advance Auto Parts", "HOG": "Harley-Davidson", "GT": "Goodyear", "F": "Ford",
    "GM": "General Motors", "CAR": "Avis", "SHW": "Sherwin-Williams", "GRMN": "Garmin", "PFE": "Pfizer", "LLY": "Eli Lilly",
    "MRNA": "Moderna", "JNJ": "Johnson and Johnson", "ABBV": "AbbVie", "ABT": "Abbott", "MRK": "Merck", "BMY": "Bristol Myers",
    "AMGN": "Amgen", "GILD": "Gilead", "BIIB": "Biogen", "VRTX": "Vertex", "REGN": "Regeneron", "AZN": "AstraZeneca", "GSK": "GSK",
    "NVO": "Novo Nordisk", "NVS": "Novartis", "UNH": "UnitedHealth", "CVS": "CVS", "DHR": "Danaher", "TMO": "Thermo Fisher",
    "ISRG": "Intuitive Surgical", "MDT": "Medtronic", "NTRA": "Natera", "XOM": "Exxon", "CVX": "Chevron", "COP": "ConocoPhillips",
    "OXY": "Occidental", "SLB": "Schlumberger", "HAL": "Halliburton", "BKR": "Baker Hughes", "PSX": "Phillips 66", "SHEL": "Shell",
    "BP": "BP", "TTE": "TotalEnergies", "E": "Eni", "EQNR": "Equinor", "PBR": "Petrobras", "VIST": "Vista", "GLNG": "Golar",
    "UGP": "Ultrapar", "NEE": "NextEra", "NGG": "National Grid", "VALE": "Vale", "RIO": "Rio Tinto", "BHP": "BHP", "FCX": "Freeport",
    "SCCO": "Southern Copper", "NEM": "Newmont", "B": "Barrick", "GOLD": "Barrick", "AEM": "Agnico Eagle", "KGC": "Kinross",
    "GFI": "Gold Fields", "HMY": "Harmony Gold", "PAAS": "Pan American Silver", "HL": "Hecla", "CDE": "Coeur", "NUE": "Nucor",
    "GGB": "Gerdau", "SID": "CSN", "CX": "Cemex", "MOS": "Mosaic", "DD": "DuPont", "DOW": "Dow", "LIN": "Linde", "ECL": "Ecolab",
    "IFF": "IFF", "IP": "International Paper", "AVY": "Avery Dennison", "SUZ": "Suzano", "BA": "Boeing", "CAT": "Caterpillar",
    "DE": "John Deere", "GE": "General Electric", "HON": "Honeywell", "MMM": "tres eme", "LMT": "Lockheed Martin", "RTX": "RTX",
    "HWM": "Howmet", "JCI": "Johnson Controls", "FDX": "FedEx", "UNP": "Union Pacific", "PCAR": "Paccar", "SNA": "Snap-on",
    "PBI": "Pitney Bowes", "WBO": "Weatherford", "BNG": "Bunge", "ASR": "Asur", "PAC": "Grupo Aeroportuario del Pacífico", "SBS": "Sabesp",
    "LND": "BrasilAgro", "TRVV": "Travelers", "ADS": "Adidas", "BSN": "Danone", "BBAX": "BBVA", "BBCA": "Bank Central Asia",
    "EMBJ": "Embraer", "KEP": "Kepco", "SDA": "SunCar", "IGPT": "el ETF de inteligencia artificial", "PETR3": "Petrobras", "VALE3": "Vale",
    "ITUB3": "Itaú", "BBDC3": "Bradesco", "ABEV3": "Ambev", "WEGE3": "Weg", "SUZB3": "Suzano", "CSNA3": "CSN", "MGLU3": "Magazine Luiza",
    "LREN3": "Lojas Renner", "NATU3": "Natura", "PRIO3": "PetroRio", "RDOR3": "Rede D'Or", "RENT3": "Localiza", "EQTL3": "Equatorial",
    "HAPV3": "Hapvida", "SBSP3": "Sabesp", "TIMS3": "TIM Brasil", "VIVT3": "Vivo", "DJNJ3": "Johnson and Johnson", "BPA11": "BTG Pactual",
    "SPY": "el ETF del ese y pe quinientos", "IVV": "el ETF del ese y pe quinientos", "QQQ": "el ETF del Nasdaq",
    "DIA": "el ETF del Dow Jones", "IWM": "el ETF del Russell dos mil", "EWZ": "el ETF de Brasil", "IBIT": "el ETF de Bitcoin",
    "ETHA": "el ETF de Ethereum", "GLD": "el ETF de oro", "SLV": "el ETF de plata", "TQQQ": "el ETF apalancado del Nasdaq",
    "QLD": "el ETF apalancado del Nasdaq", "SPXL": "el ETF apalancado del ese y pe", "SSO": "el ETF apalancado del ese y pe",
    "SH": "el ETF inverso del ese y pe", "PSQ": "el ETF inverso del Nasdaq", "VXX": "el ETF de volatilidad", "XLE": "el ETF de energía",
    "XLF": "el ETF de bancos", "XLK": "el ETF de tecnología", "XLV": "el ETF de salud", "XLP": "el ETF de consumo básico",
    "XLY": "el ETF de consumo discrecional", "XLI": "el ETF de industria", "XLB": "el ETF de materiales",
    "XLU": "el ETF de servicios públicos", "XLRE": "el ETF inmobiliario", "XLC": "el ETF de comunicaciones",
    "SMH": "el ETF de semiconductores", "EEM": "el ETF de emergentes", "IEMG": "el ETF de emergentes",
    "EFA": "el ETF de mercados desarrollados", "VEA": "el ETF de mercados desarrollados", "ACWI": "el ETF global", "IWDA": "el ETF global",
    "EWJ": "el ETF de Japón", "EWY": "el ETF de Corea", "FXI": "el ETF de China", "CQQQ": "el ETF de tecnología china",
    "INDA": "el ETF de India", "ILF": "el ETF de América Latina", "IEUR": "el ETF de Europa", "ARKK": "el ETF de ARK",
    "GDX": "el ETF de mineras de oro", "COPX": "el ETF de mineras de cobre", "URA": "el ETF de uranio", "XME": "el ETF de minería",
    "REMX": "el ETF de tierras raras", "ILIT": "el ETF de litio", "ICLN": "el ETF de energía limpia", "CIBR": "el ETF de ciberseguridad",
    "ITA": "el ETF de defensa", "IBB": "el ETF de biotecnología", "USO": "el ETF de petróleo", "GSG": "el ETF de materias primas",
    "DBA": "el ETF agrícola", "DBB": "el ETF de metales industriales", "CORN": "el ETF de maíz", "SOYB": "el ETF de soja",
    "WEAT": "el ETF de trigo", "IJH": "el ETF de empresas medianas", "VB": "el ETF de empresas chicas", "IVE": "el ETF de acciones value",
    "IVW": "el ETF de acciones de crecimiento", "VIG": "el ETF de dividendos", "RSP": "el ETF equiponderado del ese y pe",
    "ESGU": "el ETF ESG", "SPHQ": "el ETF de calidad", "JMOM": "el ETF de momentum", "XSMO": "el ETF de momentum de empresas chicas",
    "ACN": "Accenture"}
CEDEARS_ALIAS = {"GOGLB": "GOOGL", "DJN3B": "DJNJ3", "BA.C": "BAC", "BA.CB": "BAC", "B.B": "B"}
APRENDIDOS = os.path.join(RAIZ, "data", "cedears_nombres.json")   # nombres que el bot fue aprendiendo solo


def base_cedear(k):
    """Ticker base de un CEDEAR: AAPLB, AMD.B o HD..B (otras series en BYMA) se leen como AAPL, AMD y HD."""
    if k in CEDEARS_ALIAS: return CEDEARS_ALIAS[k]
    if k in CEDEARS_NOM: return k
    if "." in k: return k.split(".")[0]
    if k.endswith("B") and k[:-1] in CEDEARS_NOM: return k[:-1]
    return k


def _aprendidos():
    try:
        return json.load(open(APRENDIDOS, encoding="utf-8"))
    except Exception:
        return {}


def _buscar_nombre(t):
    """Nombre de la empresa en Yahoo Finance, sin la forma societaria (Inc., Corp., Holdings…)."""
    try:
        j = S.get("https://query2.finance.yahoo.com/v1/finance/search", params={"q": t, "quotesCount": 3, "newsCount": 0}, timeout=15).json()
        q = next((x for x in j.get("quotes", []) if (x.get("symbol") or "").upper() == t), None)
        n = (q or {}).get("shortname") or (q or {}).get("longname")
    except Exception as e:
        print("Nombre de", t, e)
        return None
    if not n: return None
    n = re.sub(r"[,.]?\s+(Inc|Incorporated|Corporation|Corp|Co|Company|Holdings?|Group|Ltd|Limited|plc|PLC|N\.?V|S\.?A|SE|AG|ADR|Class [A-Z])\.?$", "", n.strip())
    n = re.sub(r"[,.]?\s+(Inc|Corp|Holdings?|Ltd|plc)\.?$", "", n).strip(" ,.")
    return n or None


def nom_cedear(k):
    """Nombre para leer en voz alta. Si no está en la lista, lo busca, lo guarda y lo usa de ahí en más."""
    b = base_cedear(k)
    if b in CEDEARS_NOM: return CEDEARS_NOM[b]
    ap = _aprendidos()
    if b not in ap:
        n = _buscar_nombre(b)
        if not n: return " ".join(b)          # si no lo encuentra, se deletrea el ticker
        ap[b] = n
        os.makedirs(os.path.dirname(APRENDIDOS), exist_ok=True)
        json.dump(ap, open(APRENDIDOS, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
        print("CEDEAR nuevo aprendido:", b, "→", n)
    return ap[b]


def nom_emisor(e):
    """'CHEMICAL SOLAR II S.A.' -> 'Chemical Solar dos'."""
    import re as _re
    e = _re.sub(r"\s+(S\.?A\.?U?\.?|S\.?R\.?L\.?|S\.?A\.?I\.?C\.?.*|SAIC.*|S\.A\.I\. Y C\.F.*)$", "", (e or "").strip(), flags=_re.I)
    rom = {"II": "dos", "III": "tres", "IV": "cuatro", "V": "cinco", "VI": "seis"}
    out = []
    for w in e.split():
        if w.upper() in rom and out: out.append(rom[w.upper()])
        elif w.upper() in ("DE", "DEL", "LA", "LAS", "LOS", "Y", "E"): out.append(w.lower())
        elif len(w) <= 3 and w.isupper(): out.append(w)
        else: out.append(w[:1].upper() + w[1:].lower())
    return " ".join(out)


HABLADO = {"Producción industrial (IPI)": "la producción industrial", "Balanza comercial": "la balanza comercial",
           "Índice de salarios": "el índice de salarios", "Actividad económica (EMAE)": "el estimador de actividad económica",
           "Desempleo (mercado de trabajo)": "el desempleo", "PBI (informe de avance)": "el avance del PBI",
           "Balanza de pagos": "la balanza de pagos", "Pobreza e indigencia": "la pobreza y la indigencia",
           "Distribución del ingreso (EPH)": "la distribución del ingreso"}


def dato_hablado(x):
    """{'dato': 'Balanza comercial', 'periodo': 'noviembre'} -> 'la balanza comercial de noviembre'."""
    nom = HABLADO.get(x.get("dato"), re.sub(r"\s*\(.*?\)", "", x.get("dato", "")).lower())
    per = (x.get("periodo") or "").strip()
    for a, b in (("1er", "primer"), ("2do", "segundo"), ("3er", "tercer"), ("4to", "cuarto")):
        per = per.replace(a, b)
    per = re.sub(r" (\d{4})$", r" de \1", per)
    if not per: return nom
    return nom + (f" del {per}" if ("trimestre" in per or "semestre" in per) else f" de {per}")


def indec_con_numeros(dia, hoy_indec, datos):
    """Frases con el número para los datos del INDEC que salieron hoy y que el bot ya leyó (data/indec.json)."""
    out = {}
    try:
        D = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "indec.json"), encoding="utf-8"))
    except Exception:
        return out
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    hay = lambda k: any(k in x.get("dato", "") for x in hoy_indec)
    sube = lambda v: "creció" if v > 0 else "cayó"
    e = D.get("emae") or {}
    if hay("EMAE") and e.get("publicado") == dia:
        mes = meses[int(e["periodo"][5:7]) - 1]
        t = f"La actividad económica de {mes} {sube(e['ia'])} {dec(e['ia'], 1)} por ciento interanual, según el EMAE del INDEC"
        mm = e.get("mm")
        if mm is not None:
            t += (", y quedó estable contra el mes anterior" if abs(mm) < 0.05 else
                  f", y {'subió' if mm > 0 else 'bajó'} {dec(mm, 1)} por ciento contra el mes anterior, sin estacionalidad")
        out["EMAE"] = t + "."
        datos.setdefault("post", []).append(f"🏭 EMAE {mes}: {e['ia']:+.1f}".replace(".", ",") + "% i.a.")
    c = D.get("ica") or {}
    if hay("Balanza comercial") and c.get("publicado") == dia:
        mes = meses[int(c["periodo"][5:7]) - 1]
        sal = c["saldo"]
        t = (f"La balanza comercial de {mes} dejó un {'superávit' if sal >= 0 else 'déficit'} de {millones(abs(sal))} de dólares: "
             f"las exportaciones sumaron {millones(c['expo'])}, {dec(c['expo_ia'], 1)} por ciento {'más' if c['expo_ia'] >= 0 else 'menos'} que un año atrás, "
             f"y las importaciones {millones(c['impo'])}, {dec(c['impo_ia'], 1)} por ciento {'más' if c['impo_ia'] >= 0 else 'menos'}.")
        out["Balanza comercial"] = t
        datos.setdefault("post", []).append(f"🚢 Balanza {mes}: US$ {ar(sal, 0)} M")
    return out


def lista_txt(xs):
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " y " + xs[-1]


# ------------------------------------------------------------ TIR de los Globales (condiciones del canje 2020)
BONOS = {
    "30": dict(venc="2030-07-09", am=[("2024-07-09", "2024-07-09", 4), ("2025-01-09", "2030-07-09", 8)],
               cup=[(None, 0.125), ("2021-07-09", 0.5), ("2023-07-09", 0.75), ("2027-07-09", 1.75)]),
    "35": dict(venc="2035-07-09", am=[("2031-01-09", "2035-07-09", 10)],
               cup=[(None, 0.125), ("2021-07-09", 1.125), ("2022-07-09", 1.5), ("2023-07-09", 3.625), ("2024-07-09", 4.125), ("2027-07-09", 4.75), ("2028-07-09", 5)]),
}


def _fechas_pago(desde, hasta):
    y, m, out = int(desde[:4]), int(desde[5:7]), []
    while True:
        f = f"{y}-{'01' if m == 1 else '07'}-09"
        if f > hasta:
            return out
        out.append(f)
        y, m = (y, 7) if m == 1 else (y + 1, 1)


def tir_bono(k, precio, liq):
    b = BONOS[k]
    tasa = lambda f: [r for d, r in b["cup"] if d is None or f > d][-1]
    am = {}
    for d, h, v in b["am"]:
        for f in _fechas_pago(d, h):
            am[f] = am.get(f, 0) + v
    res, prev, cf = 100.0, "2020-07-09", []
    for f in _fechas_pago("2021-01-09", b["venc"]):
        c, a = tasa(f) / 100 * res / 2, am.get(f, 0)
        if f > liq:
            cf.append((f, c + a))
        else:
            prev = f
        res -= a
    resid = 100 - sum(v for f, v in am.items() if f <= liq)
    y1, m1, d1 = map(int, prev.split("-")); y2, m2, d2 = map(int, liq.split("-"))
    corrido = tasa(cf[0][0]) / 100 * resid * ((y2 - y1) * 360 + (m2 - m1) * 30 + min(d2, 30) - min(d1, 30)) / 360
    t = lambda f: (date.fromisoformat(f) - date.fromisoformat(liq)).days / 365
    pv = lambda r: sum(v / (1 + r) ** t(f) for f, v in cf)
    lo, hi = -0.5, 3.0
    for _ in range(120):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if pv(m) > precio else (lo, m)   # BYMA cotiza precio sucio (con el interés corrido)
    return (lo + hi) / 2 * 100


# ------------------------------------------------------------ números en palabras
def n(v, genero=None):
    """Número en palabras. genero="m" o "f" cuando va antes de un sustantivo: un/una, veintiún/veintiuna."""
    t = num2words(int(round(v)), lang="es")
    t = t.replace("veintiuno mil", "veintiún mil").replace("uno mil", "un mil")      # cincuenta y un mil
    t = t.replace("veintiuno millones", "veintiún millones").replace("uno millones", "un millones")
    if genero == "m":
        t = t[:-len("veintiuno")] + "veintiún" if t.endswith("veintiuno") else (t[:-3] + "un" if t.endswith("uno") else t)
    elif genero == "f":
        t = t[:-3] + "una" if t.endswith("uno") else t
    return t


def dec(v, d=2):
    """2,54 -> 'dos coma cincuenta y cuatro' (sin ceros de más)."""
    s = f"{abs(v):.{d}f}"
    ent, fr = s.split(".")
    fr = fr.rstrip("0")
    txt = n(int(ent))
    if fr:
        txt += " coma " + (" ".join("cero" for _ in range(len(fr) - len(fr.lstrip("0")))) + " " if fr.startswith("0") else "") + n(int(fr))
    return txt


def pesos(v):
    ent = int(v); cent = int(round((v - ent) * 100))
    if cent == 100:
        ent, cent = ent + 1, 0
    return f"{n(ent, 'm')} pesos" + (f" con {n(cent, 'm')} centavos" if cent else "")


def millones(v_m):
    """v en millones -> 'quinientos setenta y ocho millones' / 'diecisiete mil dos millones'."""
    return f"{n(v_m, 'm')} millones"


def variacion(v, d=2):
    if v is None:
        return ""
    if abs(v) < 0.005:
        return "sin cambios"
    return f"{'una suba' if v > 0 else 'una baja'} de {dec(v, d)} por ciento"


def con_variacion(v, d=2):
    """', con una suba de 0,5 por ciento' / ', sin cambios' (nunca 'con sin cambios')."""
    t = variacion(v, d)
    return "" if not t else f", {t}" if t == "sin cambios" else f", con {t}"


def ar(v, d=2):
    """1662.91 -> '1.662,91' (formato argentino, para el texto del post)."""
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct_txt(v, d=2):
    """0.4812 -> '0,48%' (sin signo: la flecha de la placa marca si sube o baja)."""
    return ar(abs(v), d) + "%"


def post_x(dia, datos):
    """Texto del post diario para X: un dato por renglón y el link (con tarjeta grande) que abre Spotify."""
    d = date.fromisoformat(dia)
    cab = f"🎙️ Mercado Contado | Cierre del {DIAS[d.weekday()]} {dia[8:10]}/{dia[5:7]}"
    return cab + "\n\n" + "\n".join(datos.get("post", [])) + f"\n\n📊 Todos los datos: https://mercadocontado.com.ar\n▶️ Escuchalo en 3 minutos: https://mercadocontado.com.ar/Podcast/spotify/?e={dia}"


def fecha_txt(f, con_dia=True):
    d = date.fromisoformat(f)
    return (f"{DIAS[d.weekday()]} " if con_dia else "") + f"{n(d.day)} de {MESES[d.month - 1]}"


def fecha_num(f):
    """Fecha escrita con números para títulos y textos (la voz sigue diciéndola con palabras): 'lunes 21/12/2026'."""
    d = date.fromisoformat(f)
    return f"{DIAS[d.weekday()]} {d.day:02d}/{d.month:02d}/{d.year}"


def cuando(f):
    """'hoy', 'ayer' o el día de la semana para fechas recientes."""
    d = date.fromisoformat(f)
    if d == HOY:
        return "hoy"
    if (HOY - d).days == 1:
        return "ayer"
    if (HOY - d).days < 7:
        return f"el {DIAS[d.weekday()]}"
    return f"el {fecha_txt(f, False)}"


def liquidacion():
    d = HOY + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


# ------------------------------------------------------------ guion
def guion():
    partes, datos = [], {}

    # --- acciones (define si hubo rueda hoy)
    L = repo("Merval-Rofex20/main/indices/data/latest.json") or {}
    datos["rueda"] = L.get("fecha")
    if datos["rueda"] != HOY.isoformat() and "--forzar" not in sys.argv:
        return None, datos
    dia = datos["rueda"] or HOY.isoformat()

    partes.append(f"Buenas tardes. Esto es Mercado Contado, el resumen de mercados de arroba brandoniagustin, con el cierre del {fecha_txt(dia)}.")

    # --- inflación: solo el día que la publica el INDEC (data/inflacion.json lo deja scripts/inflacion.py)
    try:
        ipc = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "inflacion.json"), encoding="utf-8"))
        if ipc.get("publicado") == dia and ipc.get("mensual") is not None:
            mes = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"][int(ipc["periodo"][5:7]) - 1]
            t = f"El dato del día: hoy el INDEC dio a conocer la inflación de {mes}, que fue de {dec(ipc['mensual'], 1)} por ciento"
            if ipc.get("interanual") is not None: t += f", con una interanual de {dec(ipc['interanual'], 1)} por ciento"
            if ipc.get("nucleo") is not None: t += f". La núcleo marcó {dec(ipc['nucleo'], 1)}"
            partes.append(t + ".")
            datos.setdefault("placa", {})["inflacion"] = (f"Inflación de {mes} · INDEC", ar(ipc["mensual"], 1) + "%",
                f"Interanual {ar(ipc['interanual'], 1)}%" if ipc.get("interanual") is not None else None, None,
                f"Núcleo {ar(ipc['nucleo'], 1)}%" if ipc.get("nucleo") is not None else None)
            datos.setdefault("post", []).append(f"📈 Inflación de {mes}: {ar(ipc['mensual'], 1)}%")
    except Exception as e:
        print("Inflación:", e)

    # --- los demás datos del INDEC que salen hoy (solo se nombran el mismo día)
    try:
        ag = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "agenda.json"), encoding="utf-8"))
        hoy_indec = [x for x in ag.get("datos") or [] if x.get("fecha") == dia and "IPC" not in x.get("dato", "")]
        cifras = indec_con_numeros(dia, hoy_indec, datos)     # EMAE y balanza, con el número
        for t in cifras.values():
            partes.append(t)
        resto = [x for x in hoy_indec if not any(k in x.get("dato", "") for k in cifras)]
        if resto:
            partes.append(("Además, hoy" if cifras or any("inflación" in p_ for p_ in partes[-1:]) else "Hoy")
                          + " el INDEC publicó " + lista_txt([dato_hablado(x) for x in resto]) + ".")
    except Exception as e:
        print("Agenda de hoy:", e)

    # --- dólar: MEP, CCL y canje con AL30 (cierre del día), y Banco Nación
    serie = repo("dolar-mep-ccl/main/data/series.json") or []
    calc = lambda r: (r["al30"] / r["al30d"], r["al30"] / r["al30c"]) if r and r.get("al30") and r.get("al30d") and r.get("al30c") else None
    if serie and serie[-1].get("fecha") != dia:   # el bot del dólar guarda el cierre a la noche: si el podcast sale antes (24/12), se toma el AL30 de BYMA de hoy
        px = byma_bonos({"AL30", "AL30D", "AL30C"})
        hoy_ = {"fecha": dia, "al30": px.get("AL30"), "al30d": px.get("AL30D"), "al30c": px.get("AL30C")}
        if calc(hoy_) and any(hoy_[k] != serie[-1].get(k) for k in ("al30", "al30d", "al30c")):
            serie = serie + [hoy_]
        else:
            print("Dólar: sin cierre de hoy, no se informa."); serie = []
    if len(serie) >= 2 and calc(serie[-1]):
        (mep, ccl), prev = calc(serie[-1]), calc(serie[-2])
        t = f"Arrancamos por el dólar. El MEP cerró en {pesos(mep)}"
        if prev:
            t += con_variacion((mep / prev[0] - 1) * 100)
        datos.setdefault("post", []).append(f"💵 MEP: ${ar(mep)}" + (f" ({(mep / prev[0] - 1) * 100:+.2f}%)".replace(".", ",") if prev else ""))
        t += f". El cable terminó en {pesos(round(ccl))}, y el canje quedó en {dec((ccl / mep - 1) * 100, 1)} por ciento."
        may = serie[-1].get("may")
        pl = datos.setdefault("placa", {})
        pl["mep"] = ("Dólar MEP", "$" + ar(mep), pct_txt((mep / prev[0] - 1) * 100) if prev else None, mep >= prev[0] if prev else None, None)
        pl["ccl"] = ("Dólar cable (CCL)", "$" + ar(ccl), pct_txt((ccl / prev[1] - 1) * 100) if prev else None, ccl >= prev[1] if prev else None,
                     f"Brecha CCL {ar((ccl / may - 1) * 100)}% · MEP {ar((mep / may - 1) * 100)}%" if may else None)
        if may:   # brecha contra el oficial mayorista (A3)
            t += f" La brecha con el oficial mayorista quedó en {dec((ccl / may - 1) * 100, 1)} por ciento para el cable y en {dec((mep / may - 1) * 100, 1)} por ciento para el MEP."
        bna = get_json("https://dolarapi.com/v1/dolares/oficial")
        if bna and bna.get("venta"):
            t += f" En el Banco Nación, el oficial se vende a {pesos(bna['venta'])}."
        partes.append(t)

    # --- mayorista y volumen
    a3500 = repo("Spot-Futuros/main/data/a3500_diario.json") or []
    vol = repo("Spot-Futuros/main/data/volumen_a3.json") or []
    if len(a3500) >= 2 and a3500[-1].get("fecha") == dia:     # solo el A3500 de hoy (si todavía no salió, no se dice el de ayer)
        a, b = a3500[-1]["a3500"], a3500[-2]["a3500"]
        t = f"En el mercado mayorista, el tipo de cambio de referencia cerró en {pesos(a)}{con_variacion((a / b - 1) * 100)}."
        if vol and vol[-1].get("fecha") == dia:
            tot = (vol[-1].get("transferencia") or 0) + (vol[-1].get("mep") or 0)
            t += f" En el spot se operaron {millones(tot / 1e6)} de dólares."
        partes.append(t)
        datos.setdefault("placa", {})["a3500"] = ("A3500 (BCRA)", "$" + ar(a), pct_txt((a / b - 1) * 100), a >= b, None)
    try:   # primer futuro de dólar de A3 (solo para la placa del cierre)
        hist = repo("Spot-Futuros/main/data/historico.json") or []
        fechas = sorted({x["fecha"] for x in hist})
        if fechas and fechas[-1] == dia:        # si hoy no operaron futuros (feriado de A3, 24/12), no va a la placa
            fu = fechas[-1]
            c = sorted([x for x in hist if x["fecha"] == fu], key=lambda x: x["vencimiento"])[0]
            ca = next((x for x in hist if len(fechas) > 1 and x["fecha"] == fechas[-2] and x["contrato"] == c["contrato"]), None)
            dias = max(1, (date.fromisoformat(c["vencimiento"]) - date.fromisoformat(fu)).days)
            tna = (c["precio"] / c["spot"] - 1) * 365 / dias * 100 if c.get("spot") else None
            datos.setdefault("placa", {})["futuro"] = ("Futuro " + c["contrato"].replace("DLR/", ""), "$" + ar(c["precio"]),
                pct_txt((c["precio"] / ca["precio"] - 1) * 100) if ca else None, c["precio"] >= ca["precio"] if ca else None,
                (f"TNA {ar(tna, 1)}%" if tna is not None else None))
    except Exception as e:
        print("Placa (futuro):", e)

    # --- BCRA: compras (oficial + preliminar) y reservas
    B = repo("Spot-Futuros/main/data/bcra.json") or {}
    P = B.get("preliminar") or {}
    unir = lambda of, pr: of + [[f, v] for f, v, *_ in (pr or []) if not of or f > of[-1][0]]
    C, R = unir(B.get("compras") or [], P.get("compras")), unir(B.get("reservas") or [], P.get("reservas"))
    if C:
        f, v = C[-1]
        mes, anio = sum(x[1] for x in C if x[0][:7] == f[:7]), sum(x[1] for x in C if x[0][:4] == f[:4])
        if v > 0:
            t = f"El Banco Central compró {millones(v)} de dólares {cuando(f)}"
        elif v < 0:
            t = f"El Banco Central vendió {millones(-v)} de dólares {cuando(f)}"
        else:
            t = f"El Banco Central no intervino en el mercado {cuando(f)}"
        t += f". En {MESES[int(f[5:7]) - 1]} acumula compras por {millones(mes)} y en el año, por {millones(anio)}."
        if R:
            t += f" Las reservas brutas quedaron en {millones(R[-1][1])} de dólares."
        partes.append(t)
        et = ("BCRA compró" if v > 0 else "BCRA vendió" if v < 0 else "BCRA") + ("" if f == dia else f" ({f[8:10]}/{f[5:7]})")
        datos.setdefault("placa", {})["bcra"] = (et, f"US$ {ar(abs(v), 0)} M" if v else "Sin intervenir",
            f"Reservas US$ {ar(R[-1][1], 0)} M" if R else None, None, f"Acumulado {MESES[int(f[5:7]) - 1]} US$ {ar(mes, 0)} M")

    # --- acciones
    m = next((x for x in L.get("indices", []) if x.get("clave") == "merval"), None)
    r = next((x for x in L.get("indices", []) if x.get("clave") == "rofex20"), None)
    if m:
        tono = "muy positiva" if m["var_pct"] > 1.5 else "positiva" if m["var_pct"] > 0.3 else "muy negativa" if m["var_pct"] < -1.5 else "negativa" if m["var_pct"] < -0.3 else "sin grandes cambios"
        t = f"Pasamos a las acciones. Fue una rueda {tono}: el índice MSCI Merval {'subió' if m['var_pct'] >= 0 else 'bajó'} {dec(m['var_pct'])} por ciento, a {n(m['valor'], 'm')} puntos"
        datos.setdefault("post", []).append(f"📈 Merval: {m['var_pct']:+.2f}%".replace(".", ","))
        if r:
            t += f", y el Rofex veinte {'ganó' if r['var_pct'] >= 0 else 'perdió'} {dec(r['var_pct'])} por ciento"
        t += "."
        comp = {}
        for ix in L.get("indices", []):
            for c in ix.get("componentes") or []:
                if c.get("var_pct") is not None and c.get("ultimo"):
                    comp[c["ticker"]] = c["var_pct"]
        orden = sorted(comp.items(), key=lambda kv: -kv[1])
        suben, bajan = [x for x in orden if x[1] > 0][:3], [x for x in orden if x[1] < 0][::-1][:3]
        nom = lambda k: EMPRESAS.get(k, k)
        if suben:
            t += " Las que más subieron fueron " + ", ".join(f"{nom(k)}, con {dec(v, 1)} por ciento" for k, v in suben[:-1])
            t += (" y " if len(suben) > 1 else "") + f"{nom(suben[-1][0])}, con {dec(suben[-1][1], 1)} por ciento."
        if bajan:
            if len(bajan) == 1:
                t += f" Del otro lado, solo {nom(bajan[0][0])} terminó en baja, con {dec(-bajan[0][1], 1)} por ciento."
            else:
                t += " Del otro lado, las que más cayeron fueron " + " y ".join(nom(k) for k, _ in bajan) + "."
        elif suben:
            t += " Todas las acciones del panel terminaron en alza."
        datos.setdefault("placa", {})["merval"] = ("MSCI Merval", ar(m["valor"], 0), pct_txt(m["var_pct"]), m["var_pct"] >= 0,
            f"Sube más: {suben[0][0]} +{ar(suben[0][1])}%" if suben else (f"Baja más: {bajan[0][0]} {ar(bajan[0][1])}%" if bajan else None))
        va = vol_acciones()
        if va > 1e9:
            t += f" En acciones se operaron {millones(round(va / 1e8) * 100)} de pesos."
        partes.append(t)

    # --- hechos relevantes del día (dividendos, balances y recompras), los mismos que muestra la tira del Panel
    N = repo("Merval-Rofex20/main/indices/data/noticias.json") or {}
    def tipo_hr(h):
        ti = h.get("titulo") or ""
        if re.search(r"dividend", ti, re.I): return "div"
        if not re.search(r"balances mensuales", ti, re.I) and re.search(r"estados? (contables|financieros)|\bbalance|reseña informativa|resultados? (trimestral|del (primer|segundo|tercer|cuarto)|correspondientes|al \d|del ejercicio|del per[ií]odo)|informa(ción)? (de )?resultados|memoria anual", ti, re.I): return "bal"
        return "rec" if h.get("recompra") else None
    grupos = {"div": [], "bal": [], "rec": []}
    for h in N.get("hechos") or []:
        k = tipo_hr(h)
        if k and (h.get("fecha") or "")[:10] == dia:
            nombre = EMPRESAS.get(h.get("ticker"), " ".join(h.get("ticker") or ""))
            if nombre not in grupos[k]: grupos[k].append(nombre)
    frases = []
    if grupos["div"]:
        frases.append(f"{lista_txt(grupos['div'])} {'informó sobre el pago' if len(grupos['div']) == 1 else 'informaron sobre pagos'} de dividendos")
    if grupos["bal"]:
        frases.append(f"{lista_txt(grupos['bal'])} {'presentó' if len(grupos['bal']) == 1 else 'presentaron'} sus balances")
    if grupos["rec"]:
        frases.append(f"{lista_txt(grupos['rec'])} {'informó' if len(grupos['rec']) == 1 else 'informaron'} recompras de acciones propias")
    if frases:
        partes.append("En hechos relevantes, " + "; ".join(frases) + ".")

    # --- CEDEARs: volumen y los dos que más suben y más bajan (entre los que operaron más de 10 millones)
    cd = [x for x in byma_lista("cedears") if x.get("denominationCcy") == "ARS" and (x.get("volume") or 0) > 0]
    if not cd:                           # fin de semana o feriado: último cierre guardado
        cd = [x for x in cierre_guardado().get("cedears", []) if x.get("denominationCcy") == "ARS" and (x.get("volume") or 0) > 0]
    if cd:
        vc = sum(x.get("volumeAmount") or 0 for x in cd)
        mv = sorted([(x["symbol"], ((x.get("trade") or x.get("closingPrice")) / x["previousClosingPrice"] - 1) * 100) for x in cd
                     if (x.get("volumeAmount") or 0) >= 1e7 and x.get("previousClosingPrice") and (x.get("trade") or x.get("closingPrice"))], key=lambda kv: -kv[1])
        t = f"En CEDEARs, el volumen operado fue de {millones(round(vc / 1e8) * 100)} de pesos."
        su, ba = [x for x in mv if x[1] > 0][:2], [x for x in mv if x[1] < 0][::-1][:2]
        if su:
            t += " Los que más subieron fueron " + lista_txt([f"{nom_cedear(k)}, con {dec(v, 1)} por ciento" for k, v in su]) + "."
        if ba:
            t += " Y los que más bajaron, " + lista_txt([f"{nom_cedear(k)}, con {dec(-v, 1)} por ciento" for k, v in ba]) + "."
        partes.append(t)

    # --- renta fija: riesgo país y Globales
    rp = get_json("https://api.argentinadatos.com/v1/finanzas/indices/riesgo-pais") or []
    # ArgentinaDatos publica con demora: se suma el cierre preliminar que informan los diarios (bot del BCRA en Spot-Futuros)
    ult_rp = rp[-1]["fecha"][:10] if rp else ""
    rp += [{"fecha": f, "valor": v} for f, v, *_ in ((B.get("preliminar") or {}).get("riesgo") or []) if f > ult_rp]
    t = ""
    if len(rp) >= 2:
        u, a = rp[-1]["valor"], rp[-2]["valor"]
        d = u - a
        datos.setdefault("post", []).append(f"📜 Riesgo país: {u:.0f} pb")
        prelim = rp[-1]["fecha"][:10] > ult_rp
        fr = rp[-1]["fecha"][:10]
        datos.setdefault("placa", {})["riesgo"] = ("Riesgo país", f"{u:.0f} pb", f"{abs(d):.0f} pb" if d else "sin cambios",
            (d > 0, d < 0) if d else None, ("Preliminar" if prelim else "") + ("" if fr == dia else f"{' · ' if prelim else ''}al {fr[8:10]}/{fr[5:7]}") or None)
        cuando_rp = "" if fr == dia else f" {cuando(fr)}"   # si todavía no hay dato de hoy, se aclara de qué día es
        t = f"En renta fija, el riesgo país {'bajó' if d < 0 else 'subió' if d > 0 else 'se mantuvo en'}" + ((" un punto básico" if abs(d) == 1 else f" {n(abs(d), 'm')} puntos básicos") + f"{cuando_rp}, a {n(u, 'm')} puntos." if d else f" {n(u, 'm')} puntos{cuando_rp}.")
    precios = byma_bonos(["GD30D", "GD35D"])
    liq = liquidacion()
    tirs = [(k, tir_bono(k, precios[s], liq)) for s, k in (("GD30D", "30"), ("GD35D", "35")) if precios.get(s)]
    if len(tirs) == 2:
        t += f" El Global dos mil treinta rinde {dec(tirs[0][1])} por ciento y el dos mil treinta y cinco, {dec(tirs[1][1])}."
    if t:
        partes.append(t.strip())

    # --- tasas
    tamar, pf = bcra(44), bcra(1190)
    cau = cauciones(dia)
    t = ""
    if "ARS" in cau:
        dd, v, c = cau["ARS"]
        t = f"En tasas, la caución en pesos a {n(dd, 'm')} {'día' if dd == 1 else 'días'} promedió {dec(v, 1)} por ciento nominal anual"
        if abs(c - v) >= 1.5:   # si el último operado se alejó del promedio, se aclara
            t += f", aunque cerró en {dec(c, 1)}"
        if "USD" in cau:
            dd2, v2, _ = cau["USD"]
            t += f"; la de dólares promedió {dec(v2)} por ciento" + ("" if dd2 == dd else f" a {n(dd2, 'm')} {'día' if dd2 == 1 else 'días'}")
        t += "."
        datos.setdefault("placa", {})["caucion"] = (f"Caución {dd} {'día' if dd == 1 else 'días'} · promedio", ar(v) + "%", f"Cierre {ar(c)}%", None,
            f"En dólares {ar(cau['USD'][1])}% promedio" if "USD" in cau else None)
    if tamar:
        t += (" La" if t else "En tasas, la") + f" TAMAR de bancos privados se ubicó en {dec(tamar[-1][1])} por ciento"
        t += f", mientras que el plazo fijo para personas paga {dec(pf[-1][1])} por ciento." if pf else "."
    if t:
        partes.append(t.strip())

    # --- Tesoro: aviso el día en que aparece publicado el cronograma de licitaciones de un semestre nuevo
    try:
        T = repo("Licitaciones/main/data/tesoro.json") or {}
        sem = lambda f: f"{f[:4]}-{1 if int(f[5:7]) <= 6 else 2}"
        lics = sorted(e["fecha"] for e in T.get("calendario") or [] if e.get("tipo") == "licitacion" and e.get("fecha"))
        futuros = sorted({sem(f) for f in lics if sem(f) > sem(dia)})
        ruta_c = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cronogramas.json")
        try:
            vistos = json.load(open(ruta_c, encoding="utf-8"))
        except Exception:
            vistos = {}
        for s in futuros:
            vistos.setdefault(s, dia)          # primer día en que el podcast lo vio publicado
        for s in futuros:
            if vistos[s] != dia: continue
            fs = [f for f in lics if sem(f) == s]
            anio, mitad = s.split("-")
            partes.append(f"En licitaciones del Tesoro, ya está publicado el cronograma del {'primer' if mitad == '1' else 'segundo'} semestre de {n(int(anio))}: "
                          f"son {n(len(fs), 'f')} licitaciones y la primera será el {fecha_txt(fs[0])}.")
            datos.setdefault("post", []).append(f"🏛️ Cronograma de licitaciones {mitad}° sem. {anio}: 1ª el {fs[0][8:10]}/{fs[0][5:7]}")
            break
        os.makedirs(os.path.dirname(ruta_c), exist_ok=True)
        json.dump(vistos, open(ruta_c, "w", encoding="utf-8"), indent=1)
    except Exception as e:
        print("Cronograma Tesoro:", e)

    # --- ONs
    A = repo("Licitaciones/main/data/a3.json") or {}
    lic = A.get("licitaciones") or []
    vistos, fin = set(), []
    for x in lic:
        k = (x.get("emisor"), (x.get("fin") or "")[:10], x.get("adjudicado"))
        if x.get("estado") == "finalizada" and x.get("adjudicado") and k not in vistos:
            vistos.add(k); fin.append(x)
    # lo que ya dijo el episodio anterior no se repite (acumulado del mes sin cambios, colocaciones ya contadas, las mismas que licitan)
    try:
        ant = next((e.get("guion") or "" for e in json.load(open(os.path.join(RAIZ, "episodios.json"), encoding="utf-8"))
                    if e.get("fecha", "") < dia), "")
    except Exception:
        ant = ""
    mes = [x for x in fin if (x.get("fin") or x.get("inicio") or "")[:7] == dia[:7]]
    hay_on = False
    if mes:
        usd = sum(x["adjudicado"] for x in mes if "USD" in (x.get("moneda") or ""))
        t = f"En obligaciones negociables, en {MESES[int(dia[5:7]) - 1]} ya se colocaron {n(len(mes), 'f')} emisiones"
        t += f", por {millones(usd / 1e6)} de dólares." if usd else "."
        if t.lower() not in ant.lower():
            partes.append(t); hay_on = True
    # resultados: lo que se colocó hoy (y el día hábil anterior, que A3 suele publicar al día siguiente)
    d0 = date.fromisoformat(dia); d1 = d0 - timedelta(days=1)
    while d1.weekday() >= 5: d1 -= timedelta(days=1)
    def monto_on(v, mon):
        m = v / 1e6
        cifra = f"{dec(m, 1)} millones" if m < 100 else millones(round(m))
        return f"{cifra} de {'dólares' if 'USD' in (mon or '') or 'USB' in (mon or '') else 'pesos'}"
    def corte_on(c):
        if not isinstance(c, dict) or c.get("valor") is None: return ""
        v = c["valor"]
        if c.get("tipo") == "Tasa": return f" a una tasa de {dec(v)} por ciento"
        if c.get("tipo") == "Margen": return f" con un margen de {dec(v)} por ciento"
        if c.get("tipo") == "Precio": return f" a un precio de {dec(v * 100 if v < 10 else v)}"
        return ""
    for dd in (d1, d0):
        res = [x for x in fin if (x.get("fin") or "")[:10] == dd.isoformat()]
        if not res: continue
        por = {}
        for x in res: por.setdefault(nom_emisor(x.get("emisor")), []).append(x)
        frases = [f"{em} colocó " + " y ".join(monto_on(x["adjudicado"], x.get("moneda")) + corte_on(x.get("corte")) for x in xs[:3])
                  for em, xs in list(por.items())[:5]]
        frases = [f for f in frases if f.lower() not in ant.lower()]
        if not frases: continue
        cuando_on = "Hoy" if dd == d0 else f"El {DIAS[dd.weekday()]}"
        t = f"{cuando_on}, " + "; ".join(frases) + "."
        if hay_on: partes[-1] += " " + t
        else: partes.append("En obligaciones negociables. " + t); hay_on = True
    hoy_ons = list(dict.fromkeys(nom_emisor(x.get("emisor")) for x in lic if x.get("estado") == "en_curso" and x.get("emisor")))
    lic_ant = (re.search(r"licitando obligaciones negociables ([^.]*)\.", ant) or [None, ""])[1]
    hoy_ons = [e for e in hoy_ons if e not in lic_ant]      # si ya se nombró ayer (licitación de varios días), no se repite
    if hoy_ons:
        nombres = hoy_ons[:4] + ([f"{n(len(hoy_ons) - 4, 'f')} más"] if len(hoy_ons) > 4 else [])
        t = (f"Hoy está licitando obligaciones negociables {hoy_ons[0]}." if len(hoy_ons) == 1
             else f"Hoy están licitando obligaciones negociables {lista_txt(nombres)}.")
        if hay_on: partes[-1] += " " + t
        else: partes.append(t)

    # --- FCI
    H = repo("FCI/main/data/historia.json") or {}
    pts = H.get("puntos") or []
    if pts:
        p = pts[-1]
        t = "Y en fondos comunes de inversión"
        if p.get("total_ant"):
            vr = (p["total"] / p["total_ant"] - 1) * 100
            t += (f", la industria {'creció' if vr > 0 else 'cayó'} {dec(vr)} por ciento, a {dec(p['total'] / 1e12)} billones de pesos" if abs(vr) >= 0.005
                  else f", la industria se mantuvo en {dec(p['total'] / 1e12)} billones de pesos")
        else:
            t += f", el patrimonio de la industria es de {dec(p['total'] / 1e12)} billones de pesos"
        if p.get("flujo"):
            fl = p["flujo"] / 1e9
            t += f", con {'suscripciones netas' if fl > 0 else 'rescates netos'} por {n(abs(fl), 'm')} mil millones" if abs(fl) >= 1 else ""
        t += "."
        D = repo("FCI/main/data/fondos.json") or {}
        if D.get("filas"):
            k = D["claves"]; ix = k.index
            dM = max(1, (date.fromisoformat(D["fecha"]) - date.fromisoformat(D["mes"])).days)
            mm = [(r[ix("fondo")], r[ix("var_m")] / 100 * 365 / dM * 100) for r in D["filas"]
                  if r[ix("tipo")] == "Mercado de Dinero" and r[ix("moneda")] == "ARS" and (r[ix("pn")] or 0) >= 1e10
                  and r[ix("fecha")] == D["fecha"] and r[ix("var_m")] is not None]
            if mm:
                f, tna = max(mm, key=lambda x: x[1])
                t += f" El money market que mejor rindió en el mes es {f}, con una tasa nominal anual de {dec(tna)} por ciento."
        partes.append(t)

    # --- aviso: si el próximo día hábil el INDEC publica la inflación (agenda que baja scripts/agenda.py)
    try:
        ag = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "agenda.json"), encoding="utf-8"))
        d0 = date.fromisoformat(dia)
        for x in ag.get("datos") or []:
            if "IPC" not in x.get("dato", ""): continue
            dif = (date.fromisoformat(x["fecha"]) - d0).days
            cuando_ipc = "Mañana" if dif == 1 else "El lunes" if (d0.weekday() == 4 and dif == 3) else None
            if cuando_ipc:
                m = re.search(r"Inflación de (\w+)", x["dato"])
                partes.append(f"Para agendar: {cuando_ipc.lower()} a las 16 horas el INDEC da a conocer la inflación{' de ' + m.group(1) if m else ''}.")
                break
    except Exception as e:
        print("Agenda:", e)

    partes.append("Eso es todo por hoy. Todos los datos, en mercado contado punto com punto ar. "
                  "La información es de carácter informativo y no constituye una recomendación de inversión. "
                  + despedida(dia))
    return "\n\n".join(partes), datos


# Días sin rueda que no son fin de semana (feriados fijos y jornadas sin negociación de BYMA)
SIN_RUEDA = {"01-01", "03-24", "04-02", "05-01", "05-25", "06-20", "07-09", "12-08", "12-25", "12-31"}
SALUDOS = {"12-24": "¡Feliz Nochebuena y feliz Navidad!", "12-30": "¡Feliz año nuevo!"}

def despedida(dia):
    """Saludo de cierre: avisa cuándo sale el próximo episodio y suma el saludo de las fiestas."""
    d = date.fromisoformat(dia)
    prox = d + timedelta(days=1)
    while prox.weekday() >= 5 or prox.strftime("%m-%d") in SIN_RUEDA:
        prox += timedelta(days=1)
    saludo = SALUDOS.get(d.strftime("%m-%d"), "")
    if (prox - d).days == 1:
        cuando = "Nos escuchamos mañana."
    elif d.weekday() == 4 and (prox - d).days == 3:
        cuando = "Que tengas un muy buen fin de semana."
    else:
        cuando = f"Nos escuchamos el {DIAS[prox.weekday()]} {num2words(prox.day, lang='es')}."
    return (saludo + " " + cuando).strip()


# ------------------------------------------------------------ audio
SR = 48000


def campanita(f0=1568.0, dur=3.2, amp=0.5, k=1.0):
    t = np.arange(int(SR * dur)) / SR
    parc = [(1.0, 1.0, 1.4 * k), (2.0, 0.18, 0.6 * k), (2.76, 0.22, 0.45 * k), (5.40, 0.07, 0.18 * k), (8.93, 0.03, 0.08 * k)]
    x = sum(a * np.exp(-t / d) * np.sin(2 * np.pi * f0 * r * t) for r, a, d in parc)
    x *= np.minimum(1, t / 0.004) * (1 + 0.03 * np.sin(2 * np.pi * 5.5 * t))
    return amp * x / np.max(np.abs(x))


def campanadas(golpes, total, ruta, k=1.0):
    y = np.zeros(int(SR * total))
    for t0 in golpes:
        c = campanita(k=k); i = int(t0 * SR); k = min(len(c), len(y) - i); y[i:i + k] += c[:k]
    eco = np.zeros_like(y)
    for d, g in [(0.031, .25), (0.047, .2), (0.071, .15), (0.113, .1)]:
        k = int(d * SR); eco[k:] += g * y[:-k]
    y = 0.9 * (y + eco) / np.max(np.abs(y + eco))
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes((y * 32767).astype(np.int16).tobytes())


# ---- cortina de apertura y cierre (estilo noticiero: acorde que crece + golpe)
def cortina(ruta_ap, ruta_ci):
    sr = 24000; rng = np.random.default_rng(3)
    T = lambda d: np.arange(int(sr * d)) / sr
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    def place(evs, total):
        y = np.zeros(int(sr * total))
        for t0, x in evs:
            i = int(t0 * sr); n = min(len(x), len(y) - i); y[i:i + n] += x[:n]
        return y
    def rev(y, mix=.3):
        o = y.copy()
        for d in rng.uniform(.03, .3, 24):
            k = int(d * sr); o[k:] += mix * np.exp(-d * 5) * y[:-k] * rng.choice([-1, 1])
        return o
    def lp(x, a):
        o = np.empty_like(x); s = 0.0
        for i, v in enumerate(x):
            s = (1 - a) * v + a * s; o[i] = s
        return o
    def pad(notas, d, sube=True):
        t = T(d); x = 0
        for m in notas:
            for det in (-0.12, 0, 0.12):
                ph = 2 * np.pi * hz(m) * (1 + det / 100) * t
                x = x + sum(np.sin(k * ph) / k for k in range(1, 7))
        return x * ((t / d) ** 1.5 if sube else np.exp(-t / 0.9))
    def golpe(notas, d=2.2):
        t = T(d)
        x = sum(np.sin(2 * np.pi * hz(m) * t) * np.exp(-t / 0.7) + 0.4 * np.sin(4 * np.pi * hz(m) * t) * np.exp(-t / 0.3) for m in notas)
        return x + 2 * np.sin(2 * np.pi * hz(36) * t) * np.exp(-t / 0.5)
    ap = rev(place([(0, lp(pad([60, 64, 67, 71, 74], 1.6), .6) * 0.25), (1.6, golpe([48, 60, 64, 67, 72]))], 4))
    ci = rev(place([(0, golpe([53, 60, 65, 69, 72])), (0.6, lp(pad([48, 55, 64, 67, 72], 2.6, False), .7) * 0.25)], 3.6))
    for y, ruta in ((ap, ruta_ap), (ci, ruta_ci)):
        y = 0.89 * y / np.max(np.abs(y))
        with wave.open(ruta, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((y * 32767).astype(np.int16).tobytes())


# Cómo tiene que sonar cada sigla (solo para la voz; el guion escrito queda igual)
PRONUNCIA = {r"\bMEP\b": "mep", r"\bEdenor\b": "Edenór", r"\bCEDEARs?\b": "cedears", r"\bYPFD?\b": "i pe efe", r"\bSupervielle\b": "Superviele", r"\bBYMA\b": "Bima"}


async def locutar(texto, ruta):
    import edge_tts
    for a, b in PRONUNCIA.items(): texto = re.sub(a, b, texto)
    await edge_tts.Communicate(texto, VOZ, rate=VELOCIDAD).save(ruta)


def duracion(ruta):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ruta], capture_output=True, text=True).stdout
    return float(out.strip() or 0)


def grabar(texto, destino):
    tmp = os.path.join(RAIZ, ".tmp_podcast"); os.makedirs(tmp, exist_ok=True)
    cortina(f"{tmp}/apertura.wav", f"{tmp}/cierre.wav")
    asyncio.run(locutar(texto.replace("\n\n", "\n"), f"{tmp}/voz.mp3"))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{tmp}/apertura.wav", "-i", f"{tmp}/voz.mp3", "-i", f"{tmp}/cierre.wav",
                    "-filter_complex", "[0:a]aresample=48000[a];[2:a]aresample=48000[c];[1:a]aresample=48000,adelay=250,apad=pad_dur=0.7[v];[a][v][c]concat=n=3:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=7[o]",
                    "-map", "[o]", "-ac", "1", "-ar", "44100", "-b:a", "128k", destino], check=True)
    shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------ publicación
def feed(eps):
    items = ""
    for e in eps:
        f = datetime.fromisoformat(e["fecha"] + "T19:30:00-03:00")
        items += f"""
    <item>
      <title>{e['titulo']}</title>
      <description>Resumen de mercados del {e['fecha_txt']}: dólar, BCRA, acciones, bonos, tasas, ONs y FCI.</description>
      <enclosure url="{SITIO}/Podcast/{e['archivo']}?v={e['bytes']}" length="{e['bytes']}" type="audio/mpeg"/>
      <guid isPermaLink="false">mercado-argy-{e['fecha']}</guid>
      <pubDate>{format_datetime(f)}</pubDate>
      <itunes:duration>{int(e['duracion'])}</itunes:duration>
    </item>"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>Mercado Contado</title>
    <link>{SITIO}/Podcast/</link>
    <language>es-ar</language>
    <description>Resumen diario del mercado argentino: dólar, BCRA, acciones, bonos, tasas, ONs y fondos comunes. Por @brandoniagustin. Voz generada por IA. No constituye recomendación de inversión.</description>
    <itunes:author>@brandoniagustin</itunes:author>
    <itunes:owner><itunes:name>Mercado Contado</itunes:name><itunes:email>mercadocontadopodcast@gmail.com</itunes:email></itunes:owner>
    <managingEditor>mercadocontadopodcast@gmail.com (Mercado Contado)</managingEditor>
    <itunes:image href="{SITIO}/Podcast/portada.jpg"/>
    <image><url>{SITIO}/Podcast/portada.jpg</url><title>Mercado Contado</title><link>{SITIO}/Podcast/</link></image>
    <itunes:category text="Business"><itunes:category text="Investing"/></itunes:category>
    <itunes:explicit>false</itunes:explicit>{items}
  </channel>
</rss>
"""


CAMPOS_FOTO = ("symbol", "denominationCcy", "settlementType", "trade", "closingPrice", "previousClosingPrice",
               "volume", "volumeAmount", "maturityDate", "tradeHour")


def foto_byma():
    """Cada día hábil guarda la foto del cierre de BYMA (bonos, letras, CEDEARs y volumen de acciones) en data/byma_cierre.json.
    El Panel la usa cuando BYMA no tiene precios (fines de semana y feriados), hasta el próximo día hábil."""
    def todas(ep):
        out = []
        for pg in range(1, 6):
            try:
                j = S.post("https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/" + ep,
                           json={"excludeZeroPxAndQty": False, "T2": False, "T1": True, "T0": False, "page_number": pg}, timeout=40).json()
            except Exception as e:
                print("foto BYMA", ep, e); break
            if isinstance(j, list): out += j; break
            out += j.get("data") or []
            if pg >= ((j.get("content") or {}).get("page_count") or 1): break
        return [{k: x.get(k) for k in CAMPOS_FOTO} for x in out]
    bonos, letras, cedears = todas("public-bonds"), todas("lebacs"), todas("cedears")
    ruta = os.path.join(RAIZ, "data", "byma_cierre.json")
    if not any((x.get("volume") or 0) > 0 for x in bonos + cedears):
        if os.path.exists(ruta):
            print("BYMA sin operaciones hoy: se mantiene la foto anterior."); return
        foto_desde_historico(letras, cedears, ruta); return
    lider = sum(x.get("volumeAmount") or 0 for t0, t1 in ((True, False), (False, True)) for x in byma_lista("leading-equity", t0, t1) if x.get("denominationCcy") == "ARS")
    cau = [{k: x.get(k) for k in ("symbol", "denominationCcy", "daysToMaturity", "maturityDate", "closingPrice", "vwap", "previousClosingPrice", "volumeAmount")}
           for x in byma_lista("cauciones", True, False, False)
           if x.get("denominationCcy") in ("ARS", "USD") and (x.get("volumeAmount") or 0) > 0]
    foto = {"fecha": HOY.isoformat(), "bonos": bonos, "letras": letras, "cedears": cedears,
            "acciones": {"lider": lider, "total": vol_acciones()}, "cauciones": cau}
    os.makedirs(os.path.join(RAIZ, "data"), exist_ok=True)
    json.dump(foto, open(os.path.join(RAIZ, "data", "byma_cierre.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("Foto de BYMA guardada:", len(bonos), "bonos,", len(letras), "letras,", len(cedears), "CEDEARs")


def foto_desde_historico(letras, cedears, ruta):
    """Si todavía no hay foto y BYMA no tiene precios (fin de semana), arma la foto del último cierre
    con las series históricas diarias de BYMA. Se usa una sola vez, para arrancar."""
    import time
    H = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/chart/historical-series/history"
    hasta = int(time.time()); desde = hasta - 12 * 86400

    def hist(sym):
        for _ in range(3):
            try:
                j = S.get(H, params={"symbol": sym + " 24HS", "resolution": "D", "from": desde, "to": hasta}, timeout=20).json()
                if j.get("s") == "ok" and j.get("t"): return j
                return None
            except Exception:
                time.sleep(0.6)
        return None

    def fila(base, ccy, venc=None):
        j = hist(base)
        if not j: return None
        c, v = j["c"][-1], j["v"][-1] or 0
        p = j["c"][-2] if len(j["c"]) > 1 else None
        dia = datetime.fromtimestamp(j["t"][-1], AR).date().isoformat()
        return {"symbol": base, "denominationCcy": ccy, "settlementType": "2", "trade": c, "closingPrice": c, "previousClosingPrice": p,
                "volume": v, "volumeAmount": v * c, "maturityDate": venc, "tradeHour": "17:00:00", "_dia": dia}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:      # de a 6 consultas a la vez, para no tardar demasiado
        ced_a = [f for f in ex.map(lambda x: fila(x["symbol"], "ARS"), [x for x in cedears if x.get("denominationCcy") == "ARS"]) if f]
    top = sorted([f for f in ced_a if f["volume"] > 0], key=lambda f: -f["volumeAmount"])[:80]
    otros = {x["symbol"]: x for x in cedears if x.get("denominationCcy") != "ARS"}
    ced_cd = []
    for f in top:
        for suf, ccy in (("D", "USD"), ("C", "EXT")):
            q = otros.get(f["symbol"] + "." + suf) or otros.get(f["symbol"] + suf)
            if q:
                r = fila(q["symbol"], ccy)
                if r: ced_cd.append(r)
    pesos = ["T15E7", "T30A7", "T30J7", "T31Y7", "TZX27", "TZX28", "TZXA7", "TZXD7", "TZXD8", "TZXM7", "TZXM8", "TZXM9", "TZXO7", "TZXS7", "TZXS8", "TZXY7"]
    pesos += [x["symbol"] for x in letras if x.get("denominationCcy") == "ARS" and re.match(r"^(S|X)\d\d[A-Z]\d$", x["symbol"])]
    venc = {x["symbol"]: x.get("maturityDate") for x in letras}
    bon = [f for f in (fila(s_, "USD") for s_ in ("GD30D", "GD35D", "GD41D", "AL30D", "AL35D", "AL41D")) if f]
    let = []
    for s_ in dict.fromkeys(pesos):
        v_ = venc.get(s_)
        if not v_:
            try:
                fj = S.post("https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/bnown/fichatecnica/especies/general",
                            json={"symbol": s_}, timeout=20).json()
                v_ = ((fj.get("data") or [{}])[0].get("fechaVencimiento") or "")[:10] or None
            except Exception:
                v_ = None
        f = fila(s_, "ARS", v_)
        if f: (let if s_[0] in "SX" else bon).append(f)
    lider = total = 0.0
    for ep in ("leading-equity", "general-equity"):
        syms = [x["symbol"] for x in byma_lista(ep, False, True, excluir=False) if x.get("denominationCcy") == "ARS"]
        with ThreadPoolExecutor(6) as ex:
            for f in ex.map(lambda s_: fila(s_, "ARS"), syms):
                if f:
                    total += f["volumeAmount"]
                    if ep == "leading-equity": lider += f["volumeAmount"]
    todos = bon + let + ced_a + ced_cd
    if not todos: print("No se pudo armar la foto desde el histórico."); return
    dia = max(f["_dia"] for f in todos)
    for f in todos: f.pop("_dia", None)
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    json.dump({"fecha": dia, "bonos": bon, "letras": let, "cedears": ced_a + ced_cd, "acciones": {"lider": lider, "total": total}},
              open(ruta, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("Foto armada desde el histórico de BYMA:", dia, len(bon), "bonos,", len(let), "letras,", len(ced_a + ced_cd), "CEDEARs")


def main():
    if "--solo-guion" not in sys.argv:
        foto_byma()
    texto, datos = guion()
    if texto is None:
        print(f"Hoy ({HOY}) no hubo rueda (último dato de acciones: {datos.get('rueda')}). No se genera episodio.")
        return
    print(texto)
    if "--solo-guion" in sys.argv:
        return
    dia = datos.get("rueda") or HOY.isoformat()
    os.makedirs(os.path.join(RAIZ, "episodios"), exist_ok=True)
    archivo = f"episodios/{dia}.mp3"
    destino = os.path.join(RAIZ, archivo)
    grabar(texto, destino)
    shutil.copyfile(destino, os.path.join(RAIZ, "ultimo.mp3"))

    ruta_j = os.path.join(RAIZ, "episodios.json")
    eps = json.load(open(ruta_j, encoding="utf-8")) if os.path.exists(ruta_j) else []
    for e in eps:   # episodios viejos: los links para compartir pasan al dominio nuevo y la fecha del título va con números
        if e.get("post"):
            e["post"] = e["post"].replace("https://brandoniagustin.github.io", SITIO)
        e["fecha_txt"] = fecha_num(e["fecha"]); e["titulo"] = fecha_num(e["fecha"]).capitalize()
    eps = [e for e in eps if e["fecha"] != dia]
    eps.insert(0, {"fecha": dia, "fecha_txt": fecha_num(dia), "titulo": fecha_num(dia).capitalize(),
                   "archivo": archivo, "duracion": round(duracion(destino), 1), "bytes": os.path.getsize(destino), "guion": texto,
                   "post": post_x(dia, datos)})
    eps.sort(key=lambda e: e["fecha"], reverse=True)
    for viejo in eps[MAX_EPISODIOS:]:                  # se borran los mp3 viejos para no inflar el repo
        p = os.path.join(RAIZ, viejo["archivo"])
        if os.path.exists(p):
            os.remove(p)
    eps = eps[:MAX_EPISODIOS]
    json.dump(eps, open(ruta_j, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    open(os.path.join(RAIZ, "feed.xml"), "w", encoding="utf-8").write(feed(eps))
    print(f"Episodio {dia} listo: {eps[0]['duracion']} s")
    try:   # placa del cierre para historias (si falla, el episodio sale igual)
        import placa
        placa.generar(dia, fecha_num(dia).capitalize(), datos.get("placa") or {})
    except Exception as e:
        print("Placa del cierre:", e)


if __name__ == "__main__":
    main()
