-- Aplicar una vez después de 005 y antes del backend nuevo, en MySQL 8.
-- Los dos extremos del periodo son inclusivos. NULL deja el apartado abierto.
ALTER TABLE apartados
  ADD COLUMN fecha_cierre date DEFAULT NULL AFTER fecha_inicio,
  ADD CONSTRAINT chk_ap_fechas CHECK (fecha_cierre IS NULL OR fecha_cierre >= fecha_inicio);

-- El router serializa por tienda las asignaciones y los cambios de periodo.
ALTER TABLE apartado_productos
  DROP PRIMARY KEY,
  ADD PRIMARY KEY (id_tienda, id_producto, id_apartado);

-- Una partida por producto fiado. Una deuda trasladada al cancelar un abono
-- puede contener varios productos bajo un único renglón visible al cliente.
CREATE TABLE fiado_partidas (
  id_partida bigint NOT NULL AUTO_INCREMENT,
  id_tienda int NOT NULL,
  id_detalle int NOT NULL,
  id_producto int DEFAULT NULL,
  importe decimal(16,5) NOT NULL,
  PRIMARY KEY (id_partida),
  KEY idx_fp_detalle (id_tienda, id_detalle),
  KEY idx_fp_producto (id_tienda, id_producto),
  CONSTRAINT fk_fp_detalle FOREIGN KEY (id_detalle) REFERENCES detalle_fiado (id_detalle) ON DELETE CASCADE,
  CONSTRAINT fk_fp_tienda FOREIGN KEY (id_tienda) REFERENCES tiendas (id_tienda) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Incluye la parte general y los pagos digitales para no cobrar dos veces
-- la misma deuda. Los abonos previos al cambio solo consumen saldo pendiente.
CREATE TABLE abono_partidas (
  id_tienda int NOT NULL,
  id_abono int NOT NULL,
  id_partida bigint NOT NULL,
  monto decimal(10,2) NOT NULL,
  anterior tinyint(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (id_tienda, id_abono, id_partida),
  KEY idx_abp_partida (id_tienda, id_partida),
  CONSTRAINT chk_abp_monto CHECK (monto > 0),
  CONSTRAINT fk_abp_abono FOREIGN KEY (id_abono) REFERENCES abonos (id_abono) ON DELETE CASCADE,
  CONSTRAINT fk_abp_partida FOREIGN KEY (id_partida) REFERENCES fiado_partidas (id_partida) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
