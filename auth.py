import os
import threading
from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from cachetools import TTLCache
from database import db_pool, conectar_bd
from models import TokenData, LoginRequest, CambioPassword
from helpers import _auth_cache, _cache_lock, _invalidar_cache_tienda

# ─── SEGURIDAD: JWT y Bcrypt ──────────────────────────────────────────────────
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY no definida. Agrégala en las variables de entorno de Render.")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30  # 30 días

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")


def get_current_user(token: str = Depends(oauth2_scheme)) -> TokenData:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas, token expirado o cuenta desactivada",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        id_tienda: int = payload.get("id_tienda")
        id_usuario: int = payload.get("id_usuario")
        token_version: int = payload.get("token_version")
        if id_tienda is None or id_usuario is None or token_version is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    # ← La versión va DENTRO de la clave de caché: un token viejo (con
    # token_version vieja) nunca puede reusar la entrada de caché de un
    # token nuevo, sin importar timing ni cuántos procesos/workers corran.
    cache_key = f"{id_tienda}:{id_usuario}:{token_version}"
    with _cache_lock:
        if cache_key in _auth_cache:
            return _auth_cache[cache_key]

    conexion = db_pool.get_connection()
    cursor = None
    try:
        cursor = conexion.cursor(dictionary=True)
        cursor.execute("""
            SELECT t.activa, t.estado_pago, u.id_usuario, u.rol, u.token_version
            FROM tiendas t
            LEFT JOIN usuarios u ON u.id_usuario = %s AND u.activo = 1 AND u.id_tienda = t.id_tienda
            WHERE t.id_tienda = %s
        """, (id_usuario, id_tienda))
        estado = cursor.fetchone()
        if (not estado or not estado['activa'] or not estado['id_usuario']
                or estado['token_version'] != token_version):
            raise credentials_exception

        # ← CORRECCIÓN CRÍTICA: el rol viene de la BD, no del token
        rol_verificado = estado['rol']

        # ← Enforcement de impago: bloquea la tienda si está ATRASADO,
        # salvo al superadmin (para que nunca se quede fuera de su propio panel).
        if estado['estado_pago'] == 'ATRASADO' and rol_verificado != 'superadmin':
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="Suscripción vencida. Contacta al administrador para reactivar el servicio."
            )

        token_data = TokenData(id_tienda=id_tienda, id_usuario=id_usuario, rol=rol_verificado)
        with _cache_lock:
            _auth_cache[cache_key] = token_data
        return token_data
    finally:
        if cursor is not None:
            cursor.close()
        conexion.close()


# ─── Auth Endpoint ────────────────────────────────────────────────────────────
from slowapi import Limiter
from slowapi.util import get_remote_address

def _ip_cliente(request: Request) -> str:
    # #73: detrás de Render el X-Forwarded-For lo puede falsificar el cliente;
    # CF-Connecting-IP lo fija Cloudflare. Sin ese encabezado (local, tests) usa la IP directa.
    return request.headers.get("cf-connecting-ip") or get_remote_address(request)


limiter = Limiter(key_func=_ip_cliente, default_limits=["300/minute"])


def register_auth_routes(app):
    @app.post("/login")
    @limiter.limit("10/minute")
    def login(request: Request, datos: LoginRequest):

        conexion = conectar_bd()
        cursor = None
        try:
            cursor = conexion.cursor(dictionary=True)
            cursor.execute("""
                        SELECT id_usuario, id_tienda, password_hash, rol, token_version 
                        FROM usuarios 
                        WHERE username = %s AND activo = 1
                    """, (datos.username,)
            )
            user = cursor.fetchone()
            password_hash = user['password_hash'] if user else "$2b$12$uc.7exRwSCTrZ21YdIgWEOd2WRWiEgLv9ewLqlTYCF6qWnRpMCQpa"
            password_ok = pwd_context.verify(datos.password, password_hash)
            if not user or not password_ok:
                raise HTTPException(status_code=401, detail="Credenciales inválidas")

            if user.get('rol') == 'superadmin':
                expire = datetime.now(tz=timezone.utc) + timedelta(days=2)
            else:
                expire = datetime.now(tz=timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
            # ────────────────────────────────────────────────────────────
            encoded_jwt = jwt.encode(
                {"id_tienda": user['id_tienda'], "id_usuario": user['id_usuario'],
                 "rol": user.get('rol', 'cajero'), "token_version": user['token_version'], "exp": expire},
                SECRET_KEY, algorithm=ALGORITHM
            )
            return {"access_token": encoded_jwt, "token_type": "bearer", "rol": user.get('rol', 'cajero')}
        finally:
            if cursor is not None:
                cursor.close()
            conexion.close()

def register_yo_route(app):
    @app.get("/yo")
    def obtener_yo(user: TokenData = Depends(get_current_user)):
        conexion = conectar_bd()
        cursor = None
        try:
            cursor = conexion.cursor(dictionary=True)
            cursor.execute("""
                SELECT u.username, t.nombre_comercial
                FROM usuarios u
                JOIN tiendas t ON t.id_tienda = u.id_tienda
                WHERE u.id_usuario = %s AND u.id_tienda = %s
            """, (user.id_usuario, user.id_tienda))
            fila = cursor.fetchone()
            return {
                "username": fila["username"] if fila else "—",
                "nombre_tienda": fila["nombre_comercial"] if fila else "—"
            }
        finally:
            if cursor:
                cursor.close()
            conexion.close()

    @app.put("/yo/password")
    @limiter.limit("5/minute")
    def cambiar_mi_password(request: Request, datos: CambioPassword, user: TokenData = Depends(get_current_user)):
        if datos.password_actual == datos.password_nueva:
            raise HTTPException(status_code=400, detail="La contraseña nueva debe ser distinta a la actual")
        conexion = conectar_bd()
        cursor = None
        try:
            cursor = conexion.cursor(dictionary=True)
            cursor.execute(
                "SELECT password_hash FROM usuarios WHERE id_usuario = %s AND id_tienda = %s AND activo = 1",
                (user.id_usuario, user.id_tienda)
            )
            fila = cursor.fetchone()
            if not fila or not pwd_context.verify(datos.password_actual, fila['password_hash']):
                raise HTTPException(status_code=400, detail="La contraseña actual es incorrecta")
            cursor.execute(
                "UPDATE usuarios SET password_hash = %s, token_version = token_version + 1 "
                "WHERE id_usuario = %s AND id_tienda = %s",
                (pwd_context.hash(datos.password_nueva), user.id_usuario, user.id_tienda)
            )
            cursor.execute(
                "SELECT token_version FROM usuarios WHERE id_usuario = %s AND id_tienda = %s",
                (user.id_usuario, user.id_tienda)
            )
            nueva_version = cursor.fetchone()['token_version']
            conexion.commit()
            _invalidar_cache_tienda(user.id_tienda)
            if user.rol == 'superadmin':
                expire = datetime.now(tz=timezone.utc) + timedelta(days=2)
            else:
                expire = datetime.now(tz=timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
            nuevo_token = jwt.encode(
                {"id_tienda": user.id_tienda, "id_usuario": user.id_usuario,
                 "rol": user.rol, "token_version": nueva_version, "exp": expire},
                SECRET_KEY, algorithm=ALGORITHM
            )
            return {"mensaje": "Contraseña actualizada", "access_token": nuevo_token}
        finally:
            if cursor:
                cursor.close()
            conexion.close()