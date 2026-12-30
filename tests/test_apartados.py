from datetime import date, timedelta

import pytest


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def _crear(client, headers, nombre="Reserva", inicio="2024-02-27"):
    return _ok(client.post("/apartados", headers=headers, json={
        "nombre": nombre, "fecha_inicio": inicio, "saldo_inicial": "100.25"
    }))["id"]


def _producto(client, caja, nombre="Time"):
    return _ok(client.post("/registrar_producto", headers=caja["headers"], json={
        "nombre_producto": nombre, "precio_sugerido": 10, "stock_actual": 100
    }))["id_producto"]


def _asignar(pid, grupo="Time", papeles=("venta", "compra")):
    return {"id_producto": pid, "grupo": grupo, "papeles": list(papeles)}


@pytest.fixture
def apartado(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    h = crear_usuario(a["id_tienda"], rol="dueno")["headers"]
    ruta = f"/apartados/{_crear(client, h)}"
    pid = _producto(client, a)
    _ok(client.put(ruta + "/productos", headers=h, json=[_asignar(pid)]))
    return ruta, h, pid


def test_permisos_de_todas_las_rutas(client, apartado, dos_tiendas, crear_usuario):
    ruta, _, _ = apartado
    a = dos_tiendas["a"]
    for metodo, url, datos in [
        ("GET", "/apartados", None),
        ("POST", "/apartados", {"nombre": "Otro", "fecha_inicio": "2024-01-01"}),
        ("GET", ruta + "/reporte", None),
        ("GET", ruta + "/productos", None),
        ("PUT", ruta + "/productos", []),
        ("GET", ruta + "/ajustes", None),
        ("POST", ruta + "/ajustes", {"tipo": "suma", "monto": 1}),
    ]:
        r = client.request(metodo, url, headers={**a["headers"], "Idempotency-Key": "cajero"}, json=datos)
        assert r.status_code == 403
    admin = crear_usuario(a["id_tienda"], rol="superadmin")
    _ok(client.get(ruta + "/reporte", headers=admin["headers"]))


def test_aislamiento_incluso_con_ids_ajenos(client, apartado, dos_tiendas, crear_usuario):
    ruta, h, pid = apartado
    b = dos_tiendas["b"]
    hb = crear_usuario(b["id_tienda"], rol="dueno")["headers"]
    assert _ok(client.get("/apartados", headers=hb))["apartados"] == []
    for recurso in ("/reporte", "/ajustes", "/productos"):
        assert client.get(ruta + recurso, headers=hb).status_code == 404
    assert client.put(ruta + "/productos", headers=hb, json=[]).status_code == 404
    assert client.post(ruta + "/ajustes", headers={**hb, "Idempotency-Key": "ajeno"},
                       json={"tipo": "suma", "monto": 25}).status_code == 404
    ajeno = _producto(client, b)
    assert client.put(ruta + "/productos", headers=h, json=[_asignar(ajeno)]).status_code == 400
    _ok(client.post("/registrar_venta_lote", headers=b["headers"], json={
        "id_turno": b["id_turno"], "items": [{"producto": "Time", "precio_unitario": 90}]
    }))
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 100.25
    assert [p["id_producto"] for p in _ok(client.get(ruta + "/productos", headers=h))] == [pid]


def test_producto_exclusivo_y_reemplazo_atomico(client, apartado, dos_tiendas):
    ruta, h, pid = apartado
    otro = f"/apartados/{_crear(client, h, 'Segundo')}/productos"
    original = _asignar(_producto(client, dos_tiendas["a"], "Cajetilla"), "Cigarros", ["compra"])
    _ok(client.put(otro, headers=h, json=[original]))
    assert client.put(otro, headers=h, json=[_asignar(pid, papeles=["venta"])]).status_code == 409
    assert _ok(client.get(otro, headers=h))[0]["papel"] == "compra"
    assert _ok(client.get(ruta + "/productos", headers=h))[0]["papel"] == "venta,compra"


def test_ajuste_idempotente_y_clave_con_datos_distintos(client, apartado):
    ruta, h, _ = apartado
    headers = {**h, "Idempotency-Key": "operacion-1"}
    datos = {"tipo": "resta", "monto": 25, "nota": "Retiro"}
    url = ruta + "/ajustes"
    primero = _ok(client.post(url, headers=headers, json=datos))
    assert _ok(client.post(url, headers=headers, json=datos)) == {**primero, "repetido": True}
    assert client.post(url, headers=headers, json={**datos, "monto": 26}).status_code == 409
    otro = _crear(client, h, "Otro")
    assert client.post(f"/apartados/{otro}/ajustes", headers=headers, json=datos).status_code == 409
    assert len(_ok(client.get(url, headers=h))) == 1
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 75.25


def test_saldo_metodos_merma_costos_fiados_y_ajustes(client, apartado, dos_tiendas):
    ruta, h, pid = apartado
    turno = dos_tiendas["a"]["id_turno"]
    for metodo in ("efectivo", "tarjeta", "transferencia"):
        _ok(client.post("/registrar_venta_lote", headers=h, json={
            "id_turno": turno, "metodo_pago": metodo, "items": [
                {"producto": "Nombre anterior", "id_producto": pid, "precio_unitario": 10, "cantidad_real": 2},
                {"producto": "Time", "precio_unitario": 5}
            ]
        }))
    _ok(client.post("/entrada_mercancia_lote", headers=h, json={"items": [
        {"id_producto": pid, "cantidad": 2.5, "precio_costo": 8.5},
        {"id_producto": pid, "cantidad": 2},
        {"id_producto": pid, "cantidad": 1, "precio_costo": 0}
    ]}))
    _ok(client.post("/registrar_merma", headers=h, json={"id_producto": pid, "cantidad": 2}))
    cliente = _ok(client.post("/clientes", headers=h, json={"nombre": "Time"}))["id_cliente"]
    cuenta = _ok(client.get(f"/cuenta_fiado/{cliente}", headers=h))["id_cuenta"]
    _ok(client.post("/agregar_fiado_lote", headers=h, json={
        "id_turno": turno, "id_cuenta": cuenta, "items": [{"producto": "Time", "precio": 75}]
    }))
    _ok(client.post("/registrar_abono", headers=h, json={"id_turno": turno, "id_cuenta": cuenta, "monto": 75}))
    for tipo, monto in [("suma", 12), ("resta", 5)]:
        _ok(client.post(ruta + "/ajustes", headers={**h, "Idempotency-Key": tipo},
                        json={"tipo": tipo, "monto": monto}))
    r = _ok(client.get(ruta + "/reporte", headers=h))
    # Solo la venta de $15 en efectivo y los $75 de fiado cobrados en efectivo.
    assert r["total"] == {"vendido": 90, "invertido": 21.25, "diferencia": 68.75}
    assert r["desglose"][0]["productos"] == [{"id_producto": pid, "producto": "Time", **r["total"]}]
    assert r["saldo"] == 176
    assert r["sin_costo"] == r["sin_costo_periodo"] == 1
    anterior = _ok(client.get(ruta + "/reporte?fecha=2024-02-27", headers=h))
    assert anterior["saldo"] == 176 and anterior["sin_costo_periodo"] == 0
    assert anterior["total"]["vendido"] == 0


def test_limites_de_fechas_y_grupos(client, apartado, dos_tiendas):
    from database import conectar_bd
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    compra = _producto(client, a, "Cajetilla")
    _ok(client.put(ruta + "/productos", headers=h, json=[
        _asignar(pid, papeles=["venta"]), _asignar(compra, "Cigarros", ["compra"])
    ]))
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("SELECT CURDATE(), @@session.time_zone")
        hoy, zona = cur.fetchone()
        assert zona == "-06:00"
        for fecha, prod in [("2024-02-26 23:59:59", pid), ("2024-02-27 00:00:00", pid),
                            ("2024-02-29 23:59:59", pid), ("2024-03-01 00:00:00", pid),
                            ("2024-02-28 00:00:00", compra), (hoy + timedelta(days=1), pid)]:
            cur.execute("""
                INSERT INTO movimientos (id_tienda, id_turno, tipo_movimiento, fecha_hora,
                                         id_producto_ref, producto, precio_unitario)
                VALUES (%s, %s, 'VENTA', %s, %s, 'Time', 10)
            """, (a["id_tienda"], a["id_turno"], fecha, prod))
        for fecha, prod in [("2024-02-26", compra), ("2024-02-29", compra), ("2024-03-01", pid)]:
            cur.execute("""
                INSERT INTO entradas_mercancia (id_tienda, id_producto, cantidad, precio_costo, fecha_entrada)
                VALUES (%s, %s, 2, 4, %s)
            """, (a["id_tienda"], prod, fecha))
        cn.commit()
    url = ruta + "/reporte"
    semana = _ok(client.get(url + "?filtro=semana&fecha=2024-02-28", headers=h))
    assert (semana["desde"], semana["hasta"]) == ("2024-02-27", "2024-03-03")
    assert semana["anterior"] is None and semana["siguiente"] == "2024-03-04"
    assert len(semana["periodo"]) == 6
    assert semana["total"]["diferencia"] == 22
    mes = _ok(client.get(url + "?filtro=mes&fecha=2024-02-01", headers=h))
    assert [f["vendido"] for f in mes["periodo"]] == [10, 0, 10]
    assert {f["grupo"]: f["diferencia"] for f in mes["grupos"]} == {"Time": 20, "Cigarros": -8}
    _cuadrar_desglose(mes)
    todos = _ok(client.get(url + "?filtro=mes&fecha=2024-02-01&todos=true", headers=h))
    assert len(todos["periodo"]) == 11
    assert [f["diferencia"] for f in todos["periodo"]] == [12, 10] + [0] * 9
    assert todos["saldo"] == mes["saldo"] == semana["saldo"] == 122.25
    hoy_mes = _ok(client.get(url + "?filtro=mes", headers=h))
    assert hoy_mes["hasta"] == hoy.isoformat() and hoy_mes["siguiente"] is None
    for fuera in (date(2024, 2, 26), hoy + timedelta(days=1)):
        assert client.get(url, headers=h, params={"fecha": fuera.isoformat()}).status_code == 422


def test_venta_sin_referencia_prefiere_activo_y_menor_id_sin_duplicar(client, apartado, dos_tiendas):
    from database import conectar_bd
    ruta, h, archivado = apartado
    a = dos_tiendas["a"]
    _ok(client.delete(f"/eliminar_producto/{archivado}", headers=h))
    primero = _producto(client, a)
    segundo = _ok(client.post("/registrar_producto", headers=h, json={
        "nombre_producto": "Time", "codigo_barras": "7500000000111", "precio_sugerido": 10
    }))["id_producto"]
    _ok(client.put(ruta + "/productos", headers=h, json=[
        _asignar(archivado, "Anterior"), _asignar(primero, "Primero"), _asignar(segundo, "Segundo")
    ]))
    with conectar_bd() as cn, cn.cursor() as cur:
        for ref, precio in [(None, 10), (archivado, 8), (segundo, 20)]:
            cur.execute("""
                INSERT INTO movimientos (id_tienda, id_turno, tipo_movimiento, producto, id_producto_ref, precio_unitario)
                VALUES (%s, %s, 'VENTA', 'Time', %s, %s)
            """, (a["id_tienda"], a["id_turno"], ref, precio))
        cn.commit()
    r = _ok(client.get(ruta + "/reporte", headers=h))
    assert {f["grupo"]: f["vendido"] for f in r["grupos"]} == {"Anterior": 8, "Primero": 10, "Segundo": 20}
    assert {p["id_producto"]: p["vendido"] for p in r["desglose"][0]["productos"]} == {
        archivado: 8, primero: 10, segundo: 20}
    assert r["total"]["vendido"] == 38


@pytest.fixture
def admin3(tienda_nueva, crear_usuario):
    from secrets import token_urlsafe
    from database import conectar_bd

    admin = crear_usuario(tienda_nueva, rol="superadmin", password=token_urlsafe(24))
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("UPDATE usuarios SET username = 'admin3' WHERE id_usuario = %s", (admin["id_usuario"],))
        cn.commit()
    try:
        yield admin
    finally:
        with conectar_bd() as cn, cn.cursor() as cur:
            cur.execute("DELETE FROM usuarios WHERE id_usuario = %s", (admin["id_usuario"],))
            cn.commit()


def _edicion():
    return {"nombre": "Nueva reserva", "fecha_inicio": "2024-03-01", "saldo_inicial": "125.75"}


@pytest.mark.parametrize("metodo", ["PUT", "DELETE"])
def test_candado_apartado(client, apartado, admin3, dos_tiendas, crear_usuario, metodo):
    from database import conectar_bd
    ruta, h, _ = apartado
    otro = crear_usuario(dos_tiendas["a"]["id_tienda"], rol="superadmin")
    datos = {"datos": _edicion()} if metodo == "PUT" else {}
    assert client.request(metodo, ruta, headers=h, json=datos).status_code == 422
    for clave in ("", "incorrecta", otro["password"]):
        r = client.request(metodo, ruta, headers=h, json={**datos, "password_superadmin": clave})
        assert r.status_code == 403
        if clave:
            assert clave not in r.text
    datos["password_superadmin"] = admin3["password"]
    assert client.request(metodo, ruta, headers=dos_tiendas["a"]["headers"], json=datos).status_code == 403
    assert client.request(metodo, ruta, headers=admin3["headers"], json=datos).status_code == 404
    with conectar_bd() as cn, cn.cursor() as cur:
        for activo, rol in [(0, "superadmin"), (1, "dueno")]:
            cur.execute("UPDATE usuarios SET activo = %s, rol = %s WHERE id_usuario = %s",
                        (activo, rol, admin3["id_usuario"]))
            cn.commit()
            assert client.request(metodo, ruta, headers=h, json=datos).status_code == 403
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 100.25


def test_editar_recalcula_conserva_historial_y_exige_clave_vigente(client, apartado, admin3):
    from database import conectar_bd
    ruta, h, pid = apartado
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("""
            INSERT INTO apartado_ajustes (id_apartado, id_tienda, fecha, tipo, monto)
            SELECT id, id_tienda, '2024-02-28', 'suma', 30 FROM apartados WHERE id = %s
        """, (ruta.split("/")[-1],))
        cn.commit()
    datos = {"datos": _edicion(), "password_superadmin": admin3["password"]}
    headers = {**h, "Idempotency-Key": "edicion-prueba"}
    futuro = {**datos, "datos": {**_edicion(), "fecha_inicio": "9999-12-31"}}
    r = client.put(ruta, headers=headers, json=futuro)
    assert r.status_code == 422 and admin3["password"] not in r.text
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 130.25
    _ok(client.put(ruta, headers=headers, json=datos))
    assert _ok(client.put(ruta, headers=headers, json=datos))["repetido"]
    assert _ok(client.get("/apartados", headers=h))["apartados"][0]["nombre"] == "Nueva reserva"
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 125.75
    assert _ok(client.get(ruta + "/productos", headers=h))[0]["id_producto"] == pid

    nueva = admin3["password"] + "-otra"
    _ok(client.put("/yo/password", headers=admin3["headers"],
                   json={"password_actual": admin3["password"], "password_nueva": nueva}))
    assert client.put(ruta, headers=headers, json=datos).status_code == 403
    datos["password_superadmin"] = nueva
    datos["datos"]["fecha_inicio"] = "2024-02-27"
    _ok(client.put(ruta, headers=h, json=datos))
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 155.75
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("SELECT respuesta FROM operaciones_idempotentes WHERE clave = 'edicion-prueba'")
        assert admin3["password"] not in cur.fetchone()[0]


def test_eliminar_libera_producto_sin_borrar_operaciones(client, apartado, admin3, dos_tiendas, crear_usuario):
    from database import conectar_bd
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    super_tienda = crear_usuario(a["id_tienda"], rol="superadmin")["headers"]
    _ok(client.post("/registrar_venta_lote", headers=h, json={
        "id_turno": a["id_turno"], "items": [{"producto": "Time", "id_producto": pid, "precio_unitario": 20}]
    }))
    _ok(client.post("/entrada_mercancia_lote", headers=h, json={
        "items": [{"id_producto": pid, "cantidad": 2, "precio_costo": 6}]
    }))
    _ok(client.post(ruta + "/ajustes", headers={**h, "Idempotency-Key": "ajuste-previo"},
                    json={"tipo": "suma", "monto": 10}))
    otro = f"/apartados/{_crear(client, h, 'Otro')}"
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 118.25

    # CREATE TABLE LIKE en conftest no copia las dos claves foráneas de la 005.
    with conectar_bd() as cn, cn.cursor() as cur:
        for tabla in ("apartado_productos", "apartado_ajustes"):
            cur.execute(f"""ALTER TABLE {tabla} ADD CONSTRAINT fk_test_{tabla}
                FOREIGN KEY (id_tienda, id_apartado) REFERENCES apartados (id_tienda, id) ON DELETE CASCADE""")
        try:
            headers = {**super_tienda, "Idempotency-Key": "borrar-prueba"}
            datos = {"password_superadmin": admin3["password"]}
            _ok(client.request("DELETE", ruta, headers=headers, json=datos))
            assert _ok(client.request("DELETE", ruta, headers=headers, json=datos))["repetido"]
            assert client.get(ruta + "/reporte", headers=h).status_code == 404
            cur.execute("SELECT COUNT(*) FROM apartado_ajustes WHERE id_tienda = %s", (a["id_tienda"],))
            assert cur.fetchone()[0] == 0
            _ok(client.put(otro + "/productos", headers=h, json=[_asignar(pid)]))
            assert _ok(client.get(otro + "/reporte", headers=h))["saldo"] == 108.25
        finally:
            for tabla in ("apartado_productos", "apartado_ajustes"):
                cur.execute(f"ALTER TABLE {tabla} DROP FOREIGN KEY fk_test_{tabla}")


def _cuenta_nueva(client, h):
    cliente = _ok(client.post("/clientes", headers=h, json={"nombre": "Prueba reparto"}))["id_cliente"]
    cuenta = _ok(client.get(f"/cuenta_fiado/{cliente}", headers=h))["id_cuenta"]
    return cliente, cuenta


def _fiar(client, caja, cuenta, items):
    return client.post("/agregar_fiado_lote", headers=caja["headers"], json={
        "id_cuenta": cuenta, "id_turno": caja["id_turno"], "items": items
    })


def _pagar(client, caja, cuenta, monto, metodo="efectivo", clave=None):
    headers = dict(caja["headers"])
    if clave:
        headers["Idempotency-Key"] = clave
    return _ok(client.post("/registrar_abono", headers=headers, json={
        "id_cuenta": cuenta, "id_turno": caja["id_turno"], "monto": monto, "metodo_pago": metodo
    }))


def test_abono_preferencial_un_movimiento_y_un_descuento(client, apartado, dos_tiendas):
    ruta, h, time = apartado
    a = dos_tiendas["a"]
    cigarros = _producto(client, a, "Cigarros")
    _ok(client.put(ruta + "/productos", headers=h, json=[_asignar(time), _asignar(cigarros, "Cigarros")]))
    _ok(client.put("/configuracion_tienda", headers=h, json={"reglas": [
        {"nombre": "Cigarros", "claves": "", "ids_productos": [cigarros]}
    ]}))
    _, cuenta = _cuenta_nueva(client, h)
    _ok(_fiar(client, a, cuenta, [
        {"producto": "General", "precio": 70},
        {"producto": "Nombre anterior", "precio": 80, "id_producto": cigarros},
        {"producto": "Time", "precio": 50}
    ]))
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 0
    primero = _pagar(client, a, cuenta, 100, clave="primer-abono")
    assert _pagar(client, a, cuenta, 100, clave="primer-abono")["repetido"]
    movs = _ok(client.get(f"/movimientos_turno/{a['id_turno']}", headers=h))
    assert len(movs) == 1 and movs[0]["id_lote"] == primero["id_lote"]
    assert movs[0]["tipo_movimiento"] == "COBRO_FIADO" and movs[0]["total_movimiento"] == 100
    r = _ok(client.get(ruta + "/reporte", headers=h))
    assert {g["grupo"]: g["vendido"] for g in r["grupos"]} == {"Cigarros": 80, "Time": 20}
    assert {p["id_producto"]: p["vendido"] for p in r["desglose"][0]["productos"]} == {cigarros: 80, time: 20}
    assert _pagar(client, a, cuenta, 60)["saldo_restante"] == 40
    _ok(client.post("/registrar_venta_lote", headers=h, json={"id_turno": a["id_turno"], "items": [
        {"producto": "Cigarros", "precio_unitario": 5, "id_producto": cigarros}
    ]}))
    corte = _ok(client.post(f"/corte_caja/{a['id_turno']}", headers=h, json={}))
    assert corte["reglas_resumen"] == {"Cigarros": 85, "Time": 50}
    assert corte["total_en_caja"] == 165 and corte["total_neto"] == 30
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 135
    _ok(client.put(ruta + "/productos", headers=h, json=[]))
    historial = _ok(client.get(f"/resumen_turno/{a['id_turno']}", headers=h))
    assert historial["reglas_resumen"] == corte["reglas_resumen"]


@pytest.mark.parametrize("metodo", ["tarjeta", "transferencia"])
def test_pago_digital_consume_deuda_pero_no_efectivo(client, apartado, dos_tiendas, metodo):
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    _, cuenta = _cuenta_nueva(client, h)
    _ok(_fiar(client, a, cuenta, [{"producto": "Pan", "precio": 60},
                                 {"producto": "Time", "precio": 50, "id_producto": pid}]))
    _ok(client.post("/registrar_venta_lote", headers=h, json={
        "id_turno": a["id_turno"], "metodo_pago": metodo, "items": [{"producto": "Time", "precio_unitario": 90}]
    }))
    assert _pagar(client, a, cuenta, 35, metodo)["saldo_restante"] == 75
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 100.25
    abono = _pagar(client, a, cuenta, 40)
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 15
    resumen = _ok(client.get(f"/resumen_turno/{a['id_turno']}", headers=h))
    assert resumen["pagos_digitales"][metodo]["total"] == 125
    assert resumen["total_en_caja"] == 40 and resumen["total_neto"] == 25
    _ok(client.delete("/borrar_lote/" + abono["id_lote"], headers=h))
    assert _ok(client.get(ruta + "/reporte", headers=h))["saldo"] == 100.25
    _pagar(client, a, cuenta, 75)
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 15


def test_anulacion_con_otra_cuenta_conserva_prioridad(client, apartado, dos_tiendas):
    ruta, h, _ = apartado
    a = dos_tiendas["a"]
    cliente, cuenta = _cuenta_nueva(client, h)
    _ok(_fiar(client, a, cuenta, [{"producto": "Galletas", "precio": 30}, {"producto": "Time", "precio": 20}]))
    abono = _pagar(client, a, cuenta, 50)
    otra = _ok(client.get(f"/cuenta_fiado/{cliente}", headers=h))["id_cuenta"]
    _ok(_fiar(client, a, otra, [{"producto": "Leche", "precio": 50}]))
    movs = _ok(client.get(f"/movimientos_turno/{a['id_turno']}", headers=h))
    mov = next(m for m in movs if m["id_lote"] == abono["id_lote"])
    _ok(client.delete(f"/borrar_movimiento/{mov['id_movimiento']}", headers=h))
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 0
    assert _pagar(client, a, otra, 25)["saldo_restante"] == 75
    assert _ok(client.get(ruta + "/reporte", headers=h))["total"]["vendido"] == 20


def test_periodos_cierre_inclusivo_y_abonos_entre_apartados(client, apartado, dos_tiendas, admin3):
    from database import conectar_bd
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    hoy = date.fromisoformat(_ok(client.get("/apartados", headers=h))["hoy"])
    ayer = (hoy - timedelta(days=1)).isoformat()
    _, cuenta = _cuenta_nueva(client, h)
    _ok(_fiar(client, a, cuenta, [{"producto": "Time", "precio": 100}]))
    lote = _pagar(client, a, cuenta, 40)["id_lote"]
    with conectar_bd() as cn, cn.cursor() as cur:
        for tabla in ("abonos", "movimientos"):
            cur.execute(f"UPDATE {tabla} SET fecha_hora = %s WHERE id_tienda = %s AND id_lote = %s",
                        (ayer + " 23:59:59", a["id_tienda"], lote))
        cur.execute("UPDATE detalle_fiado SET fecha_hora = %s WHERE id_tienda = %s", (ayer, a["id_tienda"]))
        cn.commit()
    datos = {"nombre": "Anterior", "fecha_inicio": ayer, "fecha_cierre": ayer}
    def editar(cierre):
        return client.put(ruta, headers=h, json={
            "datos": {**datos, "fecha_cierre": cierre}, "password_superadmin": admin3["password"]
        })
    _ok(editar(ayer))
    assert editar((hoy - timedelta(days=2)).isoformat()).status_code == 422
    assert client.post(ruta + "/ajustes", headers={**h, "Idempotency-Key": "cerrado"},
                       json={"tipo": "suma", "monto": 10}).status_code == 409
    otro = f"/apartados/{_crear(client, h, 'Nuevo', hoy.isoformat())}"
    assert [p["id_producto"] for p in _ok(client.get(otro + "/productos", headers=h))] == [pid]
    _ok(client.put(otro + "/productos", headers=h, json=[_asignar(pid)]))
    assert editar(hoy.isoformat()).status_code == 409
    assert editar(None).status_code == 409
    _pagar(client, a, cuenta, 60)
    _ok(client.post("/entrada_mercancia_lote", headers=h, json={"items": [
        {"id_producto": pid, "cantidad": 2, "precio_costo": 12}
    ]}))
    anterior = _ok(client.get(ruta + "/reporte?filtro=mes&todos=true", headers=h))
    assert anterior["saldo"] == 40 and anterior["hasta"] == ayer and not anterior["siguiente"]
    assert _ok(client.get(ruta + "/reporte", headers=h))["desde"] == ayer
    assert client.get(ruta + "/reporte?fecha=" + hoy.isoformat(), headers=h).status_code == 422
    nuevo = _ok(client.get(otro + "/reporte", headers=h))
    assert nuevo["total"] == {"vendido": 60, "invertido": 24, "diferencia": 36}
    assert nuevo["saldo"] == 136.25
    resumen = _ok(client.get(f"/resumen_turno/{a['id_turno']}", headers=h))
    assert resumen["reglas_resumen"] == {"Time": 100} and resumen["total_neto"] == 0


def test_fiado_previo_y_abono_manual_no_se_duplican(client, apartado, dos_tiendas):
    from database import conectar_bd
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    _, cuenta = _cuenta_nueva(client, h)
    ajeno = _producto(client, dos_tiendas["b"])
    assert _fiar(client, a, cuenta, [{"producto": "Time", "id_producto": ajeno, "precio": 50}]).status_code == 400
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("""INSERT INTO detalle_fiado (id_tienda,id_cuenta,producto,cantidad,precio)
                       VALUES (%s,%s,'Time',1,50)""", (a["id_tienda"], cuenta))
        cur.execute("INSERT INTO abonos (id_tienda,id_cuenta,monto) VALUES (%s,%s,30)", (a["id_tienda"], cuenta))
        cn.commit()
    _ok(client.post(ruta + "/ajustes", headers={**h, "Idempotency-Key": "previo"},
                    json={"tipo": "suma", "monto": 30}))
    _pagar(client, a, cuenta, 20)
    r = _ok(client.get(ruta + "/reporte", headers=h))
    assert r["total"]["vendido"] == 20 and r["saldo"] == 150.25


def _cuadrar_desglose(reporte):
    from decimal import Decimal
    for campo in ("vendido", "invertido", "diferencia"):
        bloques = reporte["desglose"]
        assert sum(Decimal(str(b["total"][campo])) for b in bloques) == Decimal(str(reporte["total"][campo]))
        for b in bloques:
            assert sum(Decimal(str(p[campo])) for p in b["productos"]) == Decimal(str(b["total"][campo]))


def test_desglose_inversion_compartida_y_compras_propias(client, apartado, dos_tiendas):
    ruta, h, time = apartado
    a = dos_tiendas["a"]
    suelto = _producto(client, a, "Cigarro suelto")
    otro = _producto(client, a, "Cigarro extra")
    cajetilla = _producto(client, a, "Cajetilla")
    caja = _producto(client, a, "Caja de Time")
    productos = [_asignar(time, papeles=["venta"]), _asignar(caja, papeles=["compra"]),
                 _asignar(suelto, "Tabaco"), _asignar(cajetilla, "Tabaco", ["compra"])]
    _ok(client.put(ruta + "/productos", headers=h, json=productos))
    _ok(client.post("/entrada_mercancia_lote", headers=h, json={"items": [
        {"id_producto": cajetilla, "cantidad": 3, "precio_costo": 100},
        {"id_producto": caja, "cantidad": 2, "precio_costo": 25},
        {"id_producto": suelto, "cantidad": 1, "precio_costo": 10}
    ]}))
    r = _ok(client.get(ruta + "/reporte", headers=h))
    _cuadrar_desglose(r)
    assert {p["producto"]: p["invertido"] for p in r["desglose"][0]["productos"]} == {
        "Time": 50, "Cigarro suelto": 310}
    productos.append(_asignar(otro, "Tabaco", ["venta"]))
    _ok(client.put(ruta + "/productos", headers=h, json=productos))
    nuevo = _ok(client.get(ruta + "/reporte", headers=h))
    _cuadrar_desglose(nuevo)
    assert nuevo["saldo"] == r["saldo"] and nuevo["total"] == r["total"]
    assert {p["producto"]: p["invertido"] for p in nuevo["desglose"][0]["productos"]} == {
        "Time": 50, "Cigarro suelto": 10, "Cigarro extra": 0, "Inversión compartida": 300}


def test_desglose_por_dia_semana_y_mes_con_limites(client, apartado, dos_tiendas):
    from database import conectar_bd
    ruta, h, pid = apartado
    a = dos_tiendas["a"]
    with conectar_bd() as cn, cn.cursor() as cur:
        cur.execute("UPDATE apartados SET fecha_cierre = '2024-03-12' WHERE id_tienda = %s", (a["id_tienda"],))
        for fecha in ("2024-02-27", "2024-03-03", "2024-03-04", "2024-03-12", "2024-03-13"):
            cur.execute("""
                INSERT INTO movimientos (id_tienda, id_turno, tipo_movimiento, fecha_hora,
                                         id_producto_ref, producto, precio_unitario)
                VALUES (%s, %s, 'VENTA', %s, %s, 'Nombre viejo', 10)
            """, (a["id_tienda"], a["id_turno"], fecha, pid))
            cur.execute("""
                INSERT INTO entradas_mercancia (id_tienda, id_producto, fecha_entrada, cantidad, precio_costo)
                VALUES (%s, %s, %s, 0.5, 1.01)
            """, (a["id_tienda"], pid, fecha))
        cn.commit()

    def reporte(filtro, fecha, todos=False):
        r = _ok(client.get(ruta + "/reporte", headers=h, params={"filtro": filtro, "fecha": fecha, "todos": todos}))
        _cuadrar_desglose(r)
        assert r["saldo"] == 138.23
        assert all(b["productos"][0]["producto"] == "Time" for b in r["desglose"])
        return [(b["desde"], b["hasta"], b["total"]["vendido"]) for b in r["desglose"]]

    assert reporte("dia", "2024-03-03") == [("2024-03-03", "2024-03-03", 10)]
    semana = reporte("semana", "2024-02-29")
    assert len(semana) == 6 and [x[2] for x in semana] == [10, 0, 0, 0, 0, 10]
    assert reporte("mes", "2024-03-01") == [
        ("2024-03-01", "2024-03-03", 10), ("2024-03-04", "2024-03-10", 10),
        ("2024-03-11", "2024-03-12", 10)]
    assert reporte("mes", "2024-01-01", True) == [
        ("2024-02-27", "2024-02-29", 10), ("2024-03-01", "2024-03-12", 30)]
