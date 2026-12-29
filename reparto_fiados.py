"""Distribución de abonos dentro de la transacción que ya bloqueó la cuenta."""

from decimal import Decimal, ROUND_HALF_UP


def distribuir_abonos(cursor, tienda, cuenta, nuevo=None):
    # Los fiados anteriores a 006 no tienen referencia. Resolver por nombre
    # una sola vez, con el mismo desempate que en las ventas del corte.
    cursor.execute("""
        INSERT INTO fiado_partidas (id_tienda, id_detalle, id_producto, importe)
        SELECT d.id_tienda, d.id_detalle,
               (SELECT p.id_producto FROM productos p
                WHERE p.id_tienda = d.id_tienda AND p.nombre_producto = d.producto
                ORDER BY (p.activo = 1) DESC, p.id_producto LIMIT 1),
               COALESCE(d.monto_real, d.cantidad * d.precio, 0)
        FROM detalle_fiado d
        LEFT JOIN fiado_partidas f ON f.id_tienda = d.id_tienda AND f.id_detalle = d.id_detalle
        WHERE d.id_tienda = %s AND d.id_cuenta = %s AND f.id_partida IS NULL
    """, (tienda, cuenta))
    cursor.execute("""
        SELECT f.id_partida, f.id_producto, f.importe, d.fecha_hora,
               COALESCE((SELECT SUM(r.monto) FROM abono_partidas r
                         WHERE r.id_tienda = f.id_tienda AND r.id_partida = f.id_partida), 0) AS pagado
        FROM detalle_fiado d
        JOIN fiado_partidas f ON f.id_tienda = d.id_tienda AND f.id_detalle = d.id_detalle
        WHERE d.id_tienda = %s AND d.id_cuenta = %s
        ORDER BY d.fecha_hora, d.id_detalle, f.id_partida
    """, (tienda, cuenta))
    partidas = cursor.fetchall()

    # Redondear el acumulado, no cada línea de granel por separado.
    acumulado = redondeado = Decimal(0)
    for p in partidas:
        acumulado += p["importe"]
        anterior = redondeado
        redondeado = acumulado.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        p["pendiente"] = redondeado - anterior - p["pagado"]

    cursor.execute("""
        SELECT a.id_abono, a.fecha_hora, a.monto FROM abonos a
        WHERE a.id_tienda = %s AND a.id_cuenta = %s
          AND NOT EXISTS (SELECT 1 FROM abono_partidas r
                          WHERE r.id_tienda = a.id_tienda AND r.id_abono = a.id_abono)
        ORDER BY a.fecha_hora, a.id_abono
    """, (tienda, cuenta))
    abonos = cursor.fetchall()
    cursor.execute("""
        SELECT ap.id_producto, a.fecha_inicio, a.fecha_cierre FROM apartado_productos ap
        JOIN apartados a ON a.id_tienda = ap.id_tienda AND a.id = ap.id_apartado
        WHERE ap.id_tienda = %s AND FIND_IN_SET('venta', ap.papel)
    """, (tienda,))
    periodos = cursor.fetchall()

    # Se distribuyen también tarjeta y transferencia: liquidan deuda aunque
    # nunca se cuenten como efectivo. No se reasigna ningún abono ya registrado.
    filas = []
    for abono in abonos:
        dia = abono["fecha_hora"].date()
        prioritarios = {r["id_producto"] for r in periodos if r["fecha_inicio"] <= dia
                        and (not r["fecha_cierre"] or dia <= r["fecha_cierre"])}
        disponible = abono["monto"]
        # El orden estable mantiene las partidas más antiguas primero en cada grupo.
        for p in sorted(partidas, key=lambda p: p["id_producto"] not in prioritarios):
            if disponible <= 0:
                break
            if p["fecha_hora"] > abono["fecha_hora"] or p["pendiente"] <= 0:
                continue
            importe = min(disponible, p["pendiente"])
            filas.append((tienda, abono["id_abono"], p["id_partida"], importe, int(abono["id_abono"] != nuevo)))
            p["pendiente"] -= importe
            disponible -= importe
        if disponible > 0 and abono["id_abono"] == nuevo:
            raise ValueError("El abono no coincide con la deuda disponible")
    if filas:
        cursor.executemany("""
            INSERT INTO abono_partidas (id_tienda, id_abono, id_partida, monto, anterior)
            VALUES (%s, %s, %s, %s, %s)
        """, filas)
