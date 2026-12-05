-- 004 — #28: rol «dueno» (por ahora no restringe nada; solo existe el valor).
-- Se agrega AL FINAL de la lista para que MySQL no tenga que reconstruir la tabla.
-- Aplicar en Aiven entre 2:00 y 8:00 am (fuera del horario de Novedades Portilla).
ALTER TABLE usuarios
  MODIFY COLUMN rol enum('superadmin','cajero','dueno') NOT NULL DEFAULT 'cajero';