async function cargarClientes() {
    document.getElementById("lista-clientes").innerHTML = "<p class='text-center text-muted mt-4'>Cargando...</p>";
    try {
        const res = await fetch(`${API_URL}/clientes`);
        const clientes = await res.json();
        if (Array.isArray(clientes)) clientesCache = clientes;  // mantiene fresca la lista del desplegable de Fiado en Caja
        if (clientes.length === 0) {
            document.getElementById("lista-clientes").innerHTML = "<p class='text-center text-muted mt-4'>No hay clientes registrados.</p>";
            return;
        }
        document.getElementById("lista-clientes").innerHTML = clientes.map(c => {
            const saldo = parseFloat(c.saldo_actual);
            const colorSaldo = saldo <= 0 ? 'saldo-cero' : 'saldo-deuda';
            const textoSaldo = saldo <= 0 ? 'Al corriente ✅' : `Debe $${saldo.toFixed(2)}`;
            return `<div class="card mb-2 shadow-sm tarjeta-cliente">
                <div class="card-body py-2 px-3 d-flex justify-content-between align-items-center">
                    <div onclick="abrirCuentaCliente(${c.id_cliente})" style="flex:1;cursor:pointer;">
                        <div class="fw-bold">${esc(c.nombre)}</div>
                        <small class="text-muted">${esc(c.telefono || '')}</small>
                    </div>
                    <div class="${colorSaldo} me-2">${textoSaldo}</div>
                    <button class="btn btn-sm btn-outline-secondary py-0 px-2 me-1" data-id="${c.id_cliente}" data-nombre="${esc(c.nombre)}" onclick="editarNombreClienteBtn(this)" title="Editar nombre">🏷️</button>
                    <button class="btn btn-sm btn-outline-secondary py-0 px-2 me-1 solo-dueno" data-id="${c.id_cliente}" data-nombre="${esc(c.nombre)}" data-limite="${c.limite_credito === null ? '' : esc(c.limite_credito)}" onclick="editarLimiteClienteBtn(this)" title="Editar límite de crédito">✏️</button>
                    <button class="btn btn-sm btn-outline-danger py-0 px-2 solo-dueno" data-id="${c.id_cliente}" data-nombre="${esc(c.nombre)}" onclick="eliminarClienteBtn(this)">🗑️</button>
                </div>
            </div>`;
        }).join("");
    } catch (e) {
        document.getElementById("lista-clientes").innerHTML = "<p class='text-danger text-center mt-4'>Error al cargar clientes.</p>";
    }
}

async function abrirCuentaCliente(idCliente) {
    try {
        const res = await fetch(`${API_URL}/cuenta_fiado/${idCliente}`);
        const datos = await res.json();
        clienteFiadoActual = { id_cliente: idCliente, id_cuenta: datos.id_cuenta };
        liberarClaveIdempotente("abono_" + datos.id_cuenta);  // #66: abrir el modal = abono nuevo

        document.getElementById("bs-fiado-nombre").textContent = datos.cliente.nombre;
        document.getElementById("bs-fiado-tel").textContent = datos.cliente.telefono || "";
        const saldo = parseFloat(datos.saldo);
        document.getElementById("bs-fiado-saldo").textContent = `$${saldo.toFixed(2)}`;
        document.getElementById("bs-fiado-saldo").className = saldo <= 0 ? 'h4 mb-0 saldo-cero' : 'h4 mb-0 saldo-deuda';

        if (datos.detalle.length === 0) {
            document.getElementById("bs-fiado-detalle").innerHTML = "<p class='text-muted text-center py-2'>Sin productos fiados.</p>";
        } else {
            document.getElementById("bs-fiado-detalle").innerHTML = `
                <table class="table table-sm mb-0">
                    <thead class="table-light"><tr><th>Fecha</th><th>Producto</th><th class="text-end">Total</th></tr></thead>
                    <tbody>${datos.detalle.map(d =>
                        `<tr><td>${d.fecha}</td><td>${esc(d.producto)} x${d.cantidad}</td><td class="text-end">$${parseFloat(d.subtotal).toFixed(2)}</td></tr>`
                    ).join("")}</tbody>
                </table>`;
        }

        if (datos.abonos.length === 0) {
            document.getElementById("bs-fiado-abonos").innerHTML = "<p class='text-muted text-center py-2'>Sin abonos registrados.</p>";
        } else {
            const iconosPago = { efectivo: "💵 Efectivo", tarjeta: "💳 Tarjeta", transferencia: "📲 Transferencia" };
            document.getElementById("bs-fiado-abonos").innerHTML = `
                <table class="table table-sm mb-0">
                    <thead class="table-light"><tr><th>Fecha</th><th>Nota</th><th class="text-end">Monto</th></tr></thead>
                    <tbody>${datos.abonos.map(a =>
                        `<tr><td>${a.fecha}</td><td>${esc(a.nota || '')} ${iconosPago[a.metodo_pago] || ''}</td><td class="text-end text-success">$${parseFloat(a.monto).toFixed(2)}</td></tr>`
                    ).join("")}</tbody>
                </table>`;
        }

        document.getElementById("monto-abono").value = "";
        document.getElementById("monto-abono-recibido").value = "";
        document.getElementById("div-abono-cambio").style.display = "none";
        seleccionarMetodoAbono("efectivo");
        document.getElementById("bs-fiado-overlay").style.display = "block";
        setTimeout(() => document.getElementById("bs-fiado").classList.add("visible"), 10);
    } catch (e) { mostrarError("Error al cargar la cuenta."); }
}

