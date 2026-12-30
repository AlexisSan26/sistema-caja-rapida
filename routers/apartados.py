from calendar import monthrange
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from mysql.connector import IntegrityError
from pydantic import SecretStr

from auth import get_current_user, limiter, pwd_context
from database import conectar_bd
from helpers import _idem_guardar, _idem_huella, _idem_reservar, _require_dueno
from models import AjusteApartado, ApartadoNuevo, ProductoApartado, TokenData

router = APIRouter(prefix="/apartados")


@contextmanager
def _cursor(user):
    _require_dueno(user)
    with conectar_bd() as conexion:
        conexion.start_transaction()
        try:
            with conexion.cursor(dictionary=True) as cursor:
                yield cursor
            conexion.commit()
        except Exception:
            conexion.rollback()
            raise


def _apartado(cursor, tienda, apartado, bloquear=False):
    cursor.execute("""
        SELECT id, fecha_inicio, fecha_cierre, saldo_inicial, CURDATE() AS hoy
        FROM apartados WHERE id_tienda = %s AND id = %s
    """ + (" FOR UPDATE" if bloquear else ""), (tienda, apartado))
    fila = cursor.fetchone()
    if not fila:
        raise HTTPException(404, "Apartado no encontrado")
    return fila


def _validar_fechas(inicio, cierre, hoy):
    if inicio > hoy:
        raise HTTPException(422, "La fecha de inicio no puede ser futura")
    if cierre and cierre < inicio:
        raise HTTPException(422, "El cierre no puede ser anterior al inicio")


def _bloquear_periodos(cursor, tienda):
    # Misma secuencia de bloqueos en edición y asignación. La otra operación
    # debe terminar antes de comprobar si existen periodos en conflicto.
    cursor.execute("SELECT id FROM apartados WHERE id_tienda = %s ORDER BY id FOR UPDATE", (tienda,))
    cursor.fetchall()


def _validar_cruce(cursor, tienda, apartado, inicio, cierre, ids):
    if not ids:
        return
    marcas = ",".join(["%s"] * len(ids))
    cursor.execute(f"""
        SELECT 1 FROM apartado_productos ap
        JOIN apartados a ON a.id_tienda = ap.id_tienda AND a.id = ap.id_apartado
        WHERE ap.id_tienda = %s AND ap.id_apartado <> %s AND ap.id_producto IN ({marcas})
          AND a.fecha_inicio <= %s AND (a.fecha_cierre IS NULL OR a.fecha_cierre >= %s)
        LIMIT 1 FOR UPDATE
    """, [tienda, apartado, *ids, cierre or date.max, inicio])
    if cursor.fetchone():
        raise HTTPException(409, "Un producto ya está en otro apartado con fechas que se cruzan")


def _ultimo_dia(apartado):
    return min(apartado["hoy"], apartado["fecha_cierre"] or date.max)


