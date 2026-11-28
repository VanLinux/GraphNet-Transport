# GraphNet Transport 4.0.3

Abre la herramienta que necesites. El estudio puede mantenerse temporalmente como **Proyecto sin título**. **Proyecto → Datos del proyecto** permite identificar al analista y preparar la red o las demandas cuando haga falta. **Guardar como** conserva redes, escenarios, borradores y resultados compatibles en un proyecto `.graph`.

## Captura y cálculo

- **Teoría de grafos → Constructor.** Define los nodos y captura la matriz o importa una red. Usa Nodos y Arcos para editar etiquetas, atributos y conexiones. Los identificadores mantienen la relación entre las tablas, la red y la demanda. Usa **Algoritmos → Matrices y archivos** para llevar la red al cálculo correspondiente.
- **Transporte y tránsito.** En Wardrop o PoA puedes elegir **Rutas paralelas**, definir la demanda y escribir una función por ruta. Para redes generales, **Editar red del ejercicio** abre el constructor contextual y conserva el grafo activo. La lista o matriz OD admite pegado desde hojas de cálculo. Los flujos de las rutas que comparten arcos se agregan antes de evaluar las funciones de congestión.
- **Braess.** Edita la red original o elige un escenario guardado. Copia la original a la modificada y edita los arcos que deseas evaluar. La demanda se aplica a ambas redes. El cociente de Braess requiere UE convergentes y costo base positivo. La detección de la paradoja exige agregar arcos conservando los costos de los arcos originales. Con el caso clásico y 4000 veh/h, el UE sube de 65 a 80 min. El SO pasa de 65 a 64.6875 min.
- **Microsimulación.** Selecciona una red dirigida y revisa longitud, velocidad, carriles y coordenadas. El formulario distingue la demanda temporal en segundos de la tasa vehicular en veh/h o veh/min. **Vehículos, conexiones y JSON** contiene las tablas y la configuración avanzada compatible. Los valores estimados por el adaptador aparecen como supuestos en los resultados. SUMO requiere los ejecutables correspondientes para cada método. Una asignación dinámica iterativa no garantiza por sí sola el equilibrio.

Para interpretar Wardrop, considera la brecha de convergencia. Para UE se compara el costo de las rutas utilizadas con el menor costo de su par OD. Para SO la comparación usa costos marginales. El precio de la anarquía solo se presenta cuando ambos resultados convergen y el costo SO es positivo. La cota 4/3 corresponde al modelo no atómico con costos afines no decrecientes bajo sus hipótesis.

## Plantillas y formatos

Abre **Plantillas** en la barra principal o desde **Ayuda → Plantillas de archivos**. El panel izquierdo permite filtrar por nombre, categoría o extensión. El derecho muestra la descripción, el contenido original y las vistas tabulares o gráficas disponibles. **Copiar contenido** preserva los delimitadores. **Usar plantilla** dirige los datos al módulo correspondiente. **Descargar todas** crea un ZIP con este catálogo y una referencia detallada de los campos.

| Área | Plantillas CSV | Plantillas .graph / GraphML |
| --- | --- | --- |
| Teoría de grafos | Adyacencia, incidencia, pesos, tabla de nodos, tabla de arcos, Markov, caminos mínimos y asignación de agentes a tareas | Grafo dirigido, grafo no dirigido, multigrafo y red de intercambio intermodal (GraphML) |
| Transporte y tránsito | Lista OD, matriz OD, Wardrop UE y Wardrop SO | Red con costos de transporte, Braess, precio de la anarquía y asignación de tránsito |
| Microsimulación | Demanda vehicular temporal | Red vial para SUMO, proyecto de microsimulación y configuración de asignación dinámica |

Los CSV de ejemplo usan UTF-8, comas y punto decimal. En matrices de adyacencia el cero indica ausencia. En matrices de pesos una celda vacía indica ausencia y cero es un peso válido. La incidencia utiliza −1 y +1 para arcos dirigidos, dos +1 para aristas no dirigidas, y 2 para un lazo. La tabla de arcos distingue conexiones paralelas mediante identificadores únicos. Para usar un archivo externo de arcos, carga primero los nodos correspondientes.

**Archivo → Abrir** recupera un proyecto completo. **Archivo → Importar red** extrae únicamente su grafo activo o el contenido de un GraphML. El esquema nativo anterior sigue siendo válido. Los formularios migran las dos filas afines de Wardrop y los parámetros JSON guardados por la versión 4.0.2. El formato `.graph` conserva datos que no se representan en los formatos CSV y GraphML de intercambio.
