# Registro de cambios

## 4.0.3

- Datos administrativos opcionales y entradas editables desde cada herramienta.
- Redes locales para ejercicios, tabla de costos por ruta y comparación de Braess sin escenarios previos.
- Formularios SUMO para la corrida y los parámetros vehiculares.
- Biblioteca local de plantillas con búsqueda, vistas y exportación individual o ZIP.
- Lectura y exportación de tablas CSV de nodos y arcos. Extracción de redes de proyectos .graph.
- Verificación de demanda, flujos y costos por ruta en asignación estática.

## 4.0.2

- Inicio y alcance con datos del software, flujo de trabajo y supuestos.
- Ventana para preparar el proyecto e importar redes y demanda OD.
- Menús simplificados y cuadro Acerca de con contacto por correo.

## 4.0.1

- Inicio compacto y navegación por pestañas.
- Casos demostrativos desde el menú Proyecto.
- Paneles con divisores ajustables y rueda del ratón reservada al desplazamiento.
- Microsimulación con SUMO en su propia pestaña, con selección de red y método.

## 4.0.0

- Áreas de teoría de grafos y transporte, inicio sin ejemplos y modos claro y oscuro.
- Constructor de grafos y escenarios con guardado nativo, matrices de incidencia, lazos y arcos paralelos.
- Wardrop UE/SO, precio de la anarquía, Braess, asignación estática, sensibilidad, cierres y corte mínimo.
- Adaptador SUMO para redes físicas, corridas reproducibles, DUA, métricas y exportación XML.
- Visualización, exportación de resultados e informes contextualizados sin `inputenc`.


## 3.1.0 — 2026-10-16

- Corregida la interpretación de ceros en matrices de adyacencia: un 0 indica ausencia de conexión, con modo seleccionable para preservar arcos de peso cero.
- Validación de simetría para matrices de redes no dirigidas.
- Rediseño de las salidas de grados, densidad y conectividad: resúmenes y tablas en vez de listados extensos.
- Conteo exacto de recorridos mediante potencias de la matriz de adyacencia y de caminos simples mediante programación dinámica (hasta 16 nodos).
- Parámetros específicos de longitud y clase de recorrido, con ejemplo de ruta cuando existe.
- Informes .tex compactos en papel carta, con tablas, sustitución numérica de densidad, modelo matemático, interpretación, diagrama coherente con las aristas calculadas y créditos en pie de página.
- Añadido caso de referencia de cuatro estaciones y pruebas de coherencia para grafos dirigidos/no dirigidos y convenios de ceros.

## 3.0.0 — 2026-10-16

- Añadidos los análisis euleriano (circuitos/caminos) y hamiltoniano (ciclos/caminos) sobre redes dirigidas y no dirigidas.
- Prueba hamiltoniana exacta para hasta 16 nodos y estado explícito «No determinado» para redes mayores.
- Panel de resultados visual con indicadores, tablas y rutas destacadas en lugar de JSON sin formato.
- Informes LaTeX en papel carta, con diseño científico, formulación matemática, gráficos TikZ y arcos de solución coloreados.
- Ampliadas las pruebas de teoría de grafos, interfaz, representación HTML y generación LaTeX.

## 2.0.0 — 2026-10-16

- Se reorganizaron 16 algoritmos y cálculos en ocho categorías temáticas.
- Se añadieron explicaciones de datos de entrada y parámetros específicos por algoritmo.
- El editor permite matrices rectangulares para asignación y tablas de dos filas para Wardrop.
- La interfaz conserva matrices y atributos importados al cambiar entre modalidades.
- Se incorporó la exportación de reportes LaTeX (.tex) por operación, con nombre solicitado al usuario, datos y resultados de la ejecución, créditos y nombres de archivo únicos.
- Se mantuvo la exportación JSON y se añadieron pruebas automáticas del generador de informes y de la interacción GUI.

## 1.0.0 — 2026-10-16

- Versión inicial del editor matricial, algoritmos de grafos, transporte y cadenas de Markov.
