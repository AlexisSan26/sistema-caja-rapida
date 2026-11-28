# Alta de cliente nuevo (tienda) — Caja Rápida

Checklist para dar de alta una tienda nueva en producción. Requiere estar logueado
como `superadmin` en `admin.html`.

## Paso 1 — Crear la tienda

`POST /admin/tiendas`

```json
{ "nombre_comercial": "Nombre de la tienda" }
```

Se crea con `activa = 1` automáticamente. Guarda el `id_tienda` que devuelve la
respuesta — lo necesitas en los siguientes pasos.

## Paso 2 — Crear el primer usuario (cajero)

`POST /admin/usuarios`

```json
{
  "username": "usuario_tienda",
  "password": "contraseña_temporal",
  "id_tienda": 0,
  "rol": "cajero"
}
```

> El rol solo acepta `"superadmin"` o `"cajero"` hoy — no existe el rol "dueño"
> todavía (ver roadmap #28). El primer usuario de toda tienda nueva es cajero.

## Paso 3 — Configurar la suscripción

`PUT /admin/tiendas/{id_tienda}/suscripcion`

```json
{
  "dia_corte": 1,
  "monto_mensual": 199.00,
  "estado_pago": "AL_DIA"
}
```

**No te saltes este paso.** Si la tienda se queda sin configurar, `db/schema.sql`
la deja con `dia_corte = 1`, `monto_mensual = 0.00` y `estado_pago = 'AL_DIA'`:
no se bloquea, pero tampoco queda registrado cuánto paga. Configúrala siempre en
el alta, nunca asumas el default de la tabla.

## Paso 4 — Verificar

- Inicia sesión con el usuario y contraseña del paso 2 en `index.html`.
- Confirma que el nombre de la tienda aparece correcto en el ticket.
- Entrega las credenciales al cliente y pídele que cambie la contraseña en su
  primer acceso, desde el menú ☰ → 🔑 Cambiar contraseña.

## Notas

- El catálogo de productos arranca vacío por tienda. Al escanear un código de
  barras que ya existe en `productos_globales` (tabla compartida entre tiendas),
  el sistema autocompleta nombre y unidad — no es necesario precargar catálogo
  manualmente.
- Un producto que no existe se puede crear al vuelo desde la caja: nace con
  `stock_actual = 0` y la venta lo deja en negativo hasta que se registra su
  entrada de mercancía. Es el comportamiento esperado, no un error.
- La configuración del ticket (`/configuracion_tienda`) la hace el propio
  usuario de la tienda una vez que inicia sesión — no es parte del alta que tú
  haces como superadmin.