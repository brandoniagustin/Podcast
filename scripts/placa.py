"""Placa vertical (1080 x 1920) con el cierre del día, para historias de Instagram y estados de WhatsApp.
La genera el bot del podcast junto con cada episodio: historias/ultimo.jpg y historias/AAAA-MM-DD.jpg."""
import os
from PIL import Image, ImageDraw, ImageFont, ImageFilter

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FUENTES = os.path.join(RAIZ, "assets", "fuentes")
W, H = 1080, 1920
BG1, BG2 = (11, 15, 20), (21, 27, 35)
GOLD, CEL, WHITE, MUT, GREEN = (214, 168, 75), (116, 172, 223), (236, 240, 245), (139, 151, 166), (29, 185, 84)
UP, DN, CARD, LINE, OSC = (52, 199, 89), (239, 83, 80), (19, 25, 33), (40, 49, 61), (11, 18, 32)
ORDEN = ["inflacion", "mep", "ccl", "a3500", "futuro", "merval", "riesgo", "bcra", "caucion"]
GUARDAR = 30   # placas que quedan en el repo


def f(nombre, tam):
    return ImageFont.truetype(os.path.join(FUENTES, nombre), tam)


def fondo():
    im = Image.new("RGB", (W, H), BG1)
    d = ImageDraw.Draw(im)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(BG1[i] + (BG2[i] - BG1[i]) * t) for i in range(3)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([-W * 0.3, -H * 0.25, W * 1.3, H * 0.35], fill=(116, 172, 223, 40))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    im.paste(glow, (0, 0), glow)
    return im


def centro(d, y, txt, font, fill, cx=W / 2):
    d.text((cx - d.textlength(txt, font=font) / 2, y), txt, font=font, fill=fill)


def marca(d, y, e=0.8):
    centro(d, y, "Mercado Argy", f("LiberationSerif-Italic.ttf", int(40 * e)), CEL)
    centro(d, y + 50 * e, "MERCADO CONTADO", f("Inter-Black.otf", int(92 * e)), WHITE)
    a, cx, yb = 180 * e, W / 2, y + 160 * e
    s = a / 3
    d.rounded_rectangle([cx - a / 2, yb, cx - a / 2 + s - 4, yb + 8], 4, fill=CEL)
    d.rounded_rectangle([cx - s / 2 + 2, yb, cx + s / 2 - 2, yb + 8], 4, fill=WHITE)
    d.rounded_rectangle([cx + a / 2 - s + 4, yb, cx + a / 2, yb + 8], 4, fill=CEL)


def spoti(d, cx, cy, r, bg, fg):
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg)
    for yo, hw, wd in [(-0.30, 0.62, 0.13), (0.02, 0.51, 0.11), (0.30, 0.40, 0.09)]:
        w_ = r * hw; h_ = w_ * 0.55; yc = cy + yo * r + h_ * 0.55
        d.arc([cx - w_, yc - h_, cx + w_, yc + h_], 200, 340, fill=fg, width=max(2, int(r * wd)))


def tri(d, x, y, s, arriba, col):
    d.polygon([(x, y + s), (x + s, y + s), (x + s / 2, y)] if arriba else [(x, y), (x + s, y), (x + s / 2, y + s)], fill=col)


def tarjeta(d, x, y, gw, gh, lab, val, var=None, up=None, sub=None):
    """up: None = texto neutro; True/False = sube/baja (verde/rojo); (flecha, bueno) cuando bajar es bueno (riesgo país)."""
    d.rounded_rectangle([x, y, x + gw, y + gh], 26, fill=CARD, outline=LINE, width=2)
    cx = x + gw / 2
    centro(d, y + 26, lab, f("Inter-SemiBold.otf", 28), MUT, cx)
    tam = 60
    while d.textlength(val, font=f("Inter-ExtraBold.otf", tam)) > gw - 60:
        tam -= 2
    centro(d, y + 78, val, f("Inter-ExtraBold.otf", tam), WHITE, cx)
    if var and up is not None and var.strip("0,%") == "":   # 0,00%: sin cambios, en gris
        var, up = "sin cambios", None
    if var:
        if up is None:
            centro(d, y + 174, var, f("Inter-SemiBold.otf", 27), WHITE, cx)
        else:
            flecha, bueno = up if isinstance(up, tuple) else (up, up)
            col, fv = (UP if bueno else DN), f("Inter-Bold.otf", 32)
            xs = cx - (34 + d.textlength(var, font=fv)) / 2
            tri(d, xs, y + 178, 22, flecha, col)
            d.text((xs + 34, y + 170), var, font=fv, fill=col)
    if sub:
        fs = f("Inter-Medium.otf", 22)
        while d.textlength(sub, font=fs) > gw - 30 and fs.size > 16:
            fs = f("Inter-Medium.otf", fs.size - 1)
        centro(d, y + 212, sub, fs, MUT, cx)