function cerrarBsFiado() {
    document.getElementById("bs-fiado").classList.remove("visible");
    setTimeout(() => { document.getElementById("bs-fiado-overlay").style.display = "none"; }, 300);
    clienteFiadoActual = null;
}

function seleccionarMetodoAbono(metodo) {
    if (clienteFiadoActual) liberarClaveIdempotente("abono_" + clienteFiadoActual.id_cuenta);  // #66: cambió el método
    metodoAbonoActual = metodo;
    ["efectivo","tarjeta","transferencia"].forEach(m => {
        const btn = document.getElementById("btn-abono-" + m);
        btn.className = m === metodo
            ? "btn btn-success flex-fill fw-bold btn-sm"
            : "btn btn-outline-success flex-fill fw-bold btn-sm";
    });
    document.getElementById("div-abono-recibido").style.display = metodo === "efectivo" ? "block" : "none";
    document.getElementById("div-abono-cambio").style.display = "none";
    document.getElementById("monto-abono-recibido").value = "";
}

function actualizarCambioAbono() {
    if (clienteFiadoActual && document.activeElement && document.activeElement.id === "monto-abono") liberarClaveIdempotente("abono_" + clienteFiadoActual.id_cuenta);  // #66: cambió el monto
    const monto = parseFloat(document.getElementById("monto-abono").value) || 0;
    const recibido = parseFloat(document.getElementById("monto-abono-recibido").value) || 0;
    const divCambio = document.getElementById("div-abono-cambio");
    if (metodoAbonoActual === "efectivo" && recibido > 0) {
        const cambio = recibido - monto;
        divCambio.style.display = "block";
        document.getElementById("monto-abono-cambio").textContent = `$${cambio.toFixed(2)}`;
        document.getElementById("monto-abono-cambio").className = cambio >= 0
            ? "fw-bold text-success" : "fw-bold text-danger";
    } else {
        divCambio.style.display = "none";
    }
}

async function confirmarAbono() {
    if (!clienteFiadoActual) return;
    if (!idTurnoActual) { alert("Debes tener un turno abierto para registrar un abono."); return; }
    const monto = parseFloat(document.getElementById("monto-abono").value);
    if (isNaN(monto) || monto <= 0) { alert("Ingresa un monto válido."); return; }
    const idCuenta = clienteFiadoActual.id_cuenta;
    const metodoPago = metodoAbonoActual;
    const opAbono = "abono_" + idCuenta;  // #66: clave atada al abono en curso (modal abierto)
    if (enviandoAbono) return;
    enviandoAbono = true;
    toggleBotones('button[onclick="confirmarAbono()"]', true);
    try {
        const res = await fetch(`${API_URL}/registrar_abono`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "Idempotency-Key": claveIdempotente(opAbono) },
            body: JSON.stringify({ id_cuenta: idCuenta, id_turno: idTurnoActual, monto: monto, metodo_pago: metodoPago })
        });
        if (!res.ok) {
            let errorMsg = "Error del servidor.";
            try {
                const errorData = await res.json();
                errorMsg = errorData.detail ? (typeof errorData.detail === "string" ? errorData.detail : JSON.stringify(errorData.detail)) : errorData.mensaje;
            } catch(e) {
                errorMsg = "Error interno (Posible falla en MySQL). Revisa los logs de Render.";
            }
            alert("❌ " + errorMsg);
            return;
        }
        const data = await res.json();
        liberarClaveIdempotente(opAbono);
        cerrarBsFiado();
        cargarClientes();
        actualizarLista();
        mostrarError(data.repetido
            ? `✅ Ese abono de $${monto.toFixed(2)} ya estaba registrado (no se duplicó)`
            : `✅ Abono de $${monto.toFixed(2)} registrado`);
    } catch (e) { mostrarError("No se pudo confirmar el abono. Toca Confirmar otra vez: no se duplicará."); }
    finally { enviandoAbono = false; toggleBotones('button[onclick="confirmarAbono()"]', false); }
}