@router.get("")
def listar_apartados(user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        cursor.execute("SELECT CURDATE() AS hoy")
        hoy = cursor.fetchone()["hoy"]
        cursor.execute("""
            SELECT id, nombre, fecha_inicio, fecha_cierre, saldo_inicial FROM apartados
            WHERE id_tienda = %s ORDER BY nombre, id
        """, (user.id_tienda,))
        return {"hoy": hoy, "apartados": cursor.fetchall()}


@router.post("")
def crear_apartado(datos: ApartadoNuevo, user: TokenData = Depends(get_current_user),
                   idempotency_key: str | None = Header(default=None, min_length=1, max_length=64)):
    with _cursor(user) as cursor:
        huella = _idem_huella(datos.model_dump())
        previa = _idem_reservar(cursor, user.id_tienda, idempotency_key, "crear_apartado", huella)
        if previa is not None:
            return previa
        cursor.execute("SELECT CURDATE() AS hoy")
        _validar_fechas(datos.fecha_inicio, datos.fecha_cierre, cursor.fetchone()["hoy"])
        cursor.execute("""
            INSERT INTO apartados (id_tienda, nombre, fecha_inicio, fecha_cierre, saldo_inicial)
            VALUES (%s, %s, %s, %s, %s)
        """, (user.id_tienda, datos.nombre.strip(), datos.fecha_inicio, datos.fecha_cierre, datos.saldo_inicial))
        respuesta = {"id": cursor.lastrowid}
        _idem_guardar(cursor, user.id_tienda, idempotency_key, respuesta, huella)
        return respuesta


_limite_confirmacion = limiter.shared_limit("5/minute", scope="confirmacion_apartados")


def _confirmar_superadmin(cursor, password: SecretStr):
    # La cuenta de autorización es global. La tienda de la operación sigue siendo la de la sesión.
    cursor.execute("""
        SELECT u.password_hash FROM usuarios u
        JOIN tiendas t ON t.id_tienda = u.id_tienda AND t.activa = 1
        WHERE u.username = 'admin3' AND u.rol = 'superadmin' AND u.activo = 1
        FOR SHARE
    """)
    admin = cursor.fetchone()
    clave = password.get_secret_value()
    try:
        autorizado = admin and clave and pwd_context.verify(clave, admin["password_hash"])
    except ValueError:
        autorizado = False
    if not autorizado:
        raise HTTPException(403, "No se pudo confirmar la contraseña del superadmin.")


@router.put("/{id_apartado}")
@_limite_confirmacion
def editar_apartado(request: Request, id_apartado: int, datos: ApartadoNuevo,
                    password_superadmin: SecretStr = Body(embed=True),
                    user: TokenData = Depends(get_current_user),
                    idempotency_key: str | None = Header(default=None, min_length=1, max_length=64)):
    with _cursor(user) as cursor:
        huella = _idem_huella({"id": id_apartado, "usuario": user.id_usuario, **datos.model_dump(exclude_unset=True)})
        previa = _idem_reservar(cursor, user.id_tienda, idempotency_key, "editar_apartado", huella)
        _confirmar_superadmin(cursor, password_superadmin)
        if previa is not None:
            return previa
        _bloquear_periodos(cursor, user.id_tienda)
        apartado = _apartado(cursor, user.id_tienda, id_apartado, bloquear=True)
        cierre = datos.fecha_cierre if "fecha_cierre" in datos.model_fields_set else apartado["fecha_cierre"]
        _validar_fechas(datos.fecha_inicio, cierre, apartado["hoy"])
        cursor.execute("""
            SELECT id_producto FROM apartado_productos WHERE id_tienda = %s AND id_apartado = %s FOR UPDATE
        """, (user.id_tienda, id_apartado))
        _validar_cruce(cursor, user.id_tienda, id_apartado, datos.fecha_inicio, cierre,
                       [p["id_producto"] for p in cursor.fetchall()])
        cursor.execute("""
            UPDATE apartados SET nombre = %s, fecha_inicio = %s, fecha_cierre = %s, saldo_inicial = %s
            WHERE id_tienda = %s AND id = %s
        """, (datos.nombre.strip(), datos.fecha_inicio, cierre, datos.saldo_inicial, user.id_tienda, id_apartado))
        respuesta = {"id": id_apartado}
        _idem_guardar(cursor, user.id_tienda, idempotency_key, respuesta, huella)
        return respuesta


@router.delete("/{id_apartado}")
@_limite_confirmacion
def eliminar_apartado(request: Request, id_apartado: int,
                      password_superadmin: SecretStr = Body(embed=True),
                      user: TokenData = Depends(get_current_user),
                      idempotency_key: str | None = Header(default=None, min_length=1, max_length=64)):
    with _cursor(user) as cursor:
        huella = _idem_huella({"id": id_apartado, "usuario": user.id_usuario})
        previa = _idem_reservar(cursor, user.id_tienda, idempotency_key, "eliminar_apartado", huella)
        _confirmar_superadmin(cursor, password_superadmin)
        if previa is not None:
            return previa
        _apartado(cursor, user.id_tienda, id_apartado, bloquear=True)
        # La migración 005 elimina en cascada solo los ajustes y las asignaciones.
        cursor.execute("DELETE FROM apartados WHERE id_tienda = %s AND id = %s", (user.id_tienda, id_apartado))
        respuesta = {"ok": True}
        _idem_guardar(cursor, user.id_tienda, idempotency_key, respuesta, huella)
        return respuesta


@router.get("/{id_apartado}/productos")
def productos_apartado(id_apartado: int, user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        periodo = _apartado(cursor, user.id_tienda, id_apartado)
        cursor.execute("""
            SELECT p.id_producto, p.nombre_producto, p.codigo_barras, ap.grupo,
                   CAST(ap.papel AS CHAR) AS papel
            FROM productos p
            LEFT JOIN apartado_productos ap
              ON ap.id_tienda = p.id_tienda AND ap.id_producto = p.id_producto AND ap.id_apartado = %s
            WHERE p.id_tienda = %s AND (p.activo = 1 OR ap.id_apartado IS NOT NULL)
              AND NOT EXISTS (
                  SELECT 1 FROM apartado_productos otro
                  JOIN apartados a ON a.id_tienda = otro.id_tienda AND a.id = otro.id_apartado
                  WHERE otro.id_tienda = p.id_tienda AND otro.id_producto = p.id_producto
                    AND otro.id_apartado <> %s AND a.fecha_inicio <= %s
                    AND (a.fecha_cierre IS NULL OR a.fecha_cierre >= %s)
              )
            ORDER BY p.nombre_producto, p.id_producto
        """, (id_apartado, user.id_tienda, id_apartado, periodo["fecha_cierre"] or date.max, periodo["fecha_inicio"]))
        return cursor.fetchall()


@router.put("/{id_apartado}/productos")
def guardar_productos(id_apartado: int, productos: list[ProductoApartado],
                      user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        _bloquear_periodos(cursor, user.id_tienda)
        periodo = _apartado(cursor, user.id_tienda, id_apartado, bloquear=True)
        ids = [p.id_producto for p in productos]
        if len(ids) != len(set(ids)):
            raise HTTPException(422, "Agrupa los dos papeles del producto en una sola fila")
        if ids:
            marcas = ",".join(["%s"] * len(ids))
            cursor.execute(f"""
                SELECT id_producto FROM productos
                WHERE id_tienda = %s AND id_producto IN ({marcas}) ORDER BY id_producto FOR UPDATE
            """, [user.id_tienda, *ids])
            if len(cursor.fetchall()) != len(ids):
                raise HTTPException(400, "Producto no válido para esta tienda")
        _validar_cruce(cursor, user.id_tienda, id_apartado, periodo["fecha_inicio"], periodo["fecha_cierre"], ids)
        cursor.execute("DELETE FROM apartado_productos WHERE id_tienda = %s AND id_apartado = %s",
                       (user.id_tienda, id_apartado))
        if productos:
            try:
                cursor.executemany("""
                    INSERT INTO apartado_productos (id_tienda, id_apartado, id_producto, grupo, papel)
                    VALUES (%s, %s, %s, %s, %s)
                """, [(user.id_tienda, id_apartado, p.id_producto, p.grupo.strip(), ",".join(sorted(p.papeles)))
                      for p in productos])
            except IntegrityError as error:
                if error.errno == 1062:
                    raise HTTPException(409, "Un producto ya pertenece a otro apartado") from error
                raise
        return {"ok": True}


def _periodo(fecha, filtro, todos, inicio, hoy):
    if todos and filtro != "mes":
        raise HTTPException(422, "Todos solo está disponible en Mes")
    if filtro == "dia":
        desde = hasta = fecha
    elif filtro == "semana":
        desde = fecha - timedelta(days=fecha.weekday())
        hasta = desde + timedelta(days=6)
    elif todos:
        desde, hasta = date(fecha.year, 1, 1), date(fecha.year, 12, 31)
    else:
        desde = fecha.replace(day=1)
        hasta = fecha.replace(day=monthrange(fecha.year, fecha.month)[1])
    if hasta < inicio or desde > hoy:
        raise HTTPException(422, "Periodo fuera de las fechas del apartado")
    return max(desde, inicio), min(hasta, hoy)


def _importes(venta, compra):
    def pesos(valor):
        return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {"vendido": pesos(venta), "invertido": pesos(compra), "diferencia": pesos(venta - compra)}


def _desglose_productos(catalogo, filas, desde, hasta, filtro, todos):
    nombres = {}
    ventas_por_grupo = {}
    for p in catalogo:
        if p["venta"]:
            nombres[p["id_producto"]] = p["nombre_producto"]
            ventas_por_grupo.setdefault(p["grupo"], []).append(p["id_producto"])

    def inicio_bloque(dia):
        if todos:
            return max(desde, dia.replace(day=1))
        if filtro == "mes":
            return max(desde, dia - timedelta(days=dia.weekday()))
        return dia

    bloques = {}
    for n in range((hasta - desde).days + 1):
        dia = desde + timedelta(days=n)
        bloques.setdefault(inicio_bloque(dia), {})

    for fila in filas:
        if fila["dia_periodo"] is None:
            continue
        producto = fila["id_producto"]
        if producto not in nombres:
            # Solo atribuir una compra de otro producto si hay un único destino.
            destinos = ventas_por_grupo.get(fila["grupo"], [])
            producto = destinos[0] if len(destinos) == 1 else None
        importes = bloques[inicio_bloque(fila["dia_periodo"])]
        par = importes.setdefault(producto, [Decimal(0), Decimal(0)])
        par[0] += fila["vendido"]
        par[1] += fila["invertido"]

    desglose = []
    inicios = list(bloques)
    # Las compras de granel pueden tener fracciones de centavo. Redondear
    # el acumulado mantiene la suma de los renglones igual al total del filtro.
    acumulado = redondeado = Decimal(0)
    for i, inicio in enumerate(inicios):
        fin = inicios[i + 1] - timedelta(days=1) if i + 1 < len(inicios) else hasta
        importes = bloques[inicio]
        productos = []
        venta_bloque = compra_bloque = Decimal(0)
        renglones = list(nombres.items())
        if None in importes:
            renglones.append((None, "Inversión compartida"))
        for pid, nombre in renglones:
            venta, compra = importes.get(pid, (Decimal(0), Decimal(0)))
            acumulado += compra
            anterior = redondeado
            redondeado = acumulado.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            compra = redondeado - anterior
            venta_bloque += venta
            compra_bloque += compra
            productos.append({"id_producto": pid, "producto": nombre, **_importes(venta, compra)})
        desglose.append({"desde": inicio, "hasta": fin, "productos": productos,
                         "total": _importes(venta_bloque, compra_bloque)})
    return desglose


@router.get("/{id_apartado}/reporte")
def reporte_apartado(id_apartado: int, filtro: Literal["dia", "semana", "mes"] = "dia",
                     fecha: date | None = None, todos: bool = False,
                     user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        tienda = user.id_tienda
        apartado = _apartado(cursor, tienda, id_apartado)
        inicio, hoy = apartado["fecha_inicio"], _ultimo_dia(apartado)
        fecha = fecha or hoy
        if fecha.year < 1000 or fecha.year > hoy.year:
            raise HTTPException(422, "Fecha fuera de rango")
        desde, hasta = _periodo(fecha, filtro, todos, inicio, hoy)
        fin = hoy + timedelta(days=1)
        cursor.execute("""
            SELECT ap.id_producto, ap.grupo, FIND_IN_SET('venta', ap.papel) AS venta, p.nombre_producto
            FROM apartado_productos ap
            JOIN productos p ON p.id_tienda = ap.id_tienda AND p.id_producto = ap.id_producto
            WHERE ap.id_tienda = %s AND ap.id_apartado = %s
            ORDER BY p.nombre_producto, ap.id_producto
        """, (tienda, id_apartado))
        catalogo = cursor.fetchall()
        grupos = {g: [Decimal(0), Decimal(0)] for g in sorted({r["grupo"] for r in catalogo})}

        # Las filas fuera del filtro se condensan en un acumulado por producto.
        # No se cruzan las entradas con las ventas: cada movimiento se suma una vez.
        cursor.execute("""
            SELECT IF(dia BETWEEN %s AND %s, dia, NULL) AS dia_periodo, grupo, id_producto,
                   SUM(venta) AS vendido, SUM(compra) AS invertido, SUM(sin_costo) AS faltantes
            FROM (
                SELECT DATE(m.fecha_hora) AS dia, ap.grupo COLLATE utf8mb4_bin AS grupo, ap.id_producto,
                       COALESCE(m.total_movimiento, 0) AS venta,
                       0 AS compra, 0 AS sin_costo
                FROM movimientos m
                LEFT JOIN (
                    -- Mismo desempate que helpers.py: primero activo, después menor ID.
                    SELECT id_tienda, nombre_producto,
                           COALESCE(MIN(IF(activo = 1, id_producto, NULL)), MIN(id_producto)) AS id_producto
                    FROM productos WHERE id_tienda = %s
                    GROUP BY id_tienda, nombre_producto
                ) nombres ON m.id_producto_ref IS NULL AND nombres.id_tienda = m.id_tienda
                         AND nombres.nombre_producto = m.producto
                JOIN apartado_productos ap ON ap.id_tienda = m.id_tienda
                  AND ap.id_producto = COALESCE(m.id_producto_ref, nombres.id_producto)
                WHERE m.id_tienda = %s AND ap.id_apartado = %s AND FIND_IN_SET('venta', ap.papel)
                  AND m.tipo_movimiento = 'VENTA' AND m.fecha_hora >= %s AND m.fecha_hora < %s
                  AND COALESCE(m.metodo_pago, 'efectivo') = 'efectivo'
                UNION ALL
                SELECT DATE(b.fecha_hora), ap.grupo, ap.id_producto, r.monto, 0, 0
                FROM abonos b
                JOIN abono_partidas r ON r.id_tienda = b.id_tienda AND r.id_abono = b.id_abono
                JOIN fiado_partidas f ON f.id_tienda = r.id_tienda AND f.id_partida = r.id_partida
                JOIN apartado_productos ap ON ap.id_tienda = f.id_tienda AND ap.id_producto = f.id_producto
                WHERE b.id_tienda = %s AND ap.id_apartado = %s AND FIND_IN_SET('venta', ap.papel)
                  AND r.anterior = 0 AND COALESCE(b.metodo_pago, 'efectivo') = 'efectivo'
                  AND b.fecha_hora >= %s AND b.fecha_hora < %s
                UNION ALL
                SELECT DATE(e.fecha_entrada), ap.grupo, ap.id_producto, 0,
                       e.cantidad * COALESCE(e.precio_costo, 0), e.precio_costo IS NULL
                FROM entradas_mercancia e
                JOIN apartado_productos ap ON ap.id_tienda = e.id_tienda AND ap.id_producto = e.id_producto
                WHERE e.id_tienda = %s AND ap.id_apartado = %s AND FIND_IN_SET('compra', ap.papel)
                  AND e.cantidad > 0 AND e.fecha_entrada >= %s AND e.fecha_entrada < %s
            ) importes
            GROUP BY dia_periodo, grupo, id_producto
        """, (desde, hasta, tienda, tienda, id_apartado, inicio, fin,
              tienda, id_apartado, inicio, fin, tienda, id_apartado, inicio, fin))
        filas = cursor.fetchall()
        cursor.execute("""
            SELECT COALESCE(SUM(IF(tipo = 'suma', monto, -monto)), 0) AS neto
            FROM apartado_ajustes
            WHERE id_tienda = %s AND id_apartado = %s AND fecha >= %s AND fecha < %s
        """, (tienda, id_apartado, inicio, fin))
        ajustes = cursor.fetchone()["neto"]

    def clave(dia):
        return dia.isoformat()[:7] if todos else dia.isoformat()

    dias = {clave(desde + timedelta(days=n)): [Decimal(0), Decimal(0)]
            for n in range((hasta - desde).days + 1)}
    total = [Decimal(0), Decimal(0)]
    saldo = apartado["saldo_inicial"] + ajustes
    faltantes = faltantes_periodo = 0
    for fila in filas:
        vendido, invertido = fila["vendido"], fila["invertido"]
        saldo += vendido - invertido
        faltantes += int(fila["faltantes"])
        if fila["dia_periodo"] is not None:
            faltantes_periodo += int(fila["faltantes"])
            for par in (dias[clave(fila["dia_periodo"])], grupos[fila["grupo"]], total):
                par[0] += vendido
                par[1] += invertido

    return {
        "hoy": apartado["hoy"], "ultimo_dia": hoy, "desde": desde, "hasta": hasta,
        "anterior": desde - timedelta(days=1) if desde > inicio else None,
        "siguiente": hasta + timedelta(days=1) if hasta < hoy else None,
        "saldo": saldo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "sin_costo": faltantes, "sin_costo_periodo": faltantes_periodo,
        "periodo": [{"fecha": k, **_importes(*v)} for k, v in dias.items()],
        "grupos": [{"grupo": k, **_importes(*v)} for k, v in grupos.items()],
        "desglose": _desglose_productos(catalogo, filas, desde, hasta, filtro, todos),
        "total": _importes(total[0], total[1].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
    }


@router.get("/{id_apartado}/ajustes")
def listar_ajustes(id_apartado: int, user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        apartado = _apartado(cursor, user.id_tienda, id_apartado)
        cursor.execute("""
            SELECT id, fecha, tipo, monto, nota FROM apartado_ajustes
            WHERE id_tienda = %s AND id_apartado = %s
              AND fecha >= %s AND fecha < %s
            ORDER BY fecha DESC, id DESC
        """, (user.id_tienda, id_apartado, apartado["fecha_inicio"], _ultimo_dia(apartado) + timedelta(days=1)))
        return cursor.fetchall()


@router.post("/{id_apartado}/ajustes")
def crear_ajuste(id_apartado: int, datos: AjusteApartado, user: TokenData = Depends(get_current_user),
                 idempotency_key: str = Header(min_length=1, max_length=64)):
    with _cursor(user) as cursor:
        huella = _idem_huella({"id_apartado": id_apartado, **datos.model_dump()})
        previa = _idem_reservar(cursor, user.id_tienda, idempotency_key, "ajuste_apartado", huella)
        if previa is not None:
            return previa
        apartado = _apartado(cursor, user.id_tienda, id_apartado, bloquear=True)
        if _ultimo_dia(apartado) < apartado["hoy"]:
            raise HTTPException(409, "El apartado ya cerró y no admite ajustes nuevos")
        cursor.execute("""
            INSERT INTO apartado_ajustes (id_tienda, id_apartado, tipo, monto, nota, fecha)
            VALUES (%s, %s, %s, %s, %s, NOW())
        """, (user.id_tienda, id_apartado, datos.tipo, datos.monto, (datos.nota or "").strip() or None))
        respuesta = {"id": cursor.lastrowid}
        _idem_guardar(cursor, user.id_tienda, idempotency_key, respuesta, huella)
        return respuesta
