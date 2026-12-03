# Fuente de los polígonos del mapa

El CSV de ACERA no trae coordenadas, solo la región. `plantilla/regiones.json` guarda los
límites de las 16 regiones, simplificados, para dibujar el mapa y ubicar cada proyecto de forma
referencial dentro de su región.

- **Fuente:** Natural Earth, capa «Admin 1 – States, Provinces» a escala 1:10m (versión 5.1.1).
  Contiene las 16 regiones actuales, incluida Ñuble (creada en 2018). Se filtró por
  `iso_3166_2` (CL-AP … CL-MA); los nombres cortos salen de `REGION_POR_ISO` en
  `tools/simplificar_regiones.py`.
- **URL exacta:** `https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson`
  (40.726.851 bytes). El mismo contenido se comprobó contra el shapefile oficial
  `https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip`:
  mismas 16 features y mismo número de puntos por región.
- **Fecha de descarga:** 2026-11-30 (una descarga de cada archivo, a mano con `curl`, fuera del repositorio).
- **Licencia:** dominio público. Términos de uso (https://www.naturalearthdata.com/about/terms-of-use/):
  «All versions of Natural Earth raster + vector map data found on this website are in the public
  domain. You may use the maps in any manner, including modifying the content and design,
  electronic dissemination, and offset printing […] No permission is needed to use Natural Earth.
  Crediting the authors is unnecessary.»
- **Atribución:** no es obligatoria; el pie de la página dice «Límites regionales: Natural Earth
  (dominio público), simplificados».

## Qué se dibuja

Chile continental y los archipiélagos de Los Lagos, Aysén y Magallanes tal como los trae la
fuente (incluye la parte chilena de Tierra del Fuego). Se descartan las partes enteramente al
oeste de 76° O: Isla de Pascua, Juan Fernández y Desventuradas, todas de Valparaíso. La fuente
no trae el territorio antártico. La página lo declara bajo el mapa. Los proyectos de Valparaíso
y Magallanes se ubican dentro de la parte dibujada.

## Cómo regenerar `plantilla/regiones.json`

Desde la raíz del repo (la descarga va a una carpeta temporal fuera de él):

```
DESCARGA="$(mktemp -d)"
curl -A "ACERA-Dashboard/1.0 (investigación de mercado BESS)" \
  -o "$DESCARGA/ne_10m_admin_1_states_provinces.geojson" \
  https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_1_states_provinces.geojson
python3 tools/simplificar_regiones.py \
  --entrada "$DESCARGA/ne_10m_admin_1_states_provinces.geojson" \
  --salida plantilla/regiones.json
```

La URL apunta a `master`; el contenido que se usó era el de la versión 5.1.1 (2026-11-30). Para
reproducirlo exactamente conviene fijar el tag de esa versión en la URL una vez comprobado que
existe.

El script solo usa la biblioteca estándar y no accede a la red. Parámetros por defecto
(`--lon-min -76 --alto 1000 --tolerancia 0.5 --area-minima 2.0`): proyección equirectangular
con corrección cos(latitud media), alto del dibujo de 1000 unidades, Douglas-Peucker de 0,5
unidades, partes y huecos de menos de 2 unidades² descartados (siempre se conserva la parte
mayor de cada región), coordenadas a 1 decimal. Resultado: 3.894 puntos, 93 KB. La salida es
determinista.

Limitación: cada región se simplifica por separado, así que en los límites compartidos puede
quedar una rendija de décimas de unidad (invisible con el trazo del borde).
