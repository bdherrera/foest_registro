// Toma la foto 3x4 con la cámara del equipo o del celular. La imagen se recorta aquí mismo y se
// entrega al formulario de cargue de siempre: el servidor la revisa igual que un archivo elegido.
// El navegador solo da la cámara con HTTPS (o en localhost). Sin ella queda el cargue normal.
(function () {
  "use strict";

  const lista = document.querySelector(".documentos");
  const dialogo = document.getElementById("camara");
  if (!lista || !dialogo?.showModal || !window.DataTransfer) return;
  if (!navigator.mediaDevices?.getUserMedia || !HTMLFormElement.prototype.requestSubmit) return;
  document.documentElement.classList.add("con-camara");

  const PROPORCION = 3 / 4;
  const ANCHO_MAXIMO = 900;
  const FALLOS = {
    NotAllowedError:
      "El navegador no tiene permiso para usar la cámara. Actívelo en la configuración del sitio, o elija un archivo.",
    NotFoundError: "No encontramos una cámara en este equipo. Elija un archivo.",
    NotReadableError: "Otra aplicación está usando la cámara. Ciérrela e intente de nuevo, o elija un archivo.",
  };

  const video = dialogo.querySelector("video");
  const lienzo = dialogo.querySelector("canvas");
  const guia = dialogo.querySelector(".camara-guia");
  const estado = dialogo.querySelector(".camara-estado");
  const boton = (accion) => dialogo.querySelector(`[data-accion="${accion}"]`);
  let idFila = "";
  let flujo = null;
  let apertura = 0; // distingue una apertura de la siguiente si el permiso llega tarde

  // Pantallas: "espera", "vivo", "tomada" y "fallo".
  function mostrar(pantalla, texto = "") {
    const visibles = { espera: [], vivo: ["tomar"], tomada: ["usar", "repetir"], fallo: ["elegir"] };
    ["tomar", "usar", "repetir", "elegir"].forEach((accion) => {
      boton(accion).hidden = !visibles[pantalla].includes(accion);
    });
    video.hidden = pantalla === "tomada";
    lienzo.hidden = pantalla !== "tomada";
    guia.hidden = pantalla !== "vivo";
    dialogo.querySelector(".camara-marco").hidden = pantalla === "fallo";
    estado.textContent = texto;
    if (visibles[pantalla].length) boton(visibles[pantalla][0]).focus();
  }

  function apagar() {
    flujo?.getTracks().forEach((pista) => pista.stop());
    flujo = null;
    video.srcObject = null;
  }

  async function abrir(fila) {
    idFila = fila.id;
    const esta = ++apertura;
    dialogo.showModal();
    mostrar("espera", "Permita el uso de la cámara cuando el navegador se lo pida.");
    try {
      const nuevo = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: "user", width: { ideal: 1920 }, height: { ideal: 1440 } },
      });
      if (esta !== apertura || !dialogo.open) {
        nuevo.getTracks().forEach((pista) => pista.stop()); // cerró antes de dar el permiso
        return;
      }
      flujo = nuevo;
      video.srcObject = flujo;
      await video.play();
      if (esta === apertura && dialogo.open) mostrar("vivo");
    } catch (error) {
      if (esta !== apertura || !dialogo.open) return;
      apagar();
      mostrar("fallo", FALLOS[error.name] || "No se pudo abrir la cámara. Elija un archivo.");
    }
  }

  // Recorta el centro del video en 3x4: lo mismo que se ve dentro del marco.
  function tomar() {
    const { videoWidth: ancho, videoHeight: alto } = video;
    if (!ancho || !alto) return;
    const recorteAncho = Math.min(ancho, alto * PROPORCION);
    const recorteAlto = recorteAncho / PROPORCION;
    lienzo.width = Math.round(Math.min(ANCHO_MAXIMO, recorteAncho));
    lienzo.height = Math.round(lienzo.width / PROPORCION);
    lienzo
      .getContext("2d")
      .drawImage(
        video,
        (ancho - recorteAncho) / 2, (alto - recorteAlto) / 2, recorteAncho, recorteAlto,
        0, 0, lienzo.width, lienzo.height,
      );
    mostrar("tomada", "Así saldrá en el formulario.");
  }

  function usar() {
    lienzo.toBlob((imagen) => {
      const formulario = document.getElementById(idFila)?.querySelector(".documento-cargue");
      const entrada = formulario?.querySelector("input[type=file]");
      if (!imagen || !entrada) {
        estado.textContent = "No se pudo usar la foto. Tómela de nuevo.";
        return;
      }
      const archivos = new DataTransfer();
      archivos.items.add(new File([imagen], "foto-3x4.jpg", { type: "image/jpeg" }));
      entrada.files = archivos.files;
      dialogo.close();
      formulario.requestSubmit(); // sigue en cargar-documentos.js, con su ventana de progreso
    }, "image/jpeg", 0.92);
  }

  function elegir() {
    dialogo.close();
    document.getElementById(idFila)?.querySelector("input[type=file]")?.click();
  }

  lista.addEventListener("click", (evento) => {
    const pulsado = evento.target.closest("[data-tomar-foto]");
    if (pulsado) void abrir(pulsado.closest(".documento")); // abrir() muestra sus propios fallos
  });
  boton("tomar").addEventListener("click", tomar);
  boton("usar").addEventListener("click", usar);
  boton("repetir").addEventListener("click", () => mostrar("vivo"));
  boton("elegir").addEventListener("click", elegir);
  boton("cancelar").addEventListener("click", () => dialogo.close());
  dialogo.addEventListener("close", apagar); // también con Escape: la cámara nunca queda prendida
})();