// #70: los botones de la lista no pasan datos dentro del JS del onclick (un apóstrofo o una comilla en el nombre lo rompía);
// leen id y nombre de data-* y llaman a la función original.
function editarNombreClienteBtn(btn) { editarNombreCliente(parseInt(btn.dataset.id, 10), btn.dataset.nombre); }
function editarLimiteClienteBtn(btn) {
    const lim = btn.dataset.limite;
    editarLimiteCliente(parseInt(btn.dataset.id, 10), btn.dataset.nombre, lim === '' ? null : parseFloat(lim));
}
function eliminarClienteBtn(btn) { eliminarCliente(parseInt(btn.dataset.id, 10), btn.dataset.nombre); }

async function eliminarCliente(idCliente, nombre) {
    if (!confirm(`¿Eliminar a "${nombre}"?\n\nSolo se puede eliminar si no tiene saldo pendiente.`)) return;
    try {
        const res = await fetch(`${API_URL}/clientes/${idCliente}`, { method: "DELETE" });
        const data = await res.json();
        if (!res.ok) { alert("❌ " + (data.detail || "Error al eliminar cliente.")); return; }
        if (data.error) { alert("❌ " + data.error); return; }
        cargarClientes();
    } catch (e) { mostrarError("Error al eliminar cliente."); }
}

function abrirModalNuevoCliente() {
    document.getElementById("modal-nuevo-cliente").style.display = "block";
    document.getElementById("nuevo-cliente-nombre").value = "";
    document.getElementById("nuevo-cliente-tel").value = "";
    document.getElementById("nuevo-cliente-limite").value = "";
}

function cerrarModalNuevoCliente() {
    document.getElementById("modal-nuevo-cliente").style.display = "none";
}

async function guardarNuevoCliente() {
    const nombre = document.getElementById("nuevo-cliente-nombre").value.trim();
    if (!nombre) { alert("El nombre es obligatorio."); return; }
    const limiteVal = document.getElementById("nuevo-cliente-limite").value.trim();
    if (limiteVal && (isNaN(parseFloat(limiteVal)) || parseFloat(limiteVal) < 0)) { alert("Ingresa un límite válido."); return; }
    if (enviandoCliente) return;
    enviandoCliente = true;
    toggleBotones('button[onclick="guardarNuevoCliente()"]', true);
    try {
        const limiteStr = document.getElementById("nuevo-cliente-limite").value.trim();
        const res = await fetch(`${API_URL}/clientes`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                nombre,
                telefono: document.getElementById("nuevo-cliente-tel").value.trim() || null,
                limite_credito: limiteStr ? parseFloat(limiteStr) : null
            })
        });
        const data = await res.json();
        if (!res.ok) { alert("❌ " + (data.detail || "Error al guardar el cliente.")); return; }
        alert("✅ " + data.mensaje);
        cerrarModalNuevoCliente();
        cargarClientes();
    } catch (e) { mostrarError("Error al guardar el cliente."); }
    finally { enviandoCliente = false; toggleBotones('button[onclick="guardarNuevoCliente()"]', false); }
}

async function editarLimiteCliente(idCliente, nombre, limiteActual) {
    const actualTexto = limiteActual === null ? "sin límite" : `$${limiteActual}`;
    const nuevo = prompt(`Límite de crédito para "${nombre}" (actual: ${actualTexto}).\nDeja vacío para quitar el límite:`);
    if (nuevo === null) return; // canceló
    const nuevoLimpio = nuevo.trim();
    const limiteNuevo = nuevoLimpio === "" ? null : parseFloat(nuevoLimpio);
    if (nuevoLimpio !== "" && (isNaN(limiteNuevo) || limiteNuevo < 0)) { alert("Ingresa un número válido."); return; }
    try {
        const res = await fetch(`${API_URL}/clientes/${idCliente}/limite_credito`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ limite_credito: limiteNuevo })
        });
        const data = await res.json();
        if (!res.ok) { alert("❌ " + (data.detail || "Error al actualizar el límite.")); return; }
        cargarClientes();
    } catch (e) { mostrarError("Error al actualizar el límite."); }
}

async function editarNombreCliente(idCliente, nombreActual) {
    const nuevo = prompt(`Nuevo nombre para "${nombreActual}":`, nombreActual);
    if (nuevo === null) return; // canceló
    const nombreNuevo = nuevo.trim();
    if (!nombreNuevo) { alert("El nombre no puede estar vacío."); return; }
    if (nombreNuevo === nombreActual) return; // sin cambios
    try {
        const res = await fetch(`${API_URL}/clientes/${idCliente}/nombre`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ nombre: nombreNuevo })
        });
        const data = await res.json();
        if (!res.ok) { alert("❌ " + (data.detail || "Error al actualizar el nombre.")); return; }
        cargarClientes();
    } catch (e) { mostrarError("Error al actualizar el nombre."); }
}