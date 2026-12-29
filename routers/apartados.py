from contextlib import contextmanager

from fastapi import APIRouter, Depends, Header, HTTPException
from mysql.connector import IntegrityError

from auth import get_current_user
from database import conectar_bd
from helpers import _idem_guardar, _idem_huella, _idem_reservar, _require_dueno
from models import ApartadoNuevo, ProductoApartado, TokenData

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
        SELECT id, fecha_inicio, saldo_inicial, CURDATE() AS hoy
        FROM apartados WHERE id_tienda = %s AND id = %s
    """ + (" FOR UPDATE" if bloquear else ""), (tienda, apartado))
    fila = cursor.fetchone()
    if not fila:
        raise HTTPException(404, "Apartado no encontrado")
    return fila


@router.get("")
def listar_apartados(user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        cursor.execute("SELECT CURDATE() AS hoy")
        hoy = cursor.fetchone()["hoy"]
        cursor.execute("""
            SELECT id, nombre, fecha_inicio, saldo_inicial FROM apartados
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
        if datos.fecha_inicio > cursor.fetchone()["hoy"]:
            raise HTTPException(422, "La fecha de inicio no puede ser futura")
        cursor.execute("""
            INSERT INTO apartados (id_tienda, nombre, fecha_inicio, saldo_inicial)
            VALUES (%s, %s, %s, %s)
        """, (user.id_tienda, datos.nombre.strip(), datos.fecha_inicio, datos.saldo_inicial))
        respuesta = {"id": cursor.lastrowid}
        _idem_guardar(cursor, user.id_tienda, idempotency_key, respuesta, huella)
        return respuesta


@router.get("/{id_apartado}/productos")
def productos_apartado(id_apartado: int, user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        _apartado(cursor, user.id_tienda, id_apartado)
        cursor.execute("""
            SELECT p.id_producto, p.nombre_producto, p.codigo_barras, ap.grupo,
                   CAST(ap.papel AS CHAR) AS papel
            FROM productos p
            LEFT JOIN apartado_productos ap
              ON ap.id_tienda = p.id_tienda AND ap.id_producto = p.id_producto
            WHERE p.id_tienda = %s
              AND ((p.activo = 1 AND ap.id_apartado IS NULL) OR ap.id_apartado = %s)
            ORDER BY p.nombre_producto, p.id_producto
        """, (user.id_tienda, id_apartado))
        return cursor.fetchall()


@router.put("/{id_apartado}/productos")
def guardar_productos(id_apartado: int, productos: list[ProductoApartado],
                      user: TokenData = Depends(get_current_user)):
    with _cursor(user) as cursor:
        _apartado(cursor, user.id_tienda, id_apartado, bloquear=True)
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
