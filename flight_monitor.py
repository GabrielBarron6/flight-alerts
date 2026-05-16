#!/usr/bin/env python3
"""
flight_monitor.py — Monitorea precios de vuelos y manda alertas a Telegram
                    cuando bajen de un umbral o aparezca un nuevo mínimo.

Filtro de tránsito sin visa para pasaporte mexicano incluido.

Uso:
    python flight_monitor.py             # usa config.yaml
    python flight_monitor.py mi.yaml     # config alterna

Variables de entorno requeridas:
    AMADEUS_API_KEY, AMADEUS_API_SECRET    (alta gratis en developers.amadeus.com)
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID   (crea un bot con @BotFather)
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml
from amadeus import Client, ResponseError

# ──────────────────────────────────────────────────────────────────────────
# Filtro de tránsito SIN visa para pasaporte mexicano
# (ajusta a tu pasaporte si es necesario)
# ──────────────────────────────────────────────────────────────────────────

# Aeropuertos donde un mexicano puede transitar sin visa ni eTA
SAFE_TRANSIT_AIRPORTS = {
    # Schengen (90 días visa-free)
    "AMS", "CDG", "ORY", "FRA", "MUC", "MAD", "BCN", "FCO", "MXP", "LIN",
    "VIE", "ZRH", "GVA", "HEL", "CPH", "ARN", "BRU", "LIS", "OPO", "BER",
    "DUS", "HAM", "PRG", "WAW", "BUD", "ATH", "NCE", "TLS", "VLC", "AGP",
    # Reino Unido (6 meses visa-free)
    "LHR", "LGW", "MAN", "STN", "LCY", "EDI", "BHX",
    # Turquía (e-visa / visa-free)
    "IST", "SAW", "ESB",
    # Corea del Sur (90 días visa-free)
    "ICN", "GMP", "PUS",
    # Golfo (visa-free)
    "DOH", "DXB", "AUH", "SHJ", "BAH",
    # HK / Singapur / Malasia (visa-free)
    "HKG", "SIN", "KUL",
    # Japón (90 días visa-free) — típico destino
    "NRT", "HND", "KIX", "ITM", "NGO", "FUK", "OKA",
    # México (origen)
    "MEX", "GDL", "MTY", "CUN", "TIJ", "BJX", "PVR", "SJD",
}

# Aeropuertos PROHIBIDOS (requieren visa/eTA para mexicanos incluso en tránsito)
UNSAFE_TRANSIT_AIRPORTS = {
    # USA — visa US obligatoria, no hay tránsito sin visa
    "IAH", "HOU", "DFW", "LAX", "SFO", "ORD", "JFK", "LGA", "EWR", "BOS",
    "SEA", "MIA", "ATL", "PHX", "DEN", "LAS", "SLC", "MSP", "DTW", "CLT",
    "PHL", "IAD", "DCA", "MCO", "TPA", "SAN", "PDX", "BWI", "MEM", "MCI",
    "STL", "CVG", "PIT", "RDU", "AUS", "SJC", "OAK", "SMF", "HNL", "ANC",
    # Canadá — eTA requerida desde feb 2024 para mexicanos sin visa US
    "YYZ", "YVR", "YUL", "YYC", "YOW", "YEG", "YWG", "YHZ", "YQB",
    # China continental — visa requerida (TWOV existe pero es complicado)
    "PEK", "PVG", "CAN", "SZX", "CTU", "XIY", "CKG", "HGH", "NKG", "WUH",
    "KMG", "TAO", "XMN", "TSN", "HAK",
    # Australia / NZ — eTA requerida
    "SYD", "MEL", "BNE", "PER", "AKL", "CHC",
}


def is_visa_safe(offer: dict) -> tuple[bool, str | None]:
    """Devuelve (True, None) si todos los tránsitos son sin visa;
    (False, IATA) con el aeropuerto problemático en caso contrario."""
    for itinerary in offer.get("itineraries", []):
        segments = itinerary.get("segments", [])
        # los puntos de tránsito son las llegadas de todos los segmentos menos el último
        for seg in segments[:-1]:
            code = seg["arrival"]["iataCode"]
            if code in UNSAFE_TRANSIT_AIRPORTS:
                return False, code
            if code not in SAFE_TRANSIT_AIRPORTS:
                # estricto: solo whitelist
                return False, code
    return True, None


# ──────────────────────────────────────────────────────────────────────────
# Búsqueda y notificación
# ──────────────────────────────────────────────────────────────────────────

def search_offers(amadeus: Client, origin: str, dest: str, dep_date: str,
                  ret_date: str | None, adults: int, currency: str) -> list[dict]:
    """Llama Amadeus flight_offers_search y devuelve la lista de ofertas."""
    params = {
        "originLocationCode": origin,
        "destinationLocationCode": dest,
        "departureDate": dep_date,
        "adults": adults,
        "currencyCode": currency,
        "max": 50,
    }
    if ret_date:
        params["returnDate"] = ret_date
    try:
        return amadeus.shopping.flight_offers_search.get(**params).data
    except ResponseError as e:
        print(f"  ⚠️  Amadeus error: {e}", file=sys.stderr)
        return []


def send_telegram(token: str | None, chat_id: str | None, message: str) -> bool:
    """Manda un mensaje por bot de Telegram. Silenciosamente no-op si faltan
    credenciales — útil para correr localmente sin notificaciones."""
    if not token or not chat_id:
        print("  ℹ️  Telegram no configurado, saltando notificación.")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "Markdown",
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        if not r.ok:
            print(f"  ⚠️  Telegram respondió {r.status_code}: {r.text}", file=sys.stderr)
        return r.ok
    except requests.RequestException as e:
        print(f"  ⚠️  Error mandando Telegram: {e}", file=sys.stderr)
        return False


def format_offer(offer: dict) -> str:
    """Texto Markdown legible para la notificación."""
    price = offer["price"]["total"]
    currency = offer["price"]["currency"]
    lines = [f"💰 *{price} {currency}*"]
    for i, it in enumerate(offer.get("itineraries", [])):
        segs = it["segments"]
        route = segs[0]["departure"]["iataCode"]
        for s in segs:
            route += f" → {s['arrival']['iataCode']}"
        dep = segs[0]["departure"]["at"][:16].replace("T", " ")
        dur = it.get("duration", "").replace("PT", "").lower()
        leg = "Ida" if i == 0 else "Vuelta"
        lines.append(f"*{leg}:* `{route}` · {dep} · {dur}")
    return "\n".join(lines)


# ──────────────────────────────────────────────────────────────────────────
# Estado persistente (precios mínimos vistos)
# ──────────────────────────────────────────────────────────────────────────

def load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict, path: Path) -> None:
    path.write_text(json.dumps(state, indent=2, sort_keys=True))


# ──────────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main(config_path: str = "config.yaml", state_path: str = "state.json") -> int:
    cfg_file = Path(config_path)
    if not cfg_file.exists():
        print(f"❌ Falta {config_path}. Copia config.example.yaml y edítalo.")
        return 1

    cfg = yaml.safe_load(cfg_file.read_text())

    try:
        amadeus = Client(
            client_id=os.environ["AMADEUS_API_KEY"],
            client_secret=os.environ["AMADEUS_API_SECRET"],
        )
    except KeyError as e:
        print(f"❌ Falta variable de entorno: {e}")
        return 1

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID")

    state = load_state(Path(state_path))
    any_alert = False

    for route in cfg.get("routes", []):
        name = route["name"]
        origin = route["origin"]
        dest = route["destination"]
        dep = route["departure_date"]
        ret = route.get("return_date")
        threshold = float(route.get("alert_below", float("inf")))
        currency = route.get("currency", "USD")
        adults = int(route.get("adults", 1))
        require_safe = bool(route.get("visa_safe_only", True))

        print(f"\n→ {name}: {origin} → {dest}  ({dep}{' – ' + ret if ret else ''})")

        offers = search_offers(amadeus, origin, dest, dep, ret, adults, currency)

        rejected_visa = 0
        if require_safe:
            kept = []
            for o in offers:
                ok, _ = is_visa_safe(o)
                if ok:
                    kept.append(o)
                else:
                    rejected_visa += 1
            offers = kept

        print(f"  {len(offers)} ofertas seguras (rechazadas por visa: {rejected_visa})")

        if not offers:
            continue

        cheapest = min(offers, key=lambda o: float(o["price"]["total"]))
        price = float(cheapest["price"]["total"])

        prev = state.get(name, {})
        prev_low = prev.get("lowest", float("inf"))
        is_new_low = price < prev_low
        below_threshold = price <= threshold

        print(f"  Más barato: {price} {currency}  "
              f"(mínimo histórico: {prev_low}, umbral: {threshold})")

        if below_threshold or is_new_low:
            reasons = []
            if below_threshold:
                reasons.append(f"📉 bajo umbral ({threshold} {currency})")
            if is_new_low and prev_low != float("inf"):
                reasons.append(f"🎯 nuevo mínimo (antes {prev_low})")
            elif is_new_low:
                reasons.append("🎯 primera medición")

            msg = (
                f"✈️ *{name}*\n\n"
                f"{format_offer(cheapest)}\n\n"
                f"_{' · '.join(reasons)}_"
            )
            send_telegram(tg_token, tg_chat, msg)
            any_alert = True

        # Actualiza estado
        entry = state.setdefault(name, {})
        if is_new_low:
            entry["lowest"] = price
            entry["lowest_seen_at"] = now_iso()
        entry["last_price"] = price
        entry["last_checked"] = now_iso()

    save_state(state, Path(state_path))
    print(f"\n✓ Listo. {'Alertas enviadas.' if any_alert else 'Sin cambios que reportar.'}")
    return 0


if __name__ == "__main__":
    cfg = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    sys.exit(main(cfg))
