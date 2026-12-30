// Apartados solo se consulta al desplegar la sección de Reportes.
const iniciarApartados = (() => {
    const el = id => document.getElementById('ap-' + id);
    const panel = el('panel'), selector = el('selector'), dialogo = el('dialogo');
    const moneda = new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN' });
    const pesos = valor => moneda.format(valor);
    const fechaCorta = valor => valor.split('-').reverse().join('/');
    const meses = ['Todos', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
        'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];
    let lista = [], hoy, fecha, filtro = 'dia', todos = false, solicitud = 0;
    let guardar, enviando = false;
    const actual = () => lista.find(a => a.id === Number(selector.value));

    async function api(ruta, metodo = 'GET', datos, operacion) {
        const headers = {};
        if (datos) headers['Content-Type'] = 'application/json';
        if (operacion) headers['Idempotency-Key'] = claveIdempotente(operacion);
        let respuesta;
        try {
            respuesta = await fetch(API_URL + '/apartados' + ruta, {
                method: metodo, headers, body: JSON.stringify(datos)
            });
        } catch {
            if (!rolDelToken()) dialogo.close();
            throw new Error('Sin conexión. Reintenta la misma operación.');
        }
        const json = await respuesta.json();
        if (!respuesta.ok) {
            if (operacion && respuesta.status < 500) liberarClaveIdempotente(operacion);
            if (respuesta.status === 429) throw new Error('Demasiados intentos. Espera un minuto y vuelve a intentarlo.');
            throw new Error(typeof json.detail === 'string' ? json.detail : 'Revisa los datos e intenta de nuevo.');
        }
        if (operacion) liberarClaveIdempotente(operacion);
        return json;
    }

    async function cargar(id = Number(selector.value)) {
        const turno = ++solicitud;
        el('contenido').hidden = true;
        el('estado').textContent = 'Cargando apartados…';
        selector.disabled = el('crear').disabled = true;
        try {
            const datos = await api('');
            if (turno !== solicitud) return;
            lista = datos.apartados;
            hoy = datos.hoy;
            selector.replaceChildren(...lista.map(a => new Option(a.nombre, a.id)));
            if (lista.some(a => a.id === id)) selector.value = id;
            el('crear').disabled = false;
            selector.disabled = !lista.length;
            if (lista.length) cambiarApartado();
            else el('estado').textContent = 'Crea un apartado para comenzar.';
        } catch (error) {
            if (turno === solicitud) el('estado').textContent = error.message;
        }
    }

    function ultimoDia() {
        const cierre = actual().fecha_cierre;
        return cierre && cierre < hoy ? cierre : hoy;
    }

    function cambiarApartado() {
        el('contenido').hidden = true;
        filtro = 'dia';
        todos = false;
        fecha = ultimoDia();
        reporte();
    }

    function controles() {
        const inicio = actual().fecha_inicio;
        el('filtros').querySelectorAll('button').forEach(b => {
            const activo = filtro === b.dataset.filtro;
            b.classList.toggle('active', activo);
            b.setAttribute('aria-pressed', String(activo));
        });
        const mensual = filtro === 'mes';
        el('dia').hidden = mensual;
        el('mes').hidden = el('anio').hidden = !mensual;
        el('dia').min = inicio;
        el('dia').max = ultimoDia();
        el('dia').value = fecha;
        if (!mensual) return;
        const anio = fecha.slice(0, 4);
        el('anio').replaceChildren();
        for (let n = Number(ultimoDia().slice(0, 4)); n >= Number(inicio.slice(0, 4)); n--) {
            el('anio').add(new Option(n, n));
        }
        el('anio').value = anio;
        el('mes').replaceChildren(new Option('Todos', 'todos'));
        for (let n = 1; n <= 12; n++) {
            const mes = anio + '-' + String(n).padStart(2, '0');
            if (mes >= inicio.slice(0, 7) && mes <= ultimoDia().slice(0, 7)) {
                el('mes').add(new Option(meses[n], mes));
            }
        }
        el('mes').value = todos ? 'todos' : fecha.slice(0, 7);
    }

    function nombrePeriodo(bloque) {
        const mes = meses[Number(bloque.desde.slice(5, 7))];
        if (todos) return mes;
        const dia = bloque.desde.slice(8);
        if (filtro === 'semana') {
            const dias = ['Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado'];
            return dias[new Date(bloque.desde).getUTCDay()] + ' ' + dia;
        }
        const rango = bloque.desde === bloque.hasta ? dia : dia + '–' + bloque.hasta.slice(8);
        return rango + ' ' + mes.slice(0, 3).toLowerCase();
    }

    function tabla(r) {
        const importes = x => `<td data-titulo="Vendido">${pesos(x.vendido)}</td>
            <td data-titulo="Invertido">${pesos(x.invertido)}</td>
            <td data-titulo="Neto" class="${x.diferencia < 0 ? 'ap-negativo' : ''}">${pesos(x.diferencia)}</td>`;
        const fila = (nombre, x, clase = '') => `<tr class="${clase}"><th scope="row">${esc(nombre)}</th>${importes(x)}</tr>`;
        const productos = bloque => bloque.productos.map(p => fila(p.producto, p)).join('');
        const titulo = r.desde === r.hasta ? fechaCorta(r.desde) : fechaCorta(r.desde) + ' – ' + fechaCorta(r.hasta);
        const total = todos ? 'Total anual' : filtro === 'mes' ? 'Total mensual' : filtro === 'semana' ? 'Total semanal' : 'Total';
        const cuerpo = r.desglose.map((bloque, i) => {
            if (filtro === 'dia') return `<tbody>${productos(bloque)}</tbody>`;
            return `<tbody><tr class="ap-periodo">
                <th scope="row"><button type="button" aria-expanded="false" aria-controls="ap-detalle-${i}">
                    ${esc(nombrePeriodo(bloque))}
                </button></th>${importes(bloque.total)}</tr></tbody>
                <tbody id="ap-detalle-${i}" hidden>${productos(bloque)}${fila('Total', bloque.total, 'ap-subtotal')}</tbody>`;
        }).join('');
        return `<table><caption>${esc(titulo)}</caption>
            <thead><tr><th>Producto</th><th>Vendido</th><th>Invertido</th><th>Neto</th></tr></thead>
            ${cuerpo}<tfoot>${fila(total, r.total)}</tfoot></table>`;
    }

    el('tablas').onclick = e => {
        const fila = e.target.closest('.ap-periodo');
        if (!fila) return;
        const boton = fila.querySelector('button');
        const detalle = document.getElementById(boton.getAttribute('aria-controls'));
        const abrir = detalle.hidden;
        detalle.hidden = !abrir;
        boton.setAttribute('aria-expanded', String(abrir));
        fila.cells[0].colSpan = abrir ? 4 : 1;
        fila.querySelectorAll('td').forEach(td => { td.hidden = abrir; });
    };

    async function reporte() {
        const turno = ++solicitud;
        const apartado = actual();
        controles();
        el('estado').textContent = 'Cargando reporte…';
        el('tablas').replaceChildren();
        el('anterior').disabled = el('siguiente').disabled = true;
        el('saldo').textContent = '…';
        el('costos').hidden = true;
        try {
            const params = new URLSearchParams({ filtro, fecha, todos });
            const r = await api(`/${apartado.id}/reporte?${params}`);
            if (turno !== solicitud) return;
            hoy = r.hoy;
            el('estado').textContent = '';
            el('saldo').textContent = pesos(r.saldo);
            el('rango').textContent = `Acumulado del ${fechaCorta(apartado.fecha_inicio)} al ${fechaCorta(r.ultimo_dia)}`;
            el('costos').hidden = !r.sin_costo;
            el('costos').textContent = `Entradas sin costo en el acumulado: ${r.sin_costo}. En este periodo: ${r.sin_costo_periodo}. Falta descontar su importe.`;
            for (const lado of ['anterior', 'siguiente']) {
                el(lado).disabled = !r[lado];
                el(lado).onclick = () => { fecha = r[lado]; reporte(); };
            }
            el('tablas').innerHTML = r.desglose.some(b => b.productos.length) ? tabla(r)
                : '<p class="text-secondary mt-3">En Productos, asigna los artículos que se venden o se compran.</p>';
            el('contenido').hidden = false;
        } catch (error) {
            if (turno === solicitud) el('estado').textContent = error.message;
        }
    }

    selector.onchange = cambiarApartado;
    el('filtros').onclick = e => {
        if (!e.target.dataset.filtro) return;
        filtro = e.target.dataset.filtro;
        todos = false;
        reporte();
    };
    el('dia').onchange = e => {
        if (!e.target.value || !e.target.reportValidity()) return;
        fecha = e.target.value;
        reporte();
    };
    el('mes').onchange = el('anio').onchange = () => {
        todos = el('mes').value === 'todos';
        const mes = todos ? '01' : el('mes').value.slice(5);
        fecha = el('anio').value + '-' + mes + '-01';
        if (fecha < actual().fecha_inicio) fecha = actual().fecha_inicio;
        if (fecha > ultimoDia()) fecha = ultimoDia();
        reporte();
    };

    function abrir(titulo, html, accion, eliminar = false) {
        guardar = accion;
        el('titulo').textContent = titulo;
        el('campos').innerHTML = html;
        if (el('cierre')) {
            el('inicio').oninput = () => { el('cierre').min = el('inicio').value; };
            el('inicio').oninput();
        }
        el('error').textContent = '';
        el('guardar').textContent = eliminar ? 'Eliminar apartado' : 'Guardar';
        el('guardar').classList.toggle('btn-danger', eliminar);
        el('guardar').classList.toggle('btn-success', !eliminar);
        dialogo.classList.toggle('ap-catalogo', titulo === 'Productos');
        dialogo.showModal();
    }

    dialogo.onclose = () => { if (el('clave')) el('clave').value = ''; };
    el('cancelar').onclick = () => dialogo.close();
    dialogo.oncancel = e => { if (enviando) e.preventDefault(); };
    el('form').onkeydown = e => {
        if (e.key === 'Enter' && e.target.type === 'search') e.preventDefault();
    };
    el('form').onsubmit = async e => {
        e.preventDefault();
        if (enviando) return;
        enviando = el('guardar').disabled = el('cancelar').disabled = true;
        el('campos').inert = true;
        try {
            const nuevo = await guardar();
            dialogo.close();
            if (nuevo) cargar(nuevo);
            else reporte();
        } catch (error) {
            el('error').textContent = error.message;
        } finally {
            enviando = el('guardar').disabled = el('cancelar').disabled = false;
            el('campos').inert = false;
        }
    };

    const camposApartado = (a = {}) => `
        <label>Nombre<input class="form-control" id="ap-nombre" required maxlength="100" placeholder="Ej. Cigarros y Time" value="${esc(a.nombre)}"></label>
        <label>Fecha de inicio<input class="form-control" type="date" id="ap-inicio" min="1000-01-01" max="${hoy}" value="${esc(a.fecha_inicio || hoy)}" required></label>
        <label>Fecha de cierre (opcional)<input class="form-control" type="date" id="ap-cierre" value="${esc(a.fecha_cierre)}"></label>
        <label>Saldo inicial ($)<input class="form-control" id="ap-inicial" type="number" step="0.01" value="${esc(a.saldo_inicial ?? 0)}" required></label>`;
    const datosApartado = () => ({
        nombre: el('nombre').value.trim(), fecha_inicio: el('inicio').value,
        fecha_cierre: el('cierre').value || null, saldo_inicial: el('inicial').value
    });
    el('crear').onclick = () => abrir('Crear apartado', camposApartado(), async () => {
        return (await api('', 'POST', datosApartado(), 'apartado_' + duenoResurtido())).id;
    });

    function confirmarCambio(eliminar) {
        const a = actual();
        const accion = eliminar ? 'Eliminar' : 'Editar';
        const campos = eliminar ? `
            <p>¿Eliminar <strong>${esc(a.nombre)}</strong>?</p>
            <p class="alert alert-danger">Se borrarán sus ajustes y se liberarán sus productos. Esta acción es irreversible.</p>
            <p class="small">Se conservan el catálogo, las ventas y las entradas de mercancía.</p>`
            : camposApartado(a) + `<p class="small text-secondary mt-2">El saldo se recalculará desde la fecha elegida. Los ajustes anteriores se conservarán, pero quedarán fuera del cálculo.</p>`;
        abrir(accion + ' apartado', campos + `
            <label>Contraseña del superadmin
                <input class="form-control" type="password" id="ap-clave" autocomplete="off" required>
            </label>`, async () => {
            const cuerpo = { password_superadmin: el('clave').value };
            el('clave').value = '';
            if (!eliminar) cuerpo.datos = datosApartado();
            await api(`/${a.id}`, eliminar ? 'DELETE' : 'PUT', cuerpo,
                `apartado_${accion}_${duenoResurtido()}_${a.id}`);
            return a.id;
        }, eliminar);
    }
    el('editar').onclick = () => confirmarCambio(false);
    el('eliminar').onclick = () => confirmarCambio(true);

    el('ajustar').onclick = async () => {
        const id = actual().id, ruta = `/${id}/ajustes`;
        abrir('Retiro o ajuste', `
            <label>Tipo<select id="ap-tipo" class="form-select">
                <option value="resta">Restar · retiro</option><option value="suma">Sumar · ingreso</option>
            </select></label>
            <label>Monto ($)<input class="form-control" type="number" min="0.01" step="0.01" required id="ap-monto"></label>
            <label>Nota (opcional)<input class="form-control" id="ap-nota" maxlength="200"></label>
            <p class="small text-secondary mt-2">Solo modifica este apartado. Los fiados y sus abonos se ajustan aquí a mano.</p>
            <h6>Historial de ajustes</h6><div id="ap-historial">Cargando…</div>`,
            async () => {
                const datos = { tipo: el('tipo').value, monto: el('monto').value, nota: el('nota').value.trim() };
                await api(ruta, 'POST', datos, `ajuste_${duenoResurtido()}_${id}`);
            });
        const historial = el('historial');
        try {
            const ajustes = await api(ruta);
            historial.innerHTML = ajustes.map(a => `<div class="border-bottom py-2 small">
                <strong>${a.tipo === 'suma' ? '+' : '−'}${pesos(a.monto)}</strong> ·
                ${esc(fechaCorta(a.fecha.slice(0, 10)))} ${esc(a.fecha.slice(11, 16))}
                <div>${esc(a.nota)}</div></div>`).join('') || 'Sin ajustes.';
        } catch (error) { historial.textContent = error.message; }
    };

    el('productos').onclick = async () => {
        const ruta = `/${actual().id}/productos`;
        const turno = solicitud;
        el('productos').disabled = true;
        try {
            const catalogo = await api(ruta);
            if (turno !== solicitud || !panel.open) return;
            const productos = catalogo.map(p => ({
                ...p, grupo: p.grupo || '', papeles: new Set(p.papel ? p.papel.split(',') : [])
            }));
            const listas = ['venta', 'compra'];
            const grupos = [...new Set(productos.map(p => p.grupo).filter(Boolean))];
            let creando = null;
            abrir('Productos', `
                <p class="small text-secondary">El mismo producto puede estar en ambas listas con un solo grupo.
                Los cambios recalculan el apartado desde su fecha de inicio.</p>
                <div id="ap-nuevo-grupo" class="mb-2" hidden>
                    <label for="ap-nombre-grupo" id="ap-etiqueta-grupo"></label>
                    <div class="d-flex gap-1">
                        <input id="ap-nombre-grupo" class="form-control" maxlength="80" placeholder="Nombre del grupo">
                        <button type="button" class="btn btn-success" id="ap-agregar-grupo">Crear</button>
                        <button type="button" class="btn btn-light" id="ap-omitir-grupo">Cancelar</button>
                    </div>
                </div>
                <div class="ap-listas">${listas.map(papel => `<section>
                    <label class="fw-semibold">${papel === 'venta' ? 'Se venden' : 'Se compran'}
                    <input class="form-control my-1" type="search" id="ap-buscar-${papel}" placeholder="Nombre o código"></label>
                    <div class="ap-lista" id="ap-lista-${papel}"></div>
                </section>`).join('')}</div>`, async () => {
                const filas = productos.filter(p => p.papeles.size).map(p => ({
                    id_producto: p.id_producto, grupo: p.grupo.trim(), papeles: [...p.papeles]
                }));
                const falta = productos.find(p => p.papeles.size && !p.grupo.trim());
                if (falta) throw new Error('Selecciona el grupo de ' + falta.nombre_producto);
                await api(ruta, 'PUT', filas);
            });
            const porId = new Map(productos.map(p => [p.id_producto, p]));
            const nombreGrupo = el('nombre-grupo');
            function opciones() {
                return '<option value="" disabled>Selecciona un grupo</option>'
                    + grupos.map(g => `<option value="${esc(g)}">${esc(g)}</option>`).join('')
                    + '<option value="" data-crear>＋ Crear nuevo grupo</option>';
            }
            function actualizarGrupos(contenedor = el('campos')) {
                const html = opciones();
                contenedor.querySelectorAll('.ap-producto select').forEach(campo => {
                    campo.innerHTML = html;
                    campo.value = porId.get(Number(campo.closest('.ap-producto').dataset.id)).grupo;
                });
            }
            function cerrarGrupo() {
                nombreGrupo.setCustomValidity('');
                el('nuevo-grupo').hidden = true;
                el('guardar').disabled = false;
                el('campos').querySelector('.ap-listas').inert = false;
                creando.focus();
                creando = null;
            }
            el('omitir-grupo').onclick = cerrarGrupo;
            el('agregar-grupo').onclick = () => {
                const nombre = nombreGrupo.value.trim();
                if (!nombre) {
                    nombreGrupo.setCustomValidity('Escribe el nombre del grupo');
                    nombreGrupo.reportValidity();
                    return;
                }
                const existente = grupos.find(g => g.localeCompare(nombre, 'es', { sensitivity: 'accent' }) === 0);
                if (!existente) grupos.push(nombre);
                porId.get(Number(creando.closest('.ap-producto').dataset.id)).grupo = existente || nombre;
                actualizarGrupos();
                cerrarGrupo();
            };
            nombreGrupo.oninput = () => nombreGrupo.setCustomValidity('');
            nombreGrupo.onkeydown = e => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    el('agregar-grupo').click();
                }
            };
            dialogo.addEventListener('close', () => { el('guardar').disabled = false; }, { once: true });
            for (const papel of listas) {
                const lista = el('lista-' + papel), buscar = el('buscar-' + papel);
                const orden = [...productos].sort((a, b) => b.papeles.has(papel) - a.papeles.has(papel));
                function dibujar(limite = 50) {
                    const q = buscar.value.trim().toLowerCase();
                    const filtrados = orden.filter(p => p.nombre_producto.toLowerCase().includes(q)
                        || (p.codigo_barras || '').includes(q));
                    lista.innerHTML = filtrados.slice(0, limite).map(p => {
                        const marcado = p.papeles.has(papel);
                        return `<div class="ap-producto" data-id="${p.id_producto}">
                            <label><input type="checkbox" ${marcado ? 'checked' : ''}> ${esc(p.nombre_producto)}
                                <small class="text-secondary">${esc(p.codigo_barras)}</small></label>
                            <select class="form-select" aria-label="Grupo de ${esc(p.nombre_producto)}"
                                ${marcado ? '' : 'hidden'}></select>
                        </div>`;
                    }).join('') || '<p class="small text-secondary">Sin productos disponibles.</p>';
                    actualizarGrupos(lista);
                    if (filtrados.length > limite) {
                        const mas = document.createElement('button');
                        mas.type = 'button';
                        mas.className = 'btn btn-link w-100';
                        mas.textContent = 'Ver más productos';
                        mas.onclick = () => dibujar(limite + 50);
                        lista.append(mas);
                    }
                }
                buscar.oninput = () => dibujar();
                lista.onchange = e => {
                    const fila = e.target.closest('.ap-producto');
                    const p = porId.get(Number(fila.dataset.id));
                    if (e.target.type === 'checkbox') {
                        if (e.target.checked) p.papeles.add(papel);
                        else p.papeles.delete(papel);
                        fila.querySelector('select').hidden = !e.target.checked;
                    } else if (e.target.selectedOptions[0].hasAttribute('data-crear')) {
                        creando = e.target;
                        creando.value = p.grupo;
                        el('etiqueta-grupo').textContent = 'Nuevo grupo para ' + p.nombre_producto;
                        el('nuevo-grupo').hidden = false;
                        el('guardar').disabled = true;
                        el('campos').querySelector('.ap-listas').inert = true;
                        nombreGrupo.value = '';
                        nombreGrupo.setCustomValidity('');
                        nombreGrupo.focus();
                    } else {
                        p.grupo = e.target.value;
                        const otra = papel === 'venta' ? 'compra' : 'venta';
                        const campo = el('lista-' + otra).querySelector(`[data-id="${p.id_producto}"] select`);
                        if (campo) campo.value = p.grupo;
                    }
                };
                dibujar();
            }
        } catch (error) { mostrarError(error.message); }
        finally { el('productos').disabled = false; }
    };

    panel.ontoggle = () => { if (panel.open) cargar(); };
    return () => {
        panel.hidden = !['dueno', 'superadmin'].includes(rolDelToken());
        if (!panel.hidden && panel.open) cargar();
    };
})();
