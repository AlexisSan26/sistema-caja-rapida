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