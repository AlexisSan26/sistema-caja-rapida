"""
Tests de permisos por rol (#28, paso 4).

Cada grupo de endpoints «solo dueño» agrega aquí sus tests: el cajero recibe
403 y no cambia nada; el dueño sí puede. Usan la fixture `dos_tiendas`
(cajero con turno abierto) y `crear_usuario` para el dueño de la misma tienda.
"""


# ─── Grupo 1: configuración del corte y archivar producto ────────────────────
def test_cajero_no_puede_guardar_la_configuracion_del_corte(client, dos_tiendas):
    a = dos_tiendas["a"]
    r = client.put("/configuracion_tienda", headers=a["headers"], json={
        "reglas": [{"nombre": "Cigarros", "claves": "cigarro", "ids_productos": []}], "gastos_fijos": []})
    assert r.status_code == 403
    assert r.json()["detail"] == "Acción reservada al dueño de la tienda"
    assert client.get("/configuracion_tienda", headers=a["headers"]).json()["reglas"] == []


def test_dueno_si_puede_guardar_la_configuracion_y_el_cajero_la_sigue_leyendo(client, dos_tiendas, crear_usuario):
    a = dos_tiendas["a"]
    dueno = crear_usuario(a["id_tienda"], rol="dueno")
    r = client.put("/configuracion_tienda", headers=dueno["headers"], json={
        "reglas": [], "gastos_fijos": [{"nombre": "Renta", "monto": 10}]})
    assert r.status_code == 200, r.text
    # La pantalla Configuración y el corte la leen con la cuenta del cajero
    r = client.get("/configuracion_tienda", headers=a["headers"])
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