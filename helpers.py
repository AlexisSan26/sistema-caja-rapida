import json
import threading
from cachetools import TTLCache
from mysql.connector import IntegrityError
import hashlib
from fastapi import HTTPException
from database import db_pool, conectar_bd


# ─── SEGURIDAD: Cache de autenticación ───────────────────────────────────────
_auth_cache = TTLCache(maxsize=500, ttl=300)
_cache_lock = threading.Lock()


# ─── NUEVO HELPER: Log de Auditoría (Prioridad 4A) ────────────────────────────
def _log(cursor, id_tienda: int, id_usuario: int, accion: str, detalle: str):
    cursor.execute(
        "INSERT INTO log_auditoria (id_tienda, id_usuario, accion, detalle) VALUES (%s, %s, %s, %s)",
        (id_tienda, id_usuario, accion, detalle)
    )




# ─── #66: Idempotencia (un reintento no duplica ventas, abonos, fiados ni entradas) ──
def _idem_huella(datos: dict) -> str:
    """Huella del contenido: la misma clave con datos distintos NO es un reintento."""
    return hashlib.sha256(json.dumps(datos, sort_keys=True, default=str).encode()).hexdigest()[:32]


def _idem_reservar(cursor, id_tienda: int, clave: str | None, endpoint: str, huella: str | None = None):
    """Llamar justo después de start_transaction() y ANTES de cualquier otro SELECT.
    - Sin clave (frontend viejo en caché): no hace nada y devuelve None.
    - Clave nueva: la reserva dentro de la misma transacción y devuelve None.
    - Clave ya procesada con el mismo contenido: devuelve la respuesta original (repetido=True).
    - Clave ya usada con otro endpoint o contenido distinto: 409.
    Si la operación falla y se hace rollback, la clave también se libera."""
    if not clave:
        return None
    try:
        cursor.execute(
            "INSERT INTO operaciones_idempotentes (id_tienda, clave, endpoint) VALUES (%s, %s, %s)",
            (id_tienda, clave, endpoint)
        )
        return None
    except IntegrityError as e:
        if e.errno != 1062:
            raise
    cursor.execute(
        "SELECT endpoint, respuesta FROM operaciones_idempotentes WHERE id_tienda = %s AND clave = %s FOR UPDATE",
        (id_tienda, clave)
    )
    fila = cursor.fetchone()
    if isinstance(fila, dict):  # cursor(dictionary=True), como en registrar_abono
        fila = (fila["endpoint"], fila["respuesta"])
    if not fila or fila[0] != endpoint:
        raise HTTPException(status_code=409, detail="Clave de operación inválida. Revisa el historial antes de reintentar.")
    previa = json.loads(fila[1]) if fila[1] else {"ok": True}
    huella_previa = previa.pop("_huella", None)
    if huella and huella_previa and huella != huella_previa:
        raise HTTPException(status_code=409, detail="Esta operación ya se había enviado con otros datos. Revisa el historial antes de volver a cobrar.")
    previa["repetido"] = True
    return previa


def _idem_guardar(cursor, id_tienda: int, clave: str | None, respuesta: dict, huella: str | None = None):
    """Guardar la respuesta de la operación, justo antes del commit."""
    if not clave:
        return
    cursor.execute(
        "UPDATE operaciones_idempotentes SET respuesta = %s WHERE id_tienda = %s AND clave = %s",
        (json.dumps({**respuesta, "_huella": huella}), id_tienda, clave)
    )


