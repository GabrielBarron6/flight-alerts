# flight-alerts

Monitor de precios de vuelos que corre en GitHub Actions y te notifica por Telegram cuando una ruta baje de cierto precio o registre un nuevo mínimo histórico. Filtra automáticamente escalas que requieren visa (EE.UU., Canadá, China, Australia) para pasaporte mexicano.

## Cómo funciona

1. Cada 6 horas, GitHub Actions ejecuta `flight_monitor.py`.
2. El script consulta la API de Amadeus por cada ruta que tengas en `config.yaml`.
3. Descarta ofertas que pasan por aeropuertos no seguros (configurable).
4. Compara el precio más barato contra el mínimo histórico guardado en `state.json` y contra tu umbral.
5. Si toca alerta, te manda un mensaje a Telegram.
6. Hace commit de `state.json` actualizado para llevar el historial.

Costo: **$0** si te quedas en los tiers gratuitos (Amadeus self-service 2000 calls/mes, GitHub Actions 2000 min/mes, Telegram bot ilimitado).

## Setup

### 1. Forkea o clona este repo

```bash
git clone <tu-fork>
cd flight-alerts
cp config.example.yaml config.yaml   # edita tus rutas
```

### 2. Saca llaves de Amadeus (gratis, ~2 min)

1. Regístrate en https://developers.amadeus.com/
2. Crea una **Self-Service App**.
3. Copia la `API Key` y `API Secret`.

### 3. Crea un bot de Telegram (gratis, ~3 min)

1. Abre Telegram y habla con [@BotFather](https://t.me/BotFather).
2. Escribe `/newbot`, sigue las instrucciones y guarda el `BOT_TOKEN`.
3. Manda cualquier mensaje a tu bot recién creado.
4. Abre `https://api.telegram.org/bot<TU_TOKEN>/getUpdates` en el navegador.
5. Busca `"chat":{"id":123456789` — ese número es tu `CHAT_ID`.

### 4. Guarda las credenciales como GitHub Secrets

En tu repo: **Settings → Secrets and variables → Actions → New repository secret**

Crea estos cuatro secretos:

| Nombre | Valor |
|---|---|
| `AMADEUS_API_KEY` | tu API key |
| `AMADEUS_API_SECRET` | tu API secret |
| `TELEGRAM_BOT_TOKEN` | el token del bot |
| `TELEGRAM_CHAT_ID` | tu chat id |

### 5. Edita `config.yaml` con tus rutas

```yaml
routes:
  - name: "MEX → Tokio (agosto)"
    origin: MEX
    destination: NRT
    departure_date: "2026-08-15"
    return_date: "2026-09-01"
    currency: USD
    alert_below: 2500
    visa_safe_only: true
```

### 6. Empuja a GitHub y dispara la primera corrida

```bash
git add .
git commit -m "configure routes"
git push
```

En **Actions** → **Flight Price Alerts** → **Run workflow**, dale al botón. Si todo está bien, te llega un mensaje a Telegram (siempre llega el primero porque cuenta como "primera medición").

## Probarlo en local

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

export AMADEUS_API_KEY=...
export AMADEUS_API_SECRET=...
export TELEGRAM_BOT_TOKEN=...   # opcional; sin esto no manda alerta pero sí imprime
export TELEGRAM_CHAT_ID=...     # opcional

python flight_monitor.py
```

## Filtro de visa: cómo ajustarlo

El archivo `flight_monitor.py` trae dos listas al inicio:

- `SAFE_TRANSIT_AIRPORTS` — donde un **mexicano** puede transitar sin visa ni eTA (Schengen, UK, Turquía, Corea, Gulf, HK, Singapur, Japón).
- `UNSAFE_TRANSIT_AIRPORTS` — donde sí necesitas visa/eTA (USA, Canadá, China continental, Australia).

Si tienes otro pasaporte o consigues visa US, edita esas listas. Para apagar el filtro de una ruta puntual, pon `visa_safe_only: false` en su config.

> ⚠️ **Disclaimer:** las reglas migratorias cambian. Antes de comprar un boleto, verifica los requisitos de tránsito con la aerolínea y el consulado correspondiente. Esto es una primera capa de filtro, no un asesor de inmigración.

## Limitaciones conocidas

- **Amadeus self-service** a veces no devuelve las mismas tarifas que Google Flights o agencias OTA — sirve para detectar tendencias, pero el precio final puede variar al comprar.
- El plan gratuito tiene 2000 calls/mes. Cada ruta consume 1 call por corrida. Con 4 rutas y revisión cada 6h ≈ 480 calls/mes — sobra.
- Sin asientos directos disponibles, Amadeus puede devolver pocas opciones. Si tu ruta es rara (ej. GDL → Tokio), considera buscar desde MEX como origen.

## ¿Cómo agrego más destinos?

Solo añade otro bloque en `routes:` y empuja. La próxima corrida lo levanta.

## ¿Y si quiero otra notificación (email, Discord, WhatsApp)?

`send_telegram()` en `flight_monitor.py` es la única función que toca afuera. Replícala con otra integración y llámala desde el mismo punto.
