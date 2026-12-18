// Evita el doble envío: al mandar un formulario POST, su botón queda deshabilitado.
// Si la respuesta es una descarga (la página no cambia), el botón se reactiva a los 8 s.
(function () {
  "use strict";

  document.addEventListener("submit", (evento) => {
    const formulario = evento.target;
    if (!(formulario instanceof HTMLFormElement)) return;
    if ((formulario.getAttribute("method") || "get").toLowerCase() !== "post") return;
    if (formulario.dataset.enviando === "1") {
      evento.preventDefault();
      return;
    }
    formulario.dataset.enviando = "1";
    const botones = formulario.querySelectorAll('button[type="submit"], button:not([type]), input[type="submit"]');
    // Se deshabilitan después de que el navegador toma el botón pulsado (name/value).
    setTimeout(() => botones.forEach((b) => (b.disabled = true)), 0);
    setTimeout(() => {
      delete formulario.dataset.enviando;
      botones.forEach((b) => (b.disabled = false));
    }, 8000);
  });

  // Al volver con el botón Atrás, la página puede venir de la caché con los botones apagados.
  window.addEventListener("pageshow", (evento) => {
    if (!evento.persisted) return;
    document.querySelectorAll("form[data-enviando]").forEach((f) => {
      delete f.dataset.enviando;
      f.querySelectorAll("button, input[type=submit]").forEach((b) => (b.disabled = false));
    });
  });
})();