def _calcular_resumen(
    cursor, id_turno: int, id_tienda: int,
    efectivo_declarado: float | None = None,
    reglas_resumen_snapshot: dict | None = None
) -> dict:
    cursor.execute(
        "SELECT fecha_apertura, fecha_cierre, efectivo_declarado, reglas_resumen_cerrado FROM turnos WHERE id_turno = %s AND id_tienda = %s",
        (id_turno, id_tienda)
    )
    res = cursor.fetchone()
    fecha_apertura = res['fecha_apertura'] if res else None
    fecha_cierre = res['fecha_cierre'] if res else None
    # Si no lo pasaron explícito (cierre en curso), usar lo ya guardado en BD (historial)
    if efectivo_declarado is None and res and res.get('efectivo_declarado') is not None:
        efectivo_declarado = float(res['efectivo_declarado'])
    if reglas_resumen_snapshot is None and res and res.get('reglas_resumen_cerrado'):
        try:
            reglas_resumen_snapshot = json.loads(res['reglas_resumen_cerrado'])
        except Exception:
            reglas_resumen_snapshot = None

    cursor.execute("""
        SELECT
            SUM(CASE WHEN tipo_movimiento IN ('VENTA', 'COBRO_FIADO') AND COALESCE(metodo_pago, 'efectivo') NOT IN ('tarjeta', 'transferencia') THEN total_movimiento ELSE 0 END) AS ingresos,
            SUM(CASE WHEN tipo_movimiento = 'RETIRO' THEN total_movimiento ELSE 0 END) AS retiros,
            SUM(CASE WHEN tipo_movimiento = 'FONDO_CAJA' THEN total_movimiento ELSE 0 END) AS fondo
        FROM movimientos WHERE id_turno = %s AND id_tienda = %s
    """, (id_turno, id_tienda))
    res_total = cursor.fetchone()

    total_ingresos = float(res_total['ingresos']) if res_total and res_total['ingresos'] else 0.0
    total_retiros = float(res_total['retiros']) if res_total and res_total['retiros'] else 0.0
    total_fondo = float(res_total['fondo']) if res_total and res_total['fondo'] else 0.0
    # El fondo de caja NO se cuenta en el Subtotal ni en el Neto a entregar:
    # ese dinero se queda en caja para el siguiente turno, solo se muestra informativo.
    total_en_caja = total_ingresos - total_retiros

    # Ventas cobradas con tarjeta/transferencia: cuántas y cuánto (no están en caja)
    cursor.execute("""
        SELECT COALESCE(LOWER(metodo_pago), 'efectivo') AS metodo,
               COUNT(DISTINCT COALESCE(id_lote, CONCAT('m-', id_movimiento))) AS num_ventas,
               SUM(total_movimiento) AS total
        FROM movimientos
        WHERE id_turno = %s AND id_tienda = %s
          AND tipo_movimiento IN ('VENTA', 'COBRO_FIADO')
        GROUP BY COALESCE(LOWER(metodo_pago), 'efectivo')
    """, (id_turno, id_tienda))
    pagos_digitales = {
        p['metodo']: {"num_ventas": int(p['num_ventas']), "total": float(p['total'])}
        for p in cursor.fetchall()
    }

    if reglas_resumen_snapshot is not None:
        # Turno ya cerrado con desglose congelado: no se toca la Configuración actual,
        # así el historial no se mueve si mañana cambian las reglas.
        resultados_reglas = reglas_resumen_snapshot
        total_deducciones = sum(resultados_reglas.values())
    else:
        # ── Leer reglas configuradas por la tienda (cálculo en vivo) ──
        cursor.execute("SELECT config_resumen FROM tiendas WHERE id_tienda = %s", (id_tienda,))
        conf = cursor.fetchone()
        reglas = []
        gastos_fijos = []
        if conf and conf['config_resumen']:
            try:
                data = json.loads(conf['config_resumen'])
                if isinstance(data, list):
                    reglas = data
                else:
                    reglas = data.get('reglas', [])
                    gastos_fijos = data.get('gastos_fijos', [])
            except Exception:
                pass

        # ── Aplicar reglas dinámicas (claves + ids_productos) ─────
        resultados_reglas = {r['nombre']: 0.0 for r in reglas}
        total_deducciones = 0.0

        for g in gastos_fijos:
            monto_g = float(g.get('monto') or 0)
            if monto_g:
                resultados_reglas[g['nombre']] = resultados_reglas.get(g['nombre'], 0.0) + monto_g
                total_deducciones += monto_g

        # Un turno cerrado sin desglose también conserva el cálculo anterior.
        periodos = {}
        if not fecha_cierre:
            cursor.execute("""
                SELECT ap.id_producto, ap.grupo, a.fecha_inicio, a.fecha_cierre
                FROM apartado_productos ap
                JOIN apartados a ON a.id_tienda = ap.id_tienda AND a.id = ap.id_apartado
                WHERE ap.id_tienda = %s AND FIND_IN_SET('venta', ap.papel)
            """, (id_tienda,))
            for periodo in cursor.fetchall():
                periodos.setdefault(periodo["id_producto"], []).append(periodo)

        if reglas or periodos:
            cursor.execute("""
                SELECT m.producto, m.total_movimiento, DATE(m.fecha_hora) AS dia, 0 AS es_abono,
                       COALESCE(
                           m.id_producto_ref,
                           (SELECT p.id_producto FROM productos p
                            WHERE p.nombre_producto = m.producto AND p.id_tienda = m.id_tienda
                            ORDER BY (p.activo = 1) DESC, p.id_producto LIMIT 1)
                       ) AS id_producto
                FROM movimientos m
                WHERE m.id_turno = %s AND m.id_tienda = %s AND m.tipo_movimiento = 'VENTA'
                  AND COALESCE(m.metodo_pago, 'efectivo') = 'efectivo'
            """, (id_turno, id_tienda))
            ventas = cursor.fetchall()
            if periodos:
                # Un único movimiento por abono. Solo sus partidas de efectivo
                # asignadas a productos del periodo se descuentan del neto.
                cursor.execute("""
                    SELECT NULL AS producto, r.monto AS total_movimiento, 1 AS es_abono,
                           DATE(b.fecha_hora) AS dia, f.id_producto
                    FROM movimientos m
                    JOIN abonos b ON b.id_tienda = m.id_tienda AND b.id_lote = m.id_lote
                    JOIN abono_partidas r ON r.id_tienda = b.id_tienda AND r.id_abono = b.id_abono
                    JOIN fiado_partidas f ON f.id_tienda = r.id_tienda AND f.id_partida = r.id_partida
                    WHERE m.id_turno = %s AND m.id_tienda = %s AND m.tipo_movimiento = 'COBRO_FIADO'
                      AND r.anterior = 0 AND COALESCE(b.metodo_pago, 'efectivo') = 'efectivo'
                      AND COALESCE(m.metodo_pago, 'efectivo') = 'efectivo'
                """, (id_turno, id_tienda))
                ventas.extend(cursor.fetchall())
            for v in ventas:
                prod_lower = (v['producto'] or "").lower()
                monto = float(v['total_movimiento'])
                id_prod = v['id_producto']
                grupo = None
                if id_prod in periodos:
                    grupo = next((p['grupo'] for p in periodos[id_prod]
                                  if p['fecha_inicio'] <= v['dia'] and
                                  (not p['fecha_cierre'] or v['dia'] <= p['fecha_cierre'])), None)
                    if grupo is None:
                        continue
                elif v["es_abono"]:
                    continue  # parte del abono que paga mercancía general
                for r in reglas:
                    # Coincide por clave O por id_producto seleccionado
                    # #54: las claves solo aplican a turnos antiguos cerrados sin desglose guardado
                    claves = [k.strip().lower() for k in r.get('claves', '').split(',') if k.strip()] if fecha_cierre else []
                    ids_sel = r.get('ids_productos', [])
                    coincide_clave = any(clave in prod_lower for clave in claves)
                    coincide_id = id_prod is not None and id_prod in ids_sel
                    if coincide_clave or coincide_id:
                        grupo = r['nombre']  # mantener el nombre del ticket sin descontar dos veces
                        break
                if grupo is not None:
                    resultados_reglas[grupo] = resultados_reglas.get(grupo, 0.0) + monto
                    total_deducciones += monto

    diferencia = None
    if efectivo_declarado is not None:
        total_neto_final = efectivo_declarado - total_deducciones
        diferencia = efectivo_declarado - total_en_caja
    else:
        total_neto_final = total_en_caja - total_deducciones

    return {
        "total_ingresos": total_ingresos,
        "total_fondo": total_fondo,
        "total_retiros": total_retiros,
        "total_en_caja": total_en_caja,
        "reglas_resumen": resultados_reglas,
        "total_neto": total_neto_final,
        "efectivo_real": efectivo_declarado,
        "diferencia": diferencia,
        "pagos_digitales": pagos_digitales,
        "fecha_apertura": fecha_apertura,
        "fecha_cierre":   fecha_cierre,
    }


def _invalidar_cache_tienda(id_tienda: int):
    """Borra del cache todos los tokens de usuarios de una tienda."""
    with _cache_lock:
        claves_a_borrar = [k for k in _auth_cache.keys() if k.startswith(f"{id_tienda}:")]
        for k in claves_a_borrar:
            del _auth_cache[k]


def _require_superadmin(user):
    """Helper: lanza 403 si el usuario no es superadmin."""
    from fastapi import HTTPException
    if user.rol != "superadmin":
        raise HTTPException(status_code=403, detail="Acceso restringido al superadmin")


def _require_dueno(user):
    """#28: lanza 403 si el usuario no es dueño de la tienda (el superadmin también pasa)."""
    from fastapi import HTTPException
    if user.rol not in ("dueno", "superadmin"):
        raise HTTPException(status_code=403, detail="Acción reservada al dueño de la tienda")