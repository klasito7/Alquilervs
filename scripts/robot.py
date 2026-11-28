"""Robot de Alquilervs: junta los alquileres de las webs de inmobiliarias de fuentes.json
y los guarda en data/avisos.json. Lee poco y despacio (1 pedido cada ~1,5 s)."""
import hashlib
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

RAIZ = Path(__file__).resolve().parent.parent
FUENTES = RAIZ / "fuentes.json"
SALIDA = RAIZ / "data" / "avisos.json"
PAUSA = 1.5
REFRESCAR_DETALLE_DIAS = 2
MAX_DETALLES_POR_FUENTE = 120

SESION = requests.Session()
SESION.headers.update({
    "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36",
    "Accept-Language": "es-AR,es;q=0.9",
})

LOCALIDADES = [
    "Monte Grande", "El Jagüel", "Luis Guillón", "9 de Abril", "Nueve de Abril", "Canning",
    "Tristán Suárez", "Ezeiza", "Llavallol", "Adrogué", "Temperley", "Burzaco", "Turdera",
    "Lomas de Zamora", "Banfield", "José Mármol", "Longchamps", "Glew", "Spegazzini",
]


def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()


def bajar(url):
    time.sleep(PAUSA)
    r = SESION.get(url, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
    return r.text


def es_paginacion(href, base):
    a, b = urlparse(href), urlparse(base)
    if a.netloc != b.netloc:
        return False
    raiz_base = re.sub(r"/page/\d+/?$", "/", b.path)
    if not a.path.startswith(raiz_base.rstrip("/")):
        return False
    return bool(re.search(r"/page/\d+/?$", a.path) or re.search(r"(^|&)(page|pagina|pag|p)=\d+", a.query))


def recorrer_listado(fuente):
    patron = re.compile(fuente["detalle"])
    links, vistas, cola = [], set(), list(fuente["inicio"])
    errores = []
    while cola and len(vistas) < fuente.get("max_paginas", 10):
        url = cola.pop(0)
        if url in vistas:
            continue
        vistas.add(url)
        try:
            html = bajar(url)
        except Exception as e:  # una página caída no frena el resto
            errores.append(f"{url}: {e}")
            continue
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            href = urldefrag(urljoin(url, a["href"]))[0]
            if urlparse(href).netloc != urlparse(url).netloc:
                continue
            if patron.search(urlparse(href).path):
                if href not in links:
                    links.append(href)
            elif es_paginacion(href, url) and href not in vistas and href not in cola:
                cola.append(href)
    if fuente.get("paginas_json"):
        # BuscadorProp carga más resultados con ?infinito=1&pagina=N (devuelve una lista de HTML)
        for n in range(2, fuente.get("max_paginas", 10) + 1):
            base = fuente["inicio"][0]
            url = f"{base}{'&' if '?' in base else '?'}infinito=1&pagina={n}"
            try:
                partes = json.loads(bajar(url))
            except Exception as e:
                errores.append(f"página {n}: {e}")
                break
            if not partes:
                break
            antes = len(links)
            for a in BeautifulSoup("".join(partes), "html.parser").find_all("a", href=True):
                href = urldefrag(urljoin(base, a["href"]))[0]
                if patron.search(urlparse(href).path) and href not in links:
                    links.append(href)
            vistas.add(url)
            if len(links) == antes:
                break
    return links, errores, len(vistas)


def numero(txt):
    txt = txt.strip().replace(".", "").replace(" ", "")
    txt = txt.split(",")[0]
    return int(txt) if txt.isdigit() else None


def buscar_precio(texto):
    for m in re.finditer(r"(USD|U\$S|US\$|u\$s|\$)\s?(\d{1,3}(?:[.\s]\d{3})+|\d{3,})", texto):
        inicio_linea = texto.rfind("\n", 0, m.start()) + 1
        antes = sin_tildes(texto[max(inicio_linea, m.start() - 25):m.start()])
        if "expensa" in antes or "rebaja" in antes or "antes" in antes:
            continue
        valor = numero(m.group(2))
        if not valor:
            continue
        moneda = "USD" if "s" in m.group(1).lower() else "ARS"
        if (moneda == "ARS" and valor >= 30000) or (moneda == "USD" and 100 <= valor <= 20000):
            return valor, moneda
    return None, None


def entero(patron, texto):
    m = re.search(patron, texto, re.I)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def tipo_de(t):
    t = sin_tildes(t)
    if re.search(r"\bph\b", t):
        return "PH"
    if "duplex" in t or "triplex" in t:
        return "Dúplex"
    if "departamento" in t or "depto" in t or "monoambiente" in t:
        return "Departamento"
    if "casa" in t or "chalet" in t:
        return "Casa"
    if "local" in t:
        return "Local"
    if "oficina" in t:
        return "Oficina"
    if "galpon" in t or "deposito" in t:
        return "Galpón"
    if "lote" in t or "terreno" in t:
        return "Terreno"
    if "cochera" in t:
        return "Cochera"
    return "Otro"


def mascotas_de(texto):
    t = sin_tildes(texto)
    if re.search(r"(no se (aceptan|admiten|permiten)|sin|no (acepta|admite|permite)n?|prohibid[oa]s?)\s+(las\s+)?mascotas", t):
        return "no"
    if re.search(r"(se (aceptan|admiten|permiten)|acepta|admite|permite|apto|apta)n?\s+(las\s+)?mascotas|pet\s?friendly|mascotas\s*:\s*si", t):
        return "si"
    return "?"


def localidad_de(direccion, *textos):
    # en la dirección, la primera parte suele ser la calle (hay calles "Luis Guillón", "9 de Abril"...)
    partes = [p for p in (direccion or "").split(",")[1:] if p.strip()]
    if partes:
        t = sin_tildes(",".join(partes))
        hallados = [(t.find(sin_tildes(l)), l) for l in LOCALIDADES if sin_tildes(l) in t]
        if hallados:
            loc = min(hallados)[1]
            return "9 de Abril" if loc == "Nueve de Abril" else loc
    for txt in textos:
        t = sin_tildes(txt)
        for loc in LOCALIDADES:
            if sin_tildes(loc) in t:
                return "9 de Abril" if loc == "Nueve de Abril" else loc
    return ""


def meta(soup, *nombres):
    for n in nombres:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def leer_detalle(url, fuente):
    soup = BeautifulSoup(bajar(url), "html.parser")
    for basura in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        basura.decompose()
    h1 = soup.find("h1")
    titulo = (h1.get_text(" ", strip=True) if h1 else "") or meta(soup, "og:title") or (soup.title.string if soup.title else "")
    titulo = re.sub(r"\s+", " ", titulo).strip()
    descripcion = meta(soup, "og:description", "description")
    imagen = meta(soup, "og:image")
    texto = re.sub(r"[ \t\r\f\v]+", " ", soup.get_text("\n", strip=True))
    precio, moneda = buscar_precio(texto)  # con el texto completo: en algunas webs el precio va al final
    for corte in ("Propiedades relacionadas", "Propiedades similares", "Otras propiedades"):
        i = texto.find(corte)
        if i > 300:
            texto = texto[:i]

    direccion = ""
    for el in soup.select('[class*="address"], [class*="direccion"], [class*="ubicacion"], address'):
        d = el.get_text(" ", strip=True)
        if 4 <= len(d) <= 120:
            direccion = re.sub(r"^(direcci[oó]n|ubicaci[oó]n)\s*:?\s*", "", d, flags=re.I)
            break
    if not direccion:
        m = re.search(r"Direcci[oó]n\s*:?\s*\n?([^\n]{4,90})", texto)
        if m:
            direccion = m.group(1).strip()

    expensas = None
    m = re.search(r"expensas?\s*:?\s*\$\s?(\d{1,3}(?:\.\d{3})+|\d{4,})", texto, re.I) or \
        re.search(r"\$\s?(\d{1,3}(?:\.\d{3})+|\d{4,})\s*\n?\s*de expensas", texto, re.I)
    if m:
        expensas = numero(m.group(1))

    cabecera = f"{titulo} {url}"
    sin = sin_tildes(cabecera + " " + texto[:3000])
    operacion = re.search(r"^(Alquiler temporario|Alquiler temporal|Alquiler|Venta)$", texto, re.M)
    if fuente.get("solo_alquiler"):
        alquiler = True
    elif operacion:
        alquiler = operacion.group(1).startswith("Alquiler")
    else:
        alquiler = "alquiler" in sin_tildes(cabecera) or ("alquiler" in sin and "venta" not in sin_tildes(titulo))
    temporal = bool(re.search(r"alquiler (temporal|temporario)|por (dia|noche|semana)\b", sin)) or bool(operacion and "tempor" in operacion.group(1))

    return {
        "titulo": titulo[:160],
        "precio": precio,
        "moneda": moneda,
        "expensas": expensas,
        "ambientes": entero(r"(\d{1,2})\s*amb", texto) or entero(r"ambientes\s*:?\s*\n?(\d{1,2})", texto),
        "dormitorios": entero(r"(\d{1,2})\s*dorm", texto) or entero(r"(?:habitaci[oó]n(?:es)?|dormitorios?)\s*:?\s*\n?(\d{1,2})", texto),
        "m2": entero(r"(\d{2,4})(?:[.,]\d+)?\s*m(?:2|²|ts2|\n2\b)", texto),
        "tipo": tipo_de(titulo + " " + url),
        "localidad": localidad_de(direccion, titulo, descripcion, texto[:4000]),
        "direccion": direccion[:120],
        "mascotas": mascotas_de(texto),
        "imagen": imagen,
        "descripcion": (descripcion or "")[:300],
        "alquiler": alquiler,
        "temporal": temporal,
    }


def main():
    ahora = datetime.now(timezone.utc)
    hoy = ahora.isoformat(timespec="seconds")
    fuentes = json.loads(FUENTES.read_text(encoding="utf-8"))["fuentes"]
    previo = {}
    if SALIDA.exists():
        try:
            previo = {a["url"]: a for a in json.loads(SALIDA.read_text(encoding="utf-8")).get("avisos", [])}
        except Exception:
            previo = {}

    avisos, estado = [], []
    for f in fuentes:
        print(f"== {f['nombre']}", flush=True)
        info = {"id": f["id"], "nombre": f["nombre"], "web": f.get("web", ""), "ok": False, "cantidad": 0, "error": ""}
        try:
            links, errores, paginas = recorrer_listado(f)
        except Exception as e:
            links, errores, paginas = [], [str(e)], 0
        print(f"   {paginas} páginas, {len(links)} fichas", flush=True)
        if not links:
            info["error"] = ("; ".join(errores) or "no se encontraron fichas")[:300]
            # si la web falla, se mantienen sus avisos anteriores para no perderlos
            viejos = [a for a in previo.values() if a.get("fuente") == f["id"]]
            avisos.extend(viejos)
            info["cantidad"] = len(viejos)
            estado.append(info)
            continue
        cuenta = 0
        for url in links[:MAX_DETALLES_POR_FUENTE]:
            ant = previo.get(url)
            try:
                reciente = ant and ant.get("detalle_fecha") and \
                    ahora - datetime.fromisoformat(ant["detalle_fecha"]) < timedelta(days=REFRESCAR_DETALLE_DIAS)
                datos = {k: ant[k] for k in ant} if reciente else leer_detalle(url, f)
                if not reciente:
                    datos["detalle_fecha"] = hoy
            except Exception as e:
                print(f"   ! {url}: {e}", flush=True)
                if not ant:
                    continue
                datos = dict(ant)
            if not datos.get("alquiler"):
                continue
            datos.update({
                "id": hashlib.sha1(url.encode()).hexdigest()[:12],
                "url": url,
                "fuente": f["id"],
                "fuente_nombre": f["nombre"],
                "visto_primero": (ant or {}).get("visto_primero", hoy),
                "visto_ultimo": hoy,
            })
            avisos.append(datos)
            cuenta += 1
        info.update({"ok": True, "cantidad": cuenta, "error": "; ".join(errores)[:300]})
        estado.append(info)
        print(f"   {cuenta} alquileres", flush=True)

    avisos.sort(key=lambda a: a.get("visto_primero", ""), reverse=True)
    SALIDA.parent.mkdir(exist_ok=True)
    SALIDA.write_text(json.dumps({"actualizado": hoy, "fuentes": estado, "avisos": avisos},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Listo: {len(avisos)} avisos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
