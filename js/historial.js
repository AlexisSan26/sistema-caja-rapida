let cacheTurnos = null;
let cacheResumenes = {};

async function cargarHistorial() {
    document.getElementById("lista-historial").innerHTML = "<p class='text-center text-muted mt-3'>Cargando...</p>";
    document.getElementById("detalle-historial").innerHTML = "";
    document.getElementById("input-fecha-manual").value = "";
    try {
        const res = await fetch(`${API_URL}/historial_turnos`);
        cacheTurnos = await res.json();
        renderListaHistorial(cacheTurnos.slice(0, 10));
    } catch (e) {
        if (cacheTurnos) { renderListaHistorial(cacheTurnos.slice(0, 10)); return; }
        document.getElementById("lista-historial").innerHTML = "<p class='text-danger mt-3'>Error al cargar historial.</p>";
    }
}

function filtrarHistorialPorFecha() {
    if (!cacheTurnos) return;
    const fecha = document.getElementById("input-fecha-manual").value;
    if (!fecha) { renderListaHistorial(cacheTurnos); return; }
    const filtrados = cacheTurnos.filter(t => {
        if (!t.fecha_apertura) return false;
        return t.fecha_apertura.toString().startsWith(fecha);
    });
    renderListaHistorial(filtrados);
    document.getElementById("detalle-historial").innerHTML = "";
}

function renderListaHistorial(turnos) {
    const lista = document.getElementById("lista-historial");
    if (!turnos || turnos.length === 0) {
        lista.innerHTML = "<p class='text-center text-muted mt-3'>No hay cortes para esta fecha.</p>";
        return;
    }
    lista.innerHTML = turnos.map(t => {
        const fmt = (f, ops) => f ? new Date(f.replace(' ','T')).toLocaleDateString('es-MX', ops) : '—';
        const fmtHora = f => f ? new Date(f.replace(' ','T')).toLocaleTimeString('es-MX', { hour:'2-digit', minute:'2-digit' }) : '—';
        const diaOp   = fmt(t.fecha_apertura, { weekday:'long', day:'numeric', month:'long' });
        const diaAp   = fmt(t.fecha_apertura, { day:'2-digit', month:'short' });
        const diaCI   = fmt(t.fecha_cierre,   { day:'2-digit', month:'short' });
        const horaAp  = fmtHora(t.fecha_apertura);
        const horaCI  = fmtHora(t.fecha_cierre);
        return `<button class="list-group-item list-group-item-action" id="turno-btn-${t.id_turno}" onclick="seleccionarTurno(${t.id_turno})">
            <div class="fw-semibold mb-1">${diaOp}</div>
            <div class="d-flex justify-content-between" style="font-size:.82rem; color:#555;">
                <span>🟢 Ap: ${diaAp} ${horaAp}</span>
                <span>🔴 Ci: ${diaCI} ${horaCI}</span>
            </div>
        </button>`;
    }).join("");
}

function seleccionarTurno(idTurno) {
    if (!cacheTurnos) return;
    const turno = cacheTurnos.find(t => t.id_turno === idTurno);
    if (!turno) return;
    const fmt = (f, ops) => f ? new Date(f.replace(' ','T')).toLocaleDateString('es-MX', ops) : '—';
    const fmtHora = f => f ? new Date(f.replace(' ','T')).toLocaleTimeString('es-MX', { hour:'2-digit', minute:'2-digit' }) : '—';
    const diaOp  = fmt(turno.fecha_apertura, { weekday:'long', day:'numeric', month:'long' });
    const diaAp  = fmt(turno.fecha_apertura, { day:'2-digit', month:'short' });
    const diaCI  = fmt(turno.fecha_cierre,   { day:'2-digit', month:'short' });
    const horaAp = fmtHora(turno.fecha_apertura);
    const horaCI = fmtHora(turno.fecha_cierre);
    document.getElementById("lista-historial").innerHTML = `
        <button class="list-group-item list-group-item-action" style="border-left:4px solid #198754;" onclick="mostrarTodosLosTurnos()">
            <div class="fw-semibold mb-1">${diaOp}</div>
            <div class="d-flex justify-content-between" style="font-size:.82rem; color:#555;">
                <span>🟢 Ap: ${diaAp} ${horaAp}</span>
                <span>🔴 Ci: ${diaCI} ${horaCI}</span>
            </div>
        </button>
        <div class="text-center mt-1">
            <button class="btn btn-sm btn-link text-secondary p-0" onclick="mostrarTodosLosTurnos()">← Ver todos</button>
        </div>`;
    verDetalleHistorial(idTurno);
}

function mostrarTodosLosTurnos() {
    document.getElementById("detalle-historial").innerHTML = "";
    renderListaHistorial(cacheTurnos ? cacheTurnos.slice(0, 10) : []);
}

async function verDetalleHistorial(idTurno) {
    document.getElementById("detalle-historial").innerHTML = "<p class='text-center mt-3'>Cargando...</p>";
    try {
        const [resResumen, resMov] = await Promise.all([
            cacheResumenes[idTurno]
                ? Promise.resolve({ json: () => cacheResumenes[idTurno], ok: true, _cached: true })
                : fetch(`${API_URL}/resumen_turno/${idTurno}`),
            fetch(`${API_URL}/movimientos_turno/${idTurno}`)
        ]);
        const datos = resResumen._cached ? cacheResumenes[idTurno] : await resResumen.json();
        if (!resResumen._cached) cacheResumenes[idTurno] = datos;
        const movimientos = await resMov.json();

        const tarjetas = tarjetasMovimientosHTML(agruparMovimientos(movimientos));
        const listaHTML = `
            <div class="card mt-3 mb-4 shadow-sm">
                <div class="card-header bg-dark text-white text-center p-2">
                    <h6 class="mb-0 text-white">Movimientos del Turno</h6>
                </div>
                <div class="card-body p-2 tabla-scroll" style="max-height:340px;">
                    ${tarjetas || '<p class="text-center text-muted mb-0">Sin movimientos en este turno.</p>'}
                </div>
            </div>`;

        document.getElementById("detalle-historial").innerHTML = construirTicketHTML(datos, idTurno) + listaHTML;
    } catch (e) {
        document.getElementById("detalle-historial").innerHTML = "<p class='text-danger'>Error al cargar el resumen.</p>";
    }
}

function aplicarFechaCalendario(fecha) {
    if (!cacheTurnos) return;
    if (!fecha) { renderListaHistorial(cacheTurnos.slice(0, 10)); return; }
    const filtrados = cacheTurnos.filter(t => {
        if (!t.fecha_apertura) return false;
        return t.fecha_apertura.toString().startsWith(fecha);
    });
    renderListaHistorial(filtrados);
    document.getElementById("detalle-historial").innerHTML = "";
}