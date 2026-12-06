"""
Tests de permisos por rol (#28, paso 4).

Cada grupo de endpoints «solo dueño» agrega aquí sus tests: el cajero recibe
403 y no cambia nada; el dueño sí puede. Usan la fixture `dos_tiendas`
(cajero con turno abierto) y `crear_usuario` para el dueño de la misma tienda.
"""


# ─── Grupo 1: configuración del corte y archivar producto ────────────────────
def test_cajero_no_puede_guardar_la_configuracion_del_corte(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")  # 6a: leer la configuración también es solo del dueño
    r = client.put("/configuracion_tienda", headers=a["headers"], json={
        "reglas": [{"nombre": "Cigarros", "claves": "cigarro", "ids_productos": []}], "gastos_fijos": []})
    assert r.status_code == 403
    assert r.json()["detail"] == "Acción reservada al dueño de la tienda"
    assert client.get("/configuracion_tienda", headers=dueno["headers"]).json()["reglas"] == []


def test_dueno_si_puede_guardar_y_leer_la_configuracion(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    r = client.put("/configuracion_tienda", headers=dueno["headers"], json={
        "reglas": [], "gastos_fijos": [{"nombre": "Renta", "monto": 10}]})
    assert r.status_code == 200, r.text
    r = client.get("/configuracion_tienda", headers=dueno["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["gastos_fijos"][0]["nombre"] == "Renta"


def test_cajero_no_puede_archivar_un_producto(client, dos_tiendas):
    a = dos_tiendas["a"]
    pid = client.post("/registrar_producto", headers=a["headers"],
                      json={"nombre_producto": "No se archiva", "precio_sugerido": 5}).json()["id_producto"]
    r = client.delete(f"/eliminar_producto/{pid}", headers=a["headers"])
    assert r.status_code == 403
    ids = {p["id_producto"] for p in client.get("/inventario", headers=a["headers"]).json()}
    assert pid in ids


def test_dueno_si_puede_archivar_un_producto(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    pid = client.post("/registrar_producto", headers=a["headers"],
                      json={"nombre_producto": "Sí se archiva", "precio_sugerido": 5}).json()["id_producto"]
    assert client.delete(f"/eliminar_producto/{pid}", headers=dueno["headers"]).status_code == 200
    ids = {p["id_producto"] for p in client.get("/inventario", headers=a["headers"]).json()}
    assert pid not in ids


# ─── Grupo 2: clientes (eliminar y límite de crédito) ────────────────────────
def _cliente_nuevo(client, caja, nombre="Cliente roles", limite=None):
    r = client.post("/clientes", headers=caja["headers"], json={"nombre": nombre, "limite_credito": limite})
    assert r.status_code == 200, r.text
    return r.json()["id_cliente"]


def _limite_de(client, caja, id_cliente):
    c = next(c for c in client.get("/clientes", headers=caja["headers"]).json() if c["id_cliente"] == id_cliente)
    return None if c["limite_credito"] is None else float(c["limite_credito"])


def test_cajero_no_puede_eliminar_un_cliente(client, dos_tiendas):
    a = dos_tiendas["a"]
    id_cliente = _cliente_nuevo(client, a)
    r = client.delete(f"/clientes/{id_cliente}", headers=a["headers"])
    assert r.status_code == 403
    ids = {c["id_cliente"] for c in client.get("/clientes", headers=a["headers"]).json()}
    assert id_cliente in ids


def test_dueno_si_puede_eliminar_un_cliente_sin_saldo(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    id_cliente = _cliente_nuevo(client, a)
    r = client.delete(f"/clientes/{id_cliente}", headers=dueno["headers"])
    assert r.status_code == 200, r.text
    ids = {c["id_cliente"] for c in client.get("/clientes", headers=a["headers"]).json()}
    assert id_cliente not in ids


def test_cajero_no_puede_cambiar_el_limite_de_credito(client, dos_tiendas):
    a = dos_tiendas["a"]
    id_cliente = _cliente_nuevo(client, a, limite=100)
    r = client.put(f"/clientes/{id_cliente}/limite_credito", headers=a["headers"], json={"limite_credito": 5000})
    assert r.status_code == 403
    assert _limite_de(client, a, id_cliente) == 100


def test_dueno_si_puede_cambiar_el_limite_y_el_cajero_sigue_creando_clientes_y_editando_nombre(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    id_cliente = _cliente_nuevo(client, a, limite=100)  # crear cliente sigue abierto al cajero
    r = client.put(f"/clientes/{id_cliente}/limite_credito", headers=dueno["headers"], json={"limite_credito": 300})
    assert r.status_code == 200, r.text
    assert _limite_de(client, a, id_cliente) == 300
    r = client.put(f"/clientes/{id_cliente}/nombre", headers=a["headers"], json={"nombre": "Nombre corregido"})
    assert r.status_code == 200, r.text


# ─── Grupo 3: precio desde Caja y editar producto ────────────────────────────
def _producto_nuevo(client, caja, nombre, precio=10, stock=5):
    r = client.post("/registrar_producto", headers=caja["headers"],
                    json={"nombre_producto": nombre, "precio_sugerido": precio, "stock_actual": stock})
    assert r.status_code == 200, r.text
    return r.json()["id_producto"]


def _producto_de(client, caja, id_producto):
    return next(p for p in client.get("/inventario", headers=caja["headers"]).json() if p["id_producto"] == id_producto)


def _datos_edicion(nombre, precio, stock):
    return {"nombre_producto": nombre, "precio_sugerido": precio, "precio_costo": None,
            "stock_actual": stock, "stock_minimo": 0, "proveedor": None,
            "codigo_barras": None, "fecha_caducidad": None, "unidad_medida": "pieza"}


def test_cajero_no_puede_cambiar_el_precio_desde_caja(client, dos_tiendas):
    a = dos_tiendas["a"]
    pid = _producto_nuevo(client, a, "Refresco roles", precio=20)
    r = client.put("/actualizar_precio", headers=a["headers"],
                   json={"nombre_producto": "Refresco roles", "nuevo_precio": 1})
    assert r.status_code == 403
    assert float(_producto_de(client, a, pid)["precio_sugerido"]) == 20


def test_dueno_si_puede_cambiar_el_precio_desde_caja(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    pid = _producto_nuevo(client, a, "Galletas roles", precio=20)
    r = client.put("/actualizar_precio", headers=dueno["headers"],
                   json={"nombre_producto": "Galletas roles", "nuevo_precio": 25})
    assert r.status_code == 200, r.text
    assert float(_producto_de(client, a, pid)["precio_sugerido"]) == 25


def test_cajero_no_puede_editar_un_producto(client, dos_tiendas):
    a = dos_tiendas["a"]
    pid = _producto_nuevo(client, a, "Jabón roles", precio=30, stock=5)
    r = client.put(f"/actualizar_producto/{pid}", headers=a["headers"], json=_datos_edicion("Jabón roles", 1, 999))
    assert r.status_code == 403
    p = _producto_de(client, a, pid)
    assert float(p["precio_sugerido"]) == 30
    assert float(p["stock_actual"]) == 5


def test_dueno_si_puede_editar_y_el_cajero_sigue_dando_de_alta_y_vendiendo(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    pid = _producto_nuevo(client, a, "Arroz roles", precio=30, stock=5)  # alta al vuelo sigue abierta
    r = client.put(f"/actualizar_producto/{pid}", headers=dueno["headers"], json=_datos_edicion("Arroz roles", 35, 8))
    assert r.status_code == 200, r.text
    p = _producto_de(client, a, pid)
    assert float(p["precio_sugerido"]) == 35
    assert float(p["stock_actual"]) == 8
    # El cajero vende al precio que sea (el precio del ticket no pasa por el catálogo)
    r = client.post("/registrar_venta_lote", headers=a["headers"], json={
        "id_turno": a["id_turno"], "metodo_pago": "efectivo",
        "items": [{"producto": "Arroz roles", "cantidad": 1, "precio_unitario": 35, "id_producto": pid}]})
    assert r.status_code == 200, r.text
    assert float(_producto_de(client, a, pid)["stock_actual"]) == 7


# ─── Grupo 4: cancelar tickets y movimientos (#64c) ──────────────────────────
def _movs(client, caja):
    return client.get(f"/movimientos_turno/{caja['id_turno']}", headers=caja["headers"]).json()


def test_cajero_no_puede_cancelar_un_ticket_y_no_cambia_nada(client, dos_tiendas):
    a = dos_tiendas["a"]
    pid = _producto_nuevo(client, a, "Leche roles", precio=25, stock=10)
    r = client.post("/registrar_venta_lote", headers=a["headers"], json={
        "id_turno": a["id_turno"], "metodo_pago": "efectivo",
        "items": [{"producto": "Leche roles", "cantidad": 2, "precio_unitario": 25, "id_producto": pid}]})
    assert r.status_code == 200, r.text
    r = client.delete(f"/borrar_lote/{r.json()['id_lote']}", headers=a["headers"])
    assert r.status_code == 403
    assert r.json()["detail"] == "Acción reservada al dueño de la tienda"
    assert float(_producto_de(client, a, pid)["stock_actual"]) == 8  # el stock no regresa
    assert len(_movs(client, a)) == 1                                 # la venta sigue ahí


def test_cajero_no_puede_cancelar_un_movimiento_suelto(client, dos_tiendas):
    a = dos_tiendas["a"]
    r = client.post("/registrar_movimiento", headers=a["headers"], json={
        "id_turno": a["id_turno"], "tipo_movimiento": "RETIRO",
        "producto": "Retiro roles", "cantidad": 1, "precio_unitario": 50})
    assert r.status_code == 200, r.text  # registrar el retiro sigue abierto al cajero
    id_mov = _movs(client, a)[0]["id_movimiento"]
    assert client.delete(f"/borrar_movimiento/{id_mov}", headers=a["headers"]).status_code == 403
    assert len(_movs(client, a)) == 1


def test_dueno_si_puede_cancelar_un_ticket_que_hizo_el_cajero(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    pid = _producto_nuevo(client, a, "Pan roles", precio=5, stock=10)
    r = client.post("/registrar_venta_lote", headers=a["headers"], json={
        "id_turno": a["id_turno"], "metodo_pago": "efectivo",
        "items": [{"producto": "Pan roles", "cantidad": 3, "precio_unitario": 5, "id_producto": pid}]})
    assert r.status_code == 200, r.text
    r = client.delete(f"/borrar_lote/{r.json()['id_lote']}", headers=dueno["headers"])
    assert r.status_code == 200, r.text
    assert float(_producto_de(client, a, pid)["stock_actual"]) == 10
    assert _movs(client, a) == []


# ─── 6a: lectura sensible solo del dueño (Configuración, Reportes, Historial) ─
def test_cajero_no_puede_leer_la_configuracion_y_el_dueno_si(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    r = client.get("/configuracion_tienda", headers=a["headers"])
    assert r.status_code == 403
    assert r.json()["detail"] == "Acción reservada al dueño de la tienda"
    r = client.get("/configuracion_tienda", headers=dueno["headers"])
    assert r.status_code == 200, r.text
    assert r.json() == {"reglas": [], "gastos_fijos": []}


def test_cajero_no_puede_ver_los_reportes_y_el_dueno_si(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    assert client.get("/reporte_productos?dias=7", headers=a["headers"]).status_code == 403
    assert client.get(f"/resumen_dashboard_turno/{a['id_turno']}", headers=a["headers"]).status_code == 403
    assert client.get("/reporte_productos?dias=7", headers=dueno["headers"]).status_code == 200
    r = client.get(f"/resumen_dashboard_turno/{a['id_turno']}", headers=dueno["headers"])
    assert r.status_code == 200, r.text


def test_cajero_no_puede_ver_el_historial_de_turnos_y_el_dueno_si(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    # El cajero sigue cerrando su turno (el corte sigue abierto para él)
    assert client.post(f"/corte_caja/{a['id_turno']}", headers=a["headers"], json={}).status_code == 200
    assert client.get("/historial_turnos", headers=a["headers"]).status_code == 403
    r = client.get("/historial_turnos", headers=dueno["headers"])
    assert r.status_code == 200, r.text
    assert a["id_turno"] in {t["id_turno"] for t in r.json()}


def test_el_dashboard_de_otra_tienda_no_se_filtra_al_dueno(client, dos_tiendas, crear_usuario):
    a, b = dos_tiendas["a"], dos_tiendas["b"]
    dueno_a = crear_usuario(a["id_tienda"], rol="dueno")
    r = client.post("/registrar_venta_lote", headers=b["headers"], json={
        "id_turno": b["id_turno"], "metodo_pago": "efectivo",
        "items": [{"producto": "Venta de B", "cantidad": 1, "precio_unitario": 99}]})
    assert r.status_code == 200, r.text
    d = client.get(f"/resumen_dashboard_turno/{b['id_turno']}", headers=dueno_a["headers"])
    assert d.status_code == 200, d.text
    assert d.json()["venta_total"] == 0  # pide el turno de B con credencial de A: no ve nada de B