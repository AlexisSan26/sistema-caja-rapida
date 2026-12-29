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
