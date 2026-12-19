// Formulario GE-F041: buscador de programas del SNIES y campos que dependen de otros.
(function () {
  "use strict";

  const bloque = document.querySelector(".buscador-programa");
  if (bloque) {
    const campo = (nombre) => document.querySelector(`[name="prog-${nombre}"]`);
    const entradaIes = campo("institucion_texto");
    const entradaProg = campo("programa_texto");
    const listaIes = document.getElementById("resultados-institucion");
    const listaProg = document.getElementById("resultados-programa");
    const modalidades = ["presencial", "virtual", "distancia"];
    let institucion = bloque.dataset.institucion || "";
    let espera;

    const consultar = async (url, parametros) => {
      const respuesta = await fetch(`${url}?${new URLSearchParams(parametros)}`, {
        headers: { Accept: "application/json" },
      });
      return respuesta.ok ? (await respuesta.json()).resultados : [];
    };

    const pintar = (lista, resultados, crear, vacio) => {
      lista.replaceChildren();
      resultados.forEach((r) => {
        const item = document.createElement("li");
        const boton = document.createElement("button");
        boton.type = "button";
        const [titulo, detalle] = crear(r);
        const fuerte = document.createElement("strong");
        fuerte.textContent = titulo;
        const pequeno = document.createElement("small");
        pequeno.textContent = detalle;
        boton.append(fuerte, pequeno);
        boton.addEventListener("click", () => r.elegir());
        item.append(boton);
        lista.append(item);
      });
      if (!resultados.length) {
        const item = document.createElement("li");
        item.className = "texto-suave";
        item.textContent = vacio;
        lista.append(item);
      }
      lista.hidden = false;
    };

    const elegirPrograma = (p) => {
      institucion = p.institucion_id;
      entradaIes.value = p.institucion;
      entradaProg.value = p.programa;
      campo("programa").value = p.id;
      campo("ciudad").value = p.municipio;
      campo("snies").value = p.snies;
      if (p.nivel) campo("nivel").value = p.nivel;
      const texto = p.modalidad.toLowerCase();
      const modalidad = modalidades.find((m) => texto.startsWith(m));
      if (modalidad) campo("modalidad").value = modalidad;
      else if (texto.includes("presencial")) campo("modalidad").value = "semipresencial";
      listaProg.hidden = true;
      campo("sede").focus();
    };

    const buscarProgramas = async () => {
      const texto = entradaProg.value.trim();
      if (!institucion && texto.length < 3) {
        listaProg.hidden = true;
        return;
      }
      const resultados = await consultar(bloque.dataset.urlProgramas, { q: texto, institucion });
      resultados.forEach((p) => (p.elegir = () => elegirPrograma(p)));
      pintar(
        listaProg,
        resultados,
        (p) => [
          p.programa,
          `${institucion ? "" : p.institucion + " · "}${p.municipio} · ${p.nivel_texto} · ${p.modalidad} · SNIES ${p.snies}`,
        ],
        "Sin resultados. Si su programa no aparece, comuníquese con FOEST."
      );
    };

    const elegirInstitucion = (i) => {
      if (i.id !== institucion) {
        entradaProg.value = "";
        campo("programa").value = "";
      }
      institucion = i.id;
      entradaIes.value = i.nombre;
      listaIes.hidden = true;
      entradaProg.focus();
    };

    const buscarInstituciones = async () => {
      const texto = entradaIes.value.trim();
      if (texto.length < 2) {
        listaIes.hidden = true;
        return;
      }
      const resultados = await consultar(bloque.dataset.urlInstituciones, { q: texto });
      resultados.forEach((i) => (i.elegir = () => elegirInstitucion(i)));
      pintar(
        listaIes,
        resultados,
        (i) => [i.nombre, `${i.programas} programas activos`],
        "Sin resultados. Pruebe con otra parte del nombre o con la sigla."
      );
    };

    const conEspera = (funcion) => () => {
      clearTimeout(espera);
      espera = setTimeout(funcion, 250);
    };

    // Si escribe a mano, deja de estar ligado al catálogo.
    entradaIes.addEventListener("input", () => {
      institucion = "";
      campo("programa").value = "";
      conEspera(buscarInstituciones)();
    });
    entradaProg.addEventListener("input", () => {
      campo("programa").value = "";
      conEspera(buscarProgramas)();
    });
    entradaProg.addEventListener("focus", () => {
      if (institucion && !campo("programa").value) void buscarProgramas();
    });
    document.addEventListener("click", (evento) => {
      if (!evento.target.closest(".buscador")) listaIes.hidden = listaProg.hidden = true;
    });
    document.addEventListener("keydown", (evento) => {
      if (evento.key === "Escape") listaIes.hidden = listaProg.hidden = true;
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

  // Ayuda emergente de los beneficios: se abre al tocar, se cierra con Escape o al tocar fuera.
  const cerrarAyudas = (excepto) => {
    document.querySelectorAll(".ayuda.abierta").forEach((a) => {
      if (a === excepto) return;
      a.classList.remove("abierta");
      a.querySelector(".ayuda-boton").setAttribute("aria-expanded", "false");
    });
  };
  // La burbuja nunca se sale de la pantalla: si se pasa por un lado, se corre hacia adentro.
  const MARGEN = 8;
  const acomodar = (burbuja) => {
    burbuja.style.transform = "";
    const caja = burbuja.getBoundingClientRect();
    if (!caja.width) return;
    const ancho = document.documentElement.clientWidth;
    let corrimiento = 0;
    if (caja.right > ancho - MARGEN) corrimiento = ancho - MARGEN - caja.right;
    if (caja.left + corrimiento < MARGEN) corrimiento = MARGEN - caja.left;
    if (corrimiento) burbuja.style.transform = `translateX(${Math.round(corrimiento)}px)`;
  };
  document.querySelectorAll(".ayuda").forEach((ayuda) => {
    const boton = ayuda.querySelector(".ayuda-boton");
    const burbuja = ayuda.querySelector(".ayuda-burbuja");
    ["mouseenter", "focusin"].forEach((tipo) =>
      ayuda.addEventListener(tipo, () => requestAnimationFrame(() => acomodar(burbuja))),
    );
    boton.addEventListener("click", (evento) => {
      evento.stopPropagation();
      const abrir = !ayuda.classList.contains("abierta");
      cerrarAyudas(ayuda);
      ayuda.classList.toggle("abierta", abrir);
      boton.setAttribute("aria-expanded", String(abrir));
      // En pantallas pequeñas la burbuja puede quedar debajo del borde: se trae a la vista.
      if (abrir) {
        acomodar(burbuja);
        burbuja.scrollIntoView({ block: "nearest" });
      }
    });
  });
  document.addEventListener("click", (evento) => {
    if (!evento.target.closest(".ayuda")) cerrarAyudas();
  });
  document.addEventListener("keydown", (evento) => {
    if (evento.key === "Escape") cerrarAyudas();
  });

  // Máximo dos beneficios: al llegar a dos, las demás casillas quedan deshabilitadas.
  const contenedor = document.querySelector("[data-maximo-beneficios]");
  if (contenedor) {
    const maximo = Number(contenedor.dataset.maximoBeneficios);
    const aviso = document.getElementById("aviso-maximo");
    const radios = [...contenedor.querySelectorAll('input[type="radio"]')];
    const casillas = [...contenedor.querySelectorAll('input[type="checkbox"]')];
    const actualizar = () => {
      const elegidos =
        (radios.some((r) => r.checked && r.value !== "") ? 1 : 0) +
        casillas.filter((c) => c.checked).length;
      const lleno = elegidos >= maximo;
      const hayLinea = radios.some((r) => r.checked && r.value !== "");
      casillas.forEach((c) => {
        c.disabled = lleno && !c.checked;
        c.closest(".opcion-ayuda").classList.toggle("deshabilitada", c.disabled);
      });
      radios.forEach((r) => {
        r.disabled = lleno && !hayLinea && r.value !== "";
        r.closest(".opcion-ayuda").classList.toggle("deshabilitada", r.disabled);
      });
      if (aviso) aviso.hidden = !lleno;
    };
    contenedor.addEventListener("change", actualizar);
    actualizar();
  }

  // "Ninguno" en otros apoyos y en grupo poblacional: excluye las demás opciones, y marcar otra quita "Ninguno".
  ["otros_apoyos", "grupos_poblacionales"].forEach((nombre) => {
    const casillas = [...document.querySelectorAll(`input[name="${nombre}"]`)];
    const unicas = casillas.filter((a) => a.value === "ninguno" || a.value === "no_responde");
    if (!unicas.length) return;
    casillas.forEach((a) =>
      a.addEventListener("change", () => {
        if (!a.checked) return;
        casillas.forEach((o) => {
          if (o !== a && (unicas.includes(a) || unicas.includes(o))) o.checked = false;
        });
      })
    );
  });
})();
