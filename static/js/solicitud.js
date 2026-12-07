// Formulario GE-F041: buscador de programas del SNIES y campos que dependen de otros.
(function () {
  "use strict";

  const buscador = document.querySelector(".buscador");
  if (buscador) {
    const entrada = document.getElementById("buscar-programa");
    const lista = document.getElementById("resultados-programa");
    const campo = (nombre) => document.querySelector(`[name="prog-${nombre}"]`);
    const modalidades = { presencial: "presencial", virtual: "virtual", distancia: "distancia" };
    let espera;

    const elegir = (p) => {
      campo("programa").value = p.id;
      campo("programa_texto").value = `${p.institucion} · ${p.programa}`;
      campo("ciudad").value = p.municipio;
      campo("snies").value = p.snies;
      if (p.nivel) campo("nivel").value = p.nivel;
      const modalidad = Object.keys(modalidades).find((m) =>
        p.modalidad.toLowerCase().startsWith(m)
      );
      campo("modalidad").value = modalidad
        ? modalidades[modalidad]
        : p.modalidad.toLowerCase().includes("presencial")
          ? "semipresencial"
          : campo("modalidad").value;
      lista.hidden = true;
      entrada.value = "";
      campo("sede").focus();
    };

    const mostrar = (resultados) => {
      lista.replaceChildren();
      resultados.forEach((p) => {
        const item = document.createElement("li");
        const boton = document.createElement("button");
        boton.type = "button";
        const titulo = document.createElement("strong");
        titulo.textContent = p.programa;
        const detalle = document.createElement("small");
        detalle.textContent = `${p.institucion} · ${p.municipio} · ${p.nivel_texto} · ${p.modalidad} · SNIES ${p.snies}`;
        boton.append(titulo, detalle);
        boton.addEventListener("click", () => elegir(p));
        item.append(boton);
        lista.append(item);
      });
      if (!resultados.length) {
        const item = document.createElement("li");
        item.className = "texto-suave";
        item.textContent = "Sin resultados. Escriba la institución y el programa en el campo de abajo.";
        lista.append(item);
      }
      lista.hidden = false;
    };

    entrada.addEventListener("input", () => {
      clearTimeout(espera);
      const texto = entrada.value.trim();
      if (texto.length < 3) {
        lista.hidden = true;
        return;
      }
      espera = setTimeout(async () => {
        const url = `${buscador.dataset.url}?q=${encodeURIComponent(texto)}`;
        const respuesta = await fetch(url, { headers: { Accept: "application/json" } });
        if (respuesta.ok) mostrar((await respuesta.json()).resultados);
      }, 300);
    });

    // Si escribe el programa a mano, deja de estar ligado al del catálogo.
    campo("programa_texto").addEventListener("input", () => {
      campo("programa").value = "";
    });
  }

  // Empresa, sector y cargo solo si trabaja.
  const trabaja = document.querySelector('[name="trabaja"]');
  if (trabaja) {
    const ids = ["campo-sector", "campo-empresa", "campo-cargo"];
    const actualizar = () => {
      ids.forEach((id) => {
        const bloque = document.getElementById(id);
        if (bloque) bloque.hidden = trabaja.value !== "si";
      });
    };
    trabaja.addEventListener("change", actualizar);
    actualizar();
  }
})();
