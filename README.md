# Alquilervs

Buscador personal de alquileres en Monte Grande (uso personal, no comercial).

- **Avisos**: un robot (GitHub Actions, `scripts/robot.py`) revisa 3 veces por día las webs de las inmobiliarias de `fuentes.json` y guarda sus alquileres en `data/avisos.json`. Lee despacio (un pedido cada 1,5 s) y solo guarda título, precio, datos básicos y el link al aviso original.
- **Dueño directo**: accesos directos a búsquedas armadas en ZonaProp, Argenprop, MercadoLibre y Facebook (esos portales no se leen con el robot).
- **Mi lista**: avisos guardados con estado y notas, guardados en el celu.

App: https://klasito7.github.io/Alquilervs/

Para correr el robot a mano: pestaña **Actions** → *Robot de alquileres* → **Run workflow**.
