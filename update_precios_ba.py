#!/usr/bin/env python3
"""Genera data/precios_ba.json: precios de BYMA (sufijo .BA en Yahoo) para valuar
carteras día por día a partir de los Movimientos de Balanz.

Lee tickers_ba.txt (TICKER_BALANZ[=SIMBOLO_YAHOO]). Si no se indica símbolo, usa TICKER.BA.
Guarda el cierre SIN ajustar por dividendos (sí por splits): los dividendos, cupones y
amortizaciones entran como efectivo en los Movimientos, así no se cuentan dos veces.
Formato:
  {"updated": "AAAA-MM-DD", "dates": [...],
   "series": {"AL30": {"y": "AL30.BA", "cur": "ARS", "p": [precio|null, ...]}, ...},
   "errores": {"XXX": "motivo"}}
"""
import json, urllib.request, datetime, os, time, sys

UA = {"User-Agent": "Mozilla/5.0 (compatible; IGZ-precios-ba/1.0)"}
HOSTS = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]
RANGE = "10y"


def leer_tickers(path="tickers_ba.txt"):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            local, _, yahoo = line.partition("=")
            local = local.strip().upper()
            out.setdefault(local, (yahoo.strip() or local + ".BA").upper())
    return list(out.items())


def fetch(sym):
    last = None
    for h in HOSTS:
        for _ in range(2):
            try:
                url = f"https://{h}/v8/finance/chart/{sym}?range={RANGE}&interval=1d"
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                    d = json.load(r)
                res = d["chart"]["result"][0]
                cur = (res.get("meta") or {}).get("currency") or "ARS"
                ts = res.get("timestamp") or []
                close = res["indicators"]["quote"][0]["close"]
                out = {}
                for t, c in zip(ts, close):
                    if c is not None and c > 0:
                        out[datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d")] = float(c)
                if out:
                    return cur, out
                raise RuntimeError("serie vacía")
            except Exception as e:
                last = e
                time.sleep(1.2)
    raise RuntimeError(str(last))


def fetch_data912(local):
    """Respaldo para CEDEARs, bonos y acciones locales que Yahoo no tiene (data912.com)."""
    last = None
    for tipo in ("cedears", "bonds", "stocks"):
        try:
            url = f"https://data912.com/historical/{tipo}/{local}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                d = json.load(r)
            if not isinstance(d, list) or not d:
                raise RuntimeError(str(d)[:80])
            out = {x["date"][:10]: float(x["c"]) for x in d if x.get("c")}
            if len(out) >= MIN_RUEDAS:
                cur = "USD" if tipo != "cedears" and local[-1] in "DC" and len(local) >= 4 else "ARS"
                return f"data912:{local}", cur, out
        except Exception as e:
            last = e
        time.sleep(0.5)
    raise RuntimeError(f"data912: {last}")


MIN_RUEDAS = 60


def precios_vivos():
    """Precio de hoy de ON, bonos y letras (data912, cada 100 nominales -> por nominal).
    Las ON no tienen historia en ninguna fuente gratuita: se junta un precio por día."""
    out = {}
    for panel in ("arg_corp", "arg_bonds", "arg_notes"):
        for intento in range(4):
            try:
                url = f"https://data912.com/live/{panel}"
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
                    datos = json.load(r)
                n = 0
                for x in datos:
                    px = x.get("c") or 0
                    if not px and x.get("px_bid") and x.get("px_ask"):  # sin cierre todavía: punta media
                        px = (x["px_bid"] + x["px_ask"]) / 2
                    if px:
                        out.setdefault(str(x["symbol"]).strip().upper(), float(px) / 100)
                        n += 1
                print(f"data912 {panel}: {len(datos)} especies, {n} con precio", flush=True)
                if n:
                    break
            except Exception as e:
                print(f"ERR data912 {panel}: {e}", file=sys.stderr, flush=True)
            time.sleep(5)
    return out


def rueda(ahora):
    """Fecha a la que corresponde el precio: antes de las 11 (apertura) es el de la rueda anterior."""
    d = ahora.date()
    if ahora.hour < 11:
        d -= datetime.timedelta(days=1)
    while d.weekday() > 4:
        d -= datetime.timedelta(days=1)
    return d.isoformat()


def series_previas(path="data/precios_ba.json"):
    try:
        with open(path) as f:
            j = json.load(f)
        return {k: {d: p for d, p in zip(j["dates"], s["p"]) if p}
                for k, s in j["series"].items() if s["y"].startswith("diario:")}
    except Exception:
        return {}


def main():
    os.makedirs("data", exist_ok=True)
    bajadas, errores = {}, {}
    vivos, previas = precios_vivos(), series_previas()
    hoy = rueda(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=3))
    print(f"precios vivos: {len(vivos)} · rueda {hoy}", flush=True)
    for local, yahoo in leer_tickers():
        err = None
        try:
            cur, serie = fetch(yahoo)
            if len(serie) < MIN_RUEDAS:
                raise RuntimeError(f"solo {len(serie)} ruedas")
            bajadas[local] = (yahoo, cur, serie)
        except Exception as e:
            err = f"{yahoo}: {e}"
            try:
                bajadas[local] = fetch_data912(local)
            except Exception as e2:
                serie = dict(previas.get(local, {}))
                if local in vivos:
                    serie[hoy] = vivos[local]
                if serie:
                    cur = "USD" if local[-1] in "DC" and len(local) >= 4 else "ARS"
                    bajadas[local] = (f"diario:{local}", cur, serie)
                else:
                    errores[local] = f"{err} | {e2}"
        if local in bajadas:
            print(f"ok  {local:8s} {bajadas[local][0]:14s} {len(bajadas[local][2])} ruedas")
        else:
            print(f"ERR {local:8s} {errores[local]}", file=sys.stderr)
        time.sleep(0.3)
    if not bajadas:
        raise SystemExit("No bajé ningún precio: no escribo nada.")
    dates = sorted({d for _, _, s in bajadas.values() for d in s})
    series = {k: {"y": y, "cur": cur, "p": [float(f"{s[d]:.6g}") if d in s else None for d in dates]}
              for k, (y, cur, s) in bajadas.items()}
    with open("data/precios_ba.json", "w") as f:
        json.dump({"updated": datetime.date.today().isoformat(),
                   "fuente": "Yahoo Finance (BYMA, .BA), cierre sin ajustar por dividendos",
                   "dates": dates, "series": series, "errores": errores}, f, separators=(",", ":"))
    print(f"OK · {len(series)} series · {len(dates)} ruedas · {len(errores)} errores")


if __name__ == "__main__":
    main()
