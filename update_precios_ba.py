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


def main():
    os.makedirs("data", exist_ok=True)
    bajadas, errores = {}, {}
    for local, yahoo in leer_tickers():
        try:
            bajadas[local] = (yahoo,) + fetch(yahoo)
            print(f"ok  {local:8s} {yahoo:12s} {len(bajadas[local][2])} ruedas")
        except Exception as e:
            errores[local] = f"{yahoo}: {e}"
            print(f"ERR {local:8s} {yahoo:12s} {e}", file=sys.stderr)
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
