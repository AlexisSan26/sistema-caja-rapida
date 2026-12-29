-- 005 — Apartados de dinero por tienda
CREATE TABLE IF NOT EXISTS apartados (
  id int NOT NULL AUTO_INCREMENT,
  id_tienda int NOT NULL,
  nombre varchar(100) NOT NULL,
  fecha_inicio date NOT NULL,
  saldo_inicial decimal(14,2) NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY uk_apartado_tienda (id_tienda, id),
  CONSTRAINT fk_apartado_tienda FOREIGN KEY (id_tienda) REFERENCES tiendas (id_tienda) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Una fila por producto. SET permite que se venda y se compre en el mismo apartado.
CREATE TABLE IF NOT EXISTS apartado_productos (
  id_tienda int NOT NULL,
  id_apartado int NOT NULL,
  id_producto int NOT NULL,
  grupo varchar(80) NOT NULL,
  papel set('venta','compra') NOT NULL,
  PRIMARY KEY (id_tienda, id_producto),
  KEY idx_ap_productos (id_tienda, id_apartado),
  CONSTRAINT chk_ap_papel CHECK (papel <> ''),
  CONSTRAINT fk_ap_productos_apartado FOREIGN KEY (id_tienda, id_apartado) REFERENCES apartados (id_tienda, id) ON DELETE CASCADE,
  CONSTRAINT fk_ap_productos_producto FOREIGN KEY (id_producto) REFERENCES productos (id_producto) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS apartado_ajustes (
  id int NOT NULL AUTO_INCREMENT,
  id_tienda int NOT NULL,
  id_apartado int NOT NULL,
  fecha datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  tipo enum('suma','resta') NOT NULL,
  monto decimal(14,2) NOT NULL,
  nota varchar(200) DEFAULT NULL,
  PRIMARY KEY (id),
  KEY idx_ap_ajustes (id_tienda, id_apartado, fecha),
  CONSTRAINT chk_ap_monto CHECK (monto > 0),
  CONSTRAINT fk_ap_ajustes_apartado FOREIGN KEY (id_tienda, id_apartado) REFERENCES apartados (id_tienda, id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
