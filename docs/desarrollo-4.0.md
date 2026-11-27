# Desarrollo de GraphNet Transport 4.0

La base es el commit `597938d` de la versión 3.1.0. La interfaz usa PySide6. El motor existente utiliza NumPy, SciPy y NetworkX, y ya ofrece caminos mínimos, árboles, flujos, Euler, Hamilton, conteo, Markov, optimización combinatoria, análisis intermodal y Wardrop afín para rutas independientes. La versión 3.1.0 intercambia CSV y GraphML y exporta JSON y LaTeX. No define un formato nativo de proyecto.

## Orden de implementación

| Bloque | Implementación | Caso de verificación |
|---|---|---|
| Proyecto y constructor | Modelo NetworkX con identificadores estables, matrices, edición de arcos y guardado `.graph` con esquema versionado | Recuperación de nombres, lazos, arcos paralelos y atributos GraphML |
| Asignación estática | Carga todo o nada, incremental, MSA y Frank–Wolfe, con UE y SO sobre una red común | Conservación por OD, déficit de conectividad y caso clásico de Braess |
| Ejercicios y comparación | Rutas explícitas, arcos compartidos, precio de la anarquía, escenarios y sensibilidad | Rutas usadas y no usadas, costos marginales y detección con tolerancia |
| Escritorio y exportación | Inicio sin ejemplos, áreas de grafos y transporte, gráficos y resultados, CSV, GraphML, LaTeX y proyecto | Entrada y cálculo de extremo a extremo mediante Qt |
| SUMO | Adaptador externo con red física, viajes, procesos cancelables y lectura de indicadores | Conversión, corrida sin interfaz y asignación iterativa con la versión instalada |

La asignación estática usa funciones separables sobre cada arco. El grafo matemático y la red física se enlazan por identificadores. Los costos generalizados se expresan mediante minutos equivalentes y un valor del tiempo en unidades monetarias por hora. Las capacidades de la BPR son parámetros de congestión. Los límites físicos de flujo se estudian con las herramientas de flujo máximo.
