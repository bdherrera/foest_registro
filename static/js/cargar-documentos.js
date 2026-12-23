// Carga cada documento sin recargar la página: solo cambian su fila y el avance, y se
// conservan los archivos ya elegidos en las demás filas. El progreso sale en una ventana
// emergente. Sin JavaScript, el formulario se envía de la forma normal.
(function () {
  "use strict";

  const lista = document.querySelector(".documentos");
  if (!lista) return;

  const CIERRE_EXITO_MS = 6000;
  const ventanaDe = new Map(); // última ventana de cada documento
  let enCurso = 0;

  const ventanas = document.createElement("div");
  ventanas.className = "subidas";
  document.body.append(ventanas);

  function crear(etiqueta, clase, texto = "") {
    const elemento = document.createElement(etiqueta);
    elemento.className = clase;
    elemento.textContent = texto;
    return elemento;
  }

  // Una ventana por documento: título, texto de estado y barra de progreso.
  function abrirVentana(titulo) {
    const ventana = crear("section", "subida");
    const estado = crear("p", "subida-estado", "Subiendo…");
    estado.setAttribute("role", "status");
    const porcentaje = crear("span", "subida-porcentaje", "0 %");
    const barra = crear("progress", "subida-barra");
    barra.max = 100;
    barra.value = 0;
    barra.setAttribute("aria-label", `Progreso de ${titulo}`);
    const cerrar = crear("button", "subida-cerrar", "×");
    cerrar.type = "button";
    cerrar.setAttribute("aria-label", "Cerrar");
    cerrar.hidden = true;
    cerrar.addEventListener("click", () => ventana.remove());
    ventana.append(crear("strong", "subida-titulo", titulo), cerrar, estado, porcentaje, barra);
    ventanas.append(ventana);

    return {
      avanzar(valor) {
        barra.value = valor;
        porcentaje.textContent = `${valor} %`;
        if (valor === 100) {
          // Ya llegó todo: falta que el servidor lo revise y lo guarde.
          barra.removeAttribute("value");
          porcentaje.textContent = "";
          estado.textContent = "Revisando el archivo…";
        }
      },
      terminar(texto, exito) {
        ventana.classList.add(exito ? "subida-exito" : "subida-error");
        estado.textContent = texto;
        porcentaje.remove();
        barra.remove();
        cerrar.hidden = false;
        if (exito) setTimeout(() => ventana.remove(), CIERRE_EXITO_MS);
      },
      cerrar: () => ventana.remove(),
    };
  }

  function mostrarError(fila, texto) {
    fila.querySelector(".documento-error")?.remove();
    if (texto) fila.append(crear("p", "documento-error", texto));
  }

  function reemplazar(id, html) {
    const plantilla = document.createElement("template");
    plantilla.innerHTML = html.trim();
    const nuevo = plantilla.content.firstElementChild;
    document.getElementById(id)?.replaceWith(nuevo);
    return nuevo;
  }

  function mensajeDeFallo(estado) {
    if (estado === 0) return "No hay conexión. Revise su internet e intente de nuevo.";
    if (estado === 413) return "Los archivos pesan demasiado. Las fotos pueden sumar hasta 50 MB.";
    // Con la sesión vencida, el servidor responde con la página de ingreso en vez de los datos.
    if (estado === 200 || estado === 403) {
      return "Su sesión venció. Recargue la página e ingrese de nuevo.";
    }
    return "No se pudo completar. Intente de nuevo en unos minutos.";
  }

  function terminar(peticion, fila, ventana) {
    const datos = peticion.response;
    const recibido = peticion.status === 200 && datos?.partes;
    if (!recibido || !datos.ok) {
      // Se conserva la fila con lo elegido, para corregir sin empezar de nuevo.
      const texto = recibido ? datos.mensaje : mensajeDeFallo(peticion.status);
      mostrarError(fila, texto);
      ventana.terminar(texto, false);
      return;
    }
    const sinFoco = document.activeElement === document.body;
    Object.entries(datos.partes).forEach(([id, html]) => reemplazar(id, html));
    if (datos.mensaje) ventana.terminar(datos.mensaje, true);
    else ventana.cerrar();
    if (sinFoco) {
      document
        .getElementById(fila.id)
        ?.querySelector("input[type=file], button, a")
        ?.focus({ preventScroll: true });
    }
  }

  lista.addEventListener("submit", (evento) => {
    const formulario = evento.target;
    const fila = formulario.closest(".documento");
    evento.preventDefault();
    evento.stopPropagation(); // envio-unico.js es para los envíos que sí cambian de página
    if (fila.getAttribute("aria-busy") === "true") return;

    const cuerpo = new FormData(formulario);
    const controles = formulario.querySelectorAll("button, input[type=file]");
    const ocupar = (ocupada) => {
      fila.setAttribute("aria-busy", String(ocupada));
      controles.forEach((c) => (c.disabled = ocupada));
      enCurso += ocupada ? 1 : -1;
    };

    mostrarError(fila, "");
    ocupar(true);
    ventanaDe.get(fila.id)?.cerrar(); // la de un intento anterior ya no aplica
    const ventana = abrirVentana(fila.querySelector("strong").textContent);
    ventanaDe.set(fila.id, ventana);
    const peticion = new XMLHttpRequest();
    peticion.open("POST", formulario.action);
    peticion.setRequestHeader("Accept", "application/json");
    peticion.responseType = "json";
    peticion.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) ventana.avanzar(Math.round((e.loaded / e.total) * 100));
    });
    peticion.addEventListener("loadend", () => {
      ocupar(false);
      terminar(peticion, fila, ventana);
    });
    peticion.send(cuerpo);
  });

  // Salir a mitad de una subida la cancela: el navegador pide confirmarlo.
  window.addEventListener("beforeunload", (evento) => {
    if (enCurso > 0) evento.preventDefault();
  });
})();
