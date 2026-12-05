# Caja Rápida

Sistema de punto de venta (POS) multi-tenant en modalidad SaaS para tiendas de retail pequeñas en México. Suscripción mensual, catálogo de productos, ventas, fiados, turnos de caja, corte de caja y panel de superadministración para dar de alta y gestionar tiendas clientes.

## Stack

- **Backend:** FastAPI (Python)
- **Frontend:** HTML + CSS + JavaScript vanilla (sin build step)
- **Base de datos:** MySQL 8 (hosteada en Aiven)
- **Hosting backend:** Render (plan gratuito)
- **Hosting frontend:** GitHub Pages
- **Cron job:** cron-job.org mantiene despierto el backend en horario de tienda (ver [Despliegue](#despliegue))

## Arquitectura

```
main.py             → arranque de la app, CORS, rate limiting, registro de routers
database.py         → pool de conexiones MySQL (mysql-connector-python)
auth.py             → login, JWT, validación de sesión, invalidación por token_version
models.py           → esquemas Pydantic (requests/responses)
helpers.py          → utilidades compartidas: caché de auth, log de auditoría, resumen de turno, idempotencia
routers/
  turnos.py         → apertura, cierre y consulta de turnos de caja
  ventas.py         → registro de movimientos (ventas, retiros, fondo de caja)
  inventario.py     → productos, búsqueda, mermas
  entradas.py       → entradas de mercancía / resurtido
  fiados.py         → clientes a crédito, abonos, cuentas fiado
  reportes.py       → reportes de productos y resumen del dashboard del turno
  config.py         → configuración de reglas del ticket por tienda
  admin.py          → panel de superadmin: alta/gestión de tiendas y usuarios
db/
  schema.sql        → estructura completa de la base (solo tablas, sin datos)
  migraciones/      → cambios históricos ya aplicados en Aiven
docs/               → procedimientos operativos (alta de cliente nuevo)
tests/              → suite de pytest (ver sección Tests)
index.html          → app de la tienda (caja, inventario, fiados, turnos)
admin.html          → panel de superadmin
js/ , css/          → frontend estático
```

Cada tabla relevante lleva `id_tienda`, y cada endpoint protegido filtra por el `id_tienda` que viene en el JWT del usuario autenticado — ese es el mecanismo de aislamiento multi-tenant. **No existe todavía una capa que fuerce ese filtro a nivel de código** (ver punto #34 del roadmap); el aislamiento depende de que cada query lo aplique explícitamente, así que cualquier query nueva en `routers/` debe incluir `WHERE id_tienda = %s` (o el JOIN equivalente) sin excepción. Los tests de `tests/test_aislamiento_multitenant.py` vigilan que no haya fugas entre tiendas.

### Autenticación

- Login devuelve un JWT (`HS256`) con `id_tienda`, `id_usuario`, `rol` y `token_version`.
- `get_current_user` (en `auth.py`) valida el token, y además vuelve a leer `rol` y `token_version` desde la base de datos en cada request (con una caché en memoria de 5 minutos vía `TTLCache`) — así, si a un usuario le cambian el rol o la tienda, su sesión anterior queda invalidada aunque el JWT siga siendo válido.
- Los tokens de cajero expiran a los 30 días; los de superadmin, a los 2 días.
- Si el `estado_pago` de la tienda es `ATRASADO`, todos los endpoints protegidos devuelven `402` — excepto para el rol `superadmin`, que nunca queda bloqueado de su propio panel.

### Frontend

El frontend es estático (GitHub Pages) y detecta automáticamente si corre en local o producción (`js/api.js`), apuntando a `http://127.0.0.1:8000`, a la IP de la red local (para probar desde el teléfono) o a la URL de Render según el hostname. El JWT se guarda en `localStorage`.

**Versión visible.** El menú ☰ muestra la versión de la app (`v2026.11.26-208`: fecha + número de commit) para saber si un teléfono ya cargó el código más reciente. El valor vive en `VERSION_APP` (`js/api.js`) y lo actualiza solo un hook de git local (`.git/hooks/pre-commit`, que no se versiona). Si reclonas el repo, recréalo con este contenido (debe guardarse con saltos de línea LF y UTF-8 sin BOM):

```sh
#!/bin/sh
# #112: sube VERSION_APP en js/api.js en cada commit (fecha + numero de commit)
n=$(( $(git rev-list --count HEAD 2>/dev/null || echo 0) + 1 ))
v="$(date +%Y.%m.%d)-$n"
if grep -q '^const VERSION_APP = ' js/api.js; then
    sed -i "s/^const VERSION_APP = \"[^\"]*\"/const VERSION_APP = \"$v\"/" js/api.js
    git add js/api.js
fi
exit 0
```

## Requisitos

- Python 3.11+
- MySQL 8 accesible (un servicio de Aiven o una instancia local). `db/schema.sql` usa la collation `utf8mb4_0900_ai_ci`, que MariaDB no soporta.

## Instalación local

```bash
git clone https://github.com/AlexisSan26/sistema-caja-rapida.git
cd sistema-caja-rapida
python -m venv venv
source venv/bin/activate      # en Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Crea una base local con la estructura del repo (en un esquema **vacío**, nunca contra producción):

```bash
mysql -u root -p -e "CREATE DATABASE caja_local CHARACTER SET utf8mb4"
mysql -u root -p caja_local -e "source db/schema.sql"
```

(También puedes importar `db/schema.sql` desde MySQL Workbench.)

Crea un archivo `.env` en la raíz del proyecto con las variables de la siguiente sección. Para una MySQL local, pon `DB_PORT=3306` de forma explícita: el valor por defecto (`28257`) es el de Aiven. Luego levanta el servidor:

```bash
uvicorn main:app --reload
```

La API queda disponible en `http://127.0.0.1:8000`. Con `ENV=development`, `/docs` y `/openapi.json` se habilitan automáticamente; en producción quedan deshabilitados por diseño (ver `main.py`).

Para el frontend, basta con abrir `index.html` con un servidor estático local (por ejemplo, la extensión Live Server de VS Code en el puerto `5500`, o `127.0.0.1:63342` de PyCharm) — esos orígenes solo se permiten en CORS con `ENV=development` (en producción solo se permite el de GitHub Pages). Con `ENV=development` también se permite abrirlo desde el teléfono por la IP de la red local.

## Variables de entorno

| Variable | Requerida | Descripción |
|---|---|---|
| `DB_HOST` | Sí | Host del servidor MySQL |
| `DB_PORT` | No (default `28257`) | Puerto del servidor MySQL |
| `DB_USER` | Sí | Usuario de la base de datos |
| `DB_PASSWORD` | Sí | Contraseña de la base de datos |
| `DB_NAME` | Sí | Nombre de la base de datos |
| `SECRET_KEY` | Sí | Clave secreta para firmar los JWT. Sin esta variable, la app no arranca (falla explícitamente en `auth.py`) |
| `ENV` | No (default `production`) | `development` habilita `/docs`, `/redoc`, `/openapi.json`, los orígenes `localhost` en CORS y el acceso desde la red local |
| `ALLOWED_ORIGINS` | No (default `https://alexissan26.github.io`) | Orígenes permitidos por CORS, separados por coma. Solo el origen: sin ruta y sin `/` al final (no `.../sistema-caja-rapida/`). Los orígenes de desarrollo local (`localhost:5500`, `127.0.0.1:63342`, etc.) se agregan solos únicamente con `ENV=development` |

La conexión a MySQL usa SSL obligatorio (`ssl_disabled: False`) y zona horaria fija `-06:00`, pensado para el hosting en Aiven — si se apunta a otra base, confirma que soporte SSL o ajusta `database.py`.

## Base de datos

- `db/schema.sql` — estructura completa (13 tablas, sin datos), generada de un volcado de Aiven el 25 nov 2026. Úsalo solo en un esquema vacío.
- `db/migraciones/` — cambios históricos (`001` a `003`) que **ya están aplicados en Aiven**. Solo sirven para bases viejas que aún no tengan esas columnas o tablas; una base creada desde `schema.sql` ya los incluye.

## Tests

La suite (`pytest`) verifica aislamiento entre tiendas, autenticación, idempotencia, stock, fiados, corte de caja y validaciones. Corre contra un esquema temporal `caja_rapida_test` que se crea y se borra solo, y **no toca ni la base local ni Aiven**.

```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

Necesita tu MySQL local corriendo y una base con la estructura ya cargada (la del paso de instalación). Por defecto asume que se llama `defaultdb`; si usaste otro nombre, agrega `TEST_SOURCE_SCHEMA=caja_local` al `.env`. Los detalles están en [`tests/README.md`](tests/README.md).

Corre la suite completa antes de cada despliegue.

## Despliegue

- **Backend:** Render (plan gratuito), con las variables de entorno de arriba configuradas en el dashboard del servicio.
  - Build command: `pip install -r requirements.txt`
  - Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
  - Rate limit (#73): detrás de Render el `X-Forwarded-For` lo puede falsificar el cliente, así que `auth.py` identifica a cada cliente por `CF-Connecting-IP` (lo fija Cloudflare; si el cliente lo manda, Cloudflare rechaza la petición). No hace falta `--proxy-headers` ni `--forwarded-allow-ips`. En local, sin ese encabezado, usa la IP directa.
- **Cron job:** como el plan gratuito de Render duerme el servicio tras unos 15 minutos sin tráfico, un job en cron-job.org hace `GET /despertar` de las 8:00 a las 2:00 para que el backend esté despierto antes de que abra la tienda y hasta después del corte. Fuera de ese horario el servicio puede dormir; la primera petición de la mañana tarda mientras arranca.
- **Frontend:** GitHub Pages, sirviendo `index.html` y `admin.html` desde la raíz del repo. Cada push a `main` se publica solo.
- **Base de datos:** Aiven (MySQL), con backup automático activo y retención de 3 días.
- **Alta de una tienda nueva:** ver [`docs/alta-cliente-nuevo.md`](docs/alta-cliente-nuevo.md).

## Estado del proyecto

El desarrollo se guía por un roadmap interno priorizado por riesgo (seguridad y datos primero, luego deuda técnica, luego features). El roadmap completo está en [`roadmap.txt`](roadmap.txt).