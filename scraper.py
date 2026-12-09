import json
import os
import re
import subprocess
from datetime import datetime, timezone, timedelta

import requests
import urllib3
from playwright.sync_api import sync_playwright

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BOT_TZ = timezone(timedelta(hours=-4))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
OUTPUT_FILE = "tasas.json"


def to_float(s):
    if not s:
        return None
    s = re.sub(r"[^\d.,]", "", s.strip()).replace(",", ".")
    try:
        return round(float(s), 4)
    except ValueError:
        return None


def http_get(url, timeout=20):
    resp = requests.get(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "es-BO,es;q=0.9,en;q=0.8",
        },
        timeout=timeout,
        verify=False,
    )
    resp.raise_for_status()
    return resp.text


def load_previous():
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


# ---------------------------------------------------------------------------
# 1. FUENTES DIRECTAS (HTTP / API JSON)
# ---------------------------------------------------------------------------

def get_binance_usdt():
    url = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"
    out = {"compra": None, "venta": None, "estado": "ok"}
    for trade_type, key in [("BUY", "compra"), ("SELL", "venta")]:
        resp = requests.post(
            url,
            json={
                "fiat": "BOB",
                "page": 1,
                "rows": 5,
                "tradeType": trade_type,
                "asset": "USDT",
                "payTypes": [],
            },
            headers={"User-Agent": UA, "Content-Type": "application/json"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        prices = [float(x["adv"]["price"]) for x in data.get("data", [])]
        out[key] = prices[0] if prices else None
    return out


def get_bcb_tco(today):
    html = http_get("https://www.bcb.gob.bo/")
    m = re.search(r'class="bcb-tco-num"[^>]*>\s*([0-9.,]+)', html)
    tco = to_float(m.group(1)) if m else None
    if tco is None:
        raise ValueError("No se encontro bcb-tco-num en portada BCB")
    return {"tco_compra": tco, "fecha": today, "estado": "ok"}


def get_bnb(today):
    html = http_get("https://www.bnb.com.bo/PortalBNB/Principal/BancaPersonas")
    m_c = re.search(r'D[oó]lar\s+Compra\s*</span>\s*<span[^>]*>\s*([0-9.,]+)', html, re.I | re.S)
    m_v = re.search(r'D[oó]lar\s+Venta\s*</span>\s*<span[^>]*>\s*([0-9.,]+)', html, re.I | re.S)
    compra = to_float(m_c.group(1)) if m_c else None
    venta = to_float(m_v.group(1)) if m_v else None
    if compra is None and venta is None:
        raise ValueError("No se encontraron tasas en HTML de BNB")
    return {"banco": "Banco Nacional de Bolivia", "compra": compra, "venta": venta, "fecha": today, "estado": "ok"}


def get_fie(today):
    resp = requests.post(
        "https://www.bancofie.com.bo/api/tcl",
        json={},
        headers={
            "User-Agent": UA,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.bancofie.com.bo/",
        },
        timeout=15,
        verify=False,
    )
    resp.raise_for_status()
    data = resp.json()
    doc = data.get("resultado", {}).get("documento", "")
    hoy = data.get("hoy", "")[:10] or today
    m_c = re.search(r'D[oó]lar\s+Compra:\s*([0-9.,]+)', doc, re.I)
    m_v = re.search(r'D[oó]lar\s+Venta:\s*([0-9.,]+)', doc, re.I)
    compra = to_float(m_c.group(1)) if m_c else None
    venta = to_float(m_v.group(1)) if m_v else None
    if compra is None and venta is None:
        raise ValueError("No se encontraron tasas en respuesta JSON de Banco FIE")
    return {"banco": "Banco FIE", "compra": compra, "venta": venta, "fecha": hoy, "estado": "ok"}


def get_bisa(today):
    html = http_get("https://www.bisa.com/")
    m_c = re.search(r'D[oó]lar\s+Compra\s*</b>\s*([0-9.,]+)', html, re.I)
    m_v = re.search(r'D[oó]lar\s+Venta\s*</b>\s*([0-9.,]+)', html, re.I)
    compra = to_float(m_c.group(1)) if m_c else None
    venta = to_float(m_v.group(1)) if m_v else None
    if compra is None and venta is None:
        raise ValueError("No se encontraron tasas en HTML de Banco BISA")
    return {"banco": "Banco BISA", "compra": compra, "venta": venta, "fecha": today, "estado": "ok"}


def get_bancosol(today):
    html = http_get("https://www.bancosol.com.bo/")
    m = re.search(
        r'Tipo\s+de\s+cambio\s+compra:</strong>\s*([0-9.,]+).*?Tipo\s+de\s+cambio\s+venta</strong>:\s*([0-9.,]+)',
        html,
        re.I | re.S,
    )
    if not m:
        raise ValueError("No se encontraron tasas en HTML de BancoSol")
    return {
        "banco": "BancoSol",
        "compra": to_float(m.group(1)),
        "venta": to_float(m.group(2)),
        "fecha": today,
        "estado": "ok",
    }


def get_bcp(today):
    try:
        html = http_get("https://www.bcp.com.bo/")
    except Exception:
        # BCP cierra conexiones TLS simples de Python; curl con HTTP/2 funciona directo
        res = subprocess.run(
            ["curl", "-s", "-L", "--max-time", "25", "-A", UA, "https://www.bcp.com.bo/"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        html = res.stdout
    m_c = re.search(r'D[oó]lar\s+Compra:\s*([0-9.,]+)', html, re.I)
    m_v = re.search(r'D[oó]lar\s+Venta:\s*([0-9.,]+)', html, re.I)
    compra = to_float(m_c.group(1)) if m_c else None
    venta = to_float(m_v.group(1)) if m_v else None
    if compra is None and venta is None:
        raise ValueError("No se encontraron tasas en HTML de BCP")
    return {"banco": "Banco de Crédito de Bolivia", "compra": compra, "venta": venta, "fecha": today, "estado": "ok"}


def get_banco_union(today):
    html = http_get("https://www.bancounion.com.bo/")
    m = re.search(r'Compra\s+BOB:\s*([0-9.,]+)\s*/\s*Venta:\s*([0-9.,]+)', html, re.I)
    if not m:
        raise ValueError("No se encontraron tasas en HTML de Banco Union")
    return {
        "banco": "Banco Unión",
        "compra": to_float(m.group(1)),
        "venta": to_float(m.group(2)),
        "fecha": today,
        "estado": "ok",
    }


# ---------------------------------------------------------------------------
# 2. FUENTES CON NAVEGADOR REAL (PLAYWRIGHT) PARA JS / WAF
# ---------------------------------------------------------------------------

def scrape_playwright_banks(today):
    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=UA,
            locale="es-BO",
            viewport={"width": 1366, "height": 768},
            ignore_https_errors=True,
        )

        # --- BMSC ---
        try:
            page = context.new_page()
            # Bloquear imagenes, fuentes y analitica para evitar timeouts en servidores lentos
            page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font", "stylesheet")
                or "googletagmanager" in route.request.url
                or "google-analytics" in route.request.url
                else route.continue_(),
            )
            page.goto("https://www.bmsc.com.bo/", wait_until="commit", timeout=50000)
            page.wait_for_function(
                "() => /Compra\\s*:\\s*\\d+[.,]\\d{2}/.test(document.body ? document.body.textContent : '')",
                timeout=30000,
            )
            text = page.evaluate("() => document.body.textContent || ''")
            m = re.search(
                r'D[oó]lar\s*:\s*Compra\s*:\s*([0-9]+[.,][0-9]{2})\s*Venta\s*:\s*([0-9]+[.,][0-9]{2})',
                text,
                re.I | re.S,
            )
            if not m:
                m_c = re.search(r'Compra\s*:\s*([0-9]+[.,][0-9]{2})', text, re.I)
                m_v = re.search(r'Venta\s*:\s*([0-9]+[.,][0-9]{2})', text, re.I)
                compra = to_float(m_c.group(1)) if m_c else None
                venta = to_float(m_v.group(1)) if m_v else None
            else:
                compra = to_float(m.group(1))
                venta = to_float(m.group(2))
            if compra is None and venta is None:
                raise ValueError("No se encontro Compra/Venta en texto renderizado de BMSC")
            results["Banco Mercantil Santa Cruz"] = {
                "banco": "Banco Mercantil Santa Cruz",
                "compra": compra,
                "venta": venta,
                "fecha": today,
                "estado": "ok",
            }
            page.close()
        except Exception as e:
            results["Banco Mercantil Santa Cruz"] = {"banco": "Banco Mercantil Santa Cruz", "error": str(e)}

        # --- Banco Ganadero ---
        try:
            page = context.new_page()
            page.goto("https://www.bg.com.bo/", wait_until="networkidle", timeout=35000)
            page.wait_for_timeout(2500)
            text = page.inner_text("body")
            m_c = re.search(r'Compra\s*[:\-]?\s*(?:Bs\.?)?\s*([0-9]+[.,][0-9]{2})', text, re.I)
            m_v = re.search(r'Venta\s*[:\-]?\s*(?:Bs\.?)?\s*([0-9]+[.,][0-9]{2})', text, re.I)
            compra = to_float(m_c.group(1)) if m_c else None
            venta = to_float(m_v.group(1)) if m_v else None
            if compra is None and venta is None:
                raise ValueError("No se encontro Compra/Venta en texto renderizado de BG")
            results["Banco Ganadero"] = {
                "banco": "Banco Ganadero",
                "compra": compra,
                "venta": venta,
                "fecha": today,
                "estado": "ok",
            }
            page.close()
        except Exception as e:
            results["Banco Ganadero"] = {"banco": "Banco Ganadero", "error": str(e)}

        # --- Banco Economico ---
        try:
            page = context.new_page()
            page.goto("https://www.baneco.com.bo/", wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(5000)
            text = page.inner_text("body")
            if "incapsula" in text.lower() or len(text.strip()) < 100:
                raise ValueError("Bloqueado por Incapsula WAF")
            m_c = re.search(r'Compra\s*[:\-]?\s*(?:Bs\.?)?\s*([0-9]+[.,][0-9]{2})', text, re.I)
            m_v = re.search(r'Venta\s*[:\-]?\s*(?:Bs\.?)?\s*([0-9]+[.,][0-9]{2})', text, re.I)
            compra = to_float(m_c.group(1)) if m_c else None
            venta = to_float(m_v.group(1)) if m_v else None
            if compra is None and venta is None:
                raise ValueError("No se encontro Compra/Venta en texto renderizado de Baneco")
            results["Banco Económico"] = {
                "banco": "Banco Económico",
                "compra": compra,
                "venta": venta,
                "fecha": today,
                "estado": "ok",
            }
            page.close()
        except Exception as e:
            results["Banco Económico"] = {"banco": "Banco Económico", "error": str(e)}

        browser.close()
    return results


def merge_bank_with_previous(name, current, prev_map):
    if "error" not in current:
        return current
    prev = prev_map.get(name)
    if prev and (prev.get("compra") is not None or prev.get("venta") is not None):
        return {
            "banco": name,
            "compra": prev.get("compra"),
            "venta": prev.get("venta"),
            "fecha": prev.get("fecha"),
            "estado": f"cached ({current['error']})",
        }
    return {
        "banco": name,
        "compra": None,
        "venta": None,
        "fecha": None,
        "estado": f"error ({current['error']})",
    }


def main():
    now_bot = datetime.now(BOT_TZ)
    today = now_bot.strftime("%Y-%m-%d")
    prev = load_previous()
    prev_bancos = {b["banco"]: b for b in prev.get("bancos", []) if "banco" in b}

    # 1. Binance P2P
    try:
        binance = get_binance_usdt()
        print("[OK] Binance P2P:", binance)
    except Exception as e:
        print("[WARN] Binance P2P fallo:", e)
        binance = prev.get("binance_usdt", {"compra": None, "venta": None})
        binance["estado"] = f"error ({e})"

    # 2. BCB
    try:
        bcb = get_bcb_tco(today)
        print("[OK] BCB:", bcb)
    except Exception as e:
        print("[WARN] BCB fallo:", e)
        bcb = prev.get("bcb", {"tco_compra": None, "fecha": None})
        bcb["estado"] = f"error ({e})"

    # 3. Bancos directos
    bancos_final = []
    direct_map = [
        ("Banco Nacional de Bolivia", get_bnb),
        ("Banco FIE", get_fie),
        ("Banco BISA", get_bisa),
        ("BancoSol", get_bancosol),
        ("Banco Unión", get_banco_union),
        ("Banco de Crédito de Bolivia", get_bcp),
    ]
    for name, fn in direct_map:
        try:
            res = fn(today)
            print(f"[OK] {name}: compra={res['compra']} venta={res['venta']}")
            bancos_final.append(res)
        except Exception as e:
            print(f"[WARN] {name} fallo: {e}")
            bancos_final.append(merge_bank_with_previous(name, {"error": str(e)}, prev_bancos))

    # 4. Bancos con Playwright
    pw_results = scrape_playwright_banks(today)
    for name, res in pw_results.items():
        if "error" not in res:
            print(f"[OK] {name} (Playwright): compra={res['compra']} venta={res['venta']}")
        else:
            print(f"[WARN] {name} (Playwright) fallo: {res['error']}")
        bancos_final.append(merge_bank_with_previous(name, res, prev_bancos))

    bancos_final.sort(key=lambda x: x["banco"])

    output = {
        "actualizado_bot": now_bot.strftime("%Y-%m-%d %H:%M:%S"),
        "binance_usdt": binance,
        "bcb": bcb,
        "bancos": bancos_final,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\nArchivo {OUTPUT_FILE} generado correctamente.")


if __name__ == "__main__":
    main()