def generar(dia, fecha_txt, tarjetas):
    """tarjetas: {clave: (etiqueta, valor, variación, up, aclaración)}. Devuelve la ruta de la placa o None."""
    claves = [k for k in ORDEN if k in tarjetas]
    if len(claves) > 8 and "futuro" in claves:   # entran 8: el día de la inflación sale el futuro
        claves.remove("futuro")
    items = [tarjetas[k] for k in claves[:8]]
    if len(items) < 4:
        print("Placa: pocos datos, no se genera")
        return None
    im = fondo(); d = ImageDraw.Draw(im)
    marca(d, 70)
    centro(d, 250, "CIERRE DEL MERCADO", f("Inter-Bold.otf", 34), GOLD)
    centro(d, 300, fecha_txt, f("Inter-ExtraBold.otf", 54), WHITE)
    x0, y0, gw, gh, gap = 60, 400, 465, 250, 24
    filas = (len(items) + 1) // 2
    for i, it in enumerate(items):
        c, r = i % 2, i // 2
        x = x0 + c * (gw + gap) if not (i == len(items) - 1 and len(items) % 2) else (W - gw) / 2   # la última sola, al medio
        tarjeta(d, x, y0 + r * (gh + gap), gw, gh, *it)
    # podcast (bloque centrado)
    y = y0 + filas * (gh + gap) + 20
    f1, f2, fu = f("Inter-ExtraBold.otf", 38), f("Inter-Medium.otf", 30), f("Inter-Bold.otf", 32)
    t1, t2, t = "Escuchá el cierre en 3 minutos", "Podcast diario con voz IA", "Seguilo en Spotify"
    pw = d.textlength(t, font=fu) + 110
    tw = max(d.textlength(t1, font=f1), d.textlength(t2, font=f2), pw)
    bx = int((W - (170 + 35 + tw)) / 2); tx = bx + 170 + 35
    try:
        cov = Image.open(os.path.join(RAIZ, "portada.jpg")).convert("RGB").resize((170, 170), Image.LANCZOS)
        m = Image.new("L", (170, 170), 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, 169, 169], 22, fill=255)
        im.paste(cov, (bx, y), m); d = ImageDraw.Draw(im)
    except Exception as e:
        print("Placa: sin tapa del podcast", e)
    spoti(d, bx + 160, y + 160, 28, GREEN, OSC)
    d.text((tx, y + 18), t1, font=f1, fill=WHITE)
    d.text((tx, y + 70), t2, font=f2, fill=MUT)
    d.rounded_rectangle([tx, y + 112, tx + pw, y + 170], 29, fill=GREEN)
    spoti(d, tx + 36, y + 141, 20, OSC, GREEN); d.text((tx + 68, y + 124), t, font=fu, fill=OSC)
    # link y fuentes
    # el espacio entre el podcast y el link queda libre para el sticker de enlace de Instagram
    centro(d, 1820, "mercadocontado.com.ar", f("Inter-SemiBold.otf", 32), CEL)
    centro(d, 1866, "Información pública de BYMA, A3 y BCRA · No es recomendación de inversión", f("Inter-Medium.otf", 22), MUT)
    carpeta = os.path.join(RAIZ, "historias")
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, f"{dia}.jpg")
    im.save(ruta, quality=90)
    im.save(os.path.join(carpeta, "ultimo.jpg"), quality=90)
    viejas = sorted(x for x in os.listdir(carpeta) if x[:2] == "20" and x.endswith(".jpg"))
    for x in viejas[:-GUARDAR]:
        os.remove(os.path.join(carpeta, x))
    print("Placa del cierre lista:", ruta)
    return ruta
