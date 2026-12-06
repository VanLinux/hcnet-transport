# Carriles compartidos en intersecciones semaforizadas

## Captura y lectura de resultados

En **Movimientos**, registra el origen, el destino, los carriles permitidos, la fase y el aforo de cada giro. El aviso aparece cuando dos o más movimientos habilitados usan el mismo carril físico. Abre **Configurar carriles compartidos**, elige el ramal y selecciona un movimiento.

| Método | Captura e interpretación |
| --- | --- |
| Automático (equilibrado) | Reparte el giro entre los carriles permitidos para reducir la saturación máxima. Es una estimación para analizar la situación de referencia. |
| Uniforme | Asigna la misma proporción a cada carril permitido. |
| Manual (aforo por carril) | Captura porcentajes que sumen 100 % o volúmenes que sumen el aforo del movimiento. Indica si son observaciones o una distribución teórica. |

La vista previa indica fase, tipo de giro, demanda total por carril y, al calcularse, capacidad y saturación. Confirma el reparto con **Aplicar** o descártalo con **Cancelar**. Si un par O–D está registrado varias veces, corrige la captura repetida o confirma en cada grupo que los aforos son aportaciones independientes. Si cambia el aforo total tras una captura en veh/h, revisa el reparto antes de calcular. Si cambia la geometría, verifica que las proporciones manuales sigan referidas a carriles permitidos.

En **Resultados**, la tabla por carril muestra demanda observada y ajustada, capacidad, saturación y tipo de estimación. En **Comparación**, el nivel de movimientos incluye capacidad atribuida, demora y P95 atribuido cuando la estimación es aplicable. El informe LaTeX integra la matriz, su procedencia y los indicadores con sus hipótesis. Los proyectos antiguos se abren con reparto automático y el esquema se actualiza al guardar.

Los escenarios conservan las proporciones de la situación actual. Los métodos que ofrecen reasignación descartan candidatos que incorporan bloqueo entre fases o conflictos de trayectoria. Si la situación actual ya presenta demanda de varias fases en un carril, se detiene la optimización analítica. Puede evaluarse un plan alternativo con SUMO en una copia del proyecto.

## Formulación

Para un movimiento habilitado \(m\) y un carril \(i\), la proporción \(p_{mi}\) es no negativa, tiene suma unitaria y vale cero fuera del conjunto permitido. Con aforo \(V_m\) [veh/h] y factor de hora de máxima demanda \(F_m\),

\[
V_i=\sum_m p_{mi}V_m,\qquad v_i=\sum_m p_{mi}\frac{V_m}{F_m}.
\]

La tasa de descarga \(s_{mi}\) [veh/h] parte de \(s_0\) [vp/h/carril] y aplica los factores de ancho, pendiente, giro, área e interferencias. Se usa la composición pesada de cada giro, la calibración y los factores empíricos del carril. El reparto explícito representa el efecto de utilización y sustituye \(f_{\mathrm{LU}}\). Los grupos de un solo movimiento con carriles exclusivos y sin reparto explícito mantienen las fórmulas anteriores.

En un carril \(i\) durante la fase \(j\), el recurso de servicio es el verde relativo \(g_j/C\). La carga de descarga es adimensional y \(c_{ij}\) [veh/h] es la capacidad para la mezcla:

\[
\ell_{ij}=\sum_{m\in j}\frac{p_{mi}V_m/F_m}{s_{mi}},
\qquad X_{ij}=\frac{\ell_{ij}}{g_j/C},
\qquad c_{ij}=\frac{\sum_{m\in j}p_{mi}V_m/F_m}{\ell_{ij}}\frac{g_j}{C}.
\]

Para demanda nula se indica la menor tasa elegible como referencia. Los cupos de capacidad se atribuyen en proporción a la carga \(v_{mi}/s_{mi}\). El \(X\) crítico de un giro es el mayor grado de saturación de los carriles que efectivamente lo sirven.

El reparto equilibrado resuelve un programa lineal por ramal y fase. Minimiza el máximo \(X_{ij}\) con los repartos manuales y uniformes fijados y con conservación de demanda. Parte de un reparto uniforme para las variables libres y utiliza símplex primal con regla de Bland en orden fijo de identificadores y carriles. Usa tolerancia de pivote \(10^{-10}\), tolerancia de proporciones \(10^{-6}\) y tope de 20 000 pivotes. Ante una falla solicita seleccionar Uniforme explícitamente. Toda la demanda se conserva aunque produzca \(X>1\).

Con demanda en una sola fase se aplican las fórmulas HCNet de demora y cola al carril físico. Progresión, cola inicial, factores de demora y espaciamiento se ponderan por flujo ajustado. La demora del movimiento se pondera entre sus carriles. Las colas de grupo o giro son contribuciones atribuidas. La P95 global es el máximo entre carriles físicos y grupos exclusivos.

Con demanda en fases distintas se calcula una **cota optimista sin bloqueo** por intervalo. Cada fase presta servicio a sus movimientos y el verde de las fases que usan el carril debe caber en el ciclo. Una secuencia explícita define intervalos consecutivos. En archivos con verdes efectivos sin secuencia, la cota supone intervalos separados y conserva los tiempos capturados. Un vehículo detenido por su rojo puede bloquear a un seguidor con verde. Se omiten demora, viaje, colas y LOS de los grupos afectados y del agregado de la intersección. El \(X\) crítico corresponde a la hipótesis sin bloqueo.

El giro permisivo requiere un factor de giro calibrado con la corriente conflictiva. Una convergencia con recepción indeterminada sigue apareciendo en el diagnóstico. La red esquemática de SUMO utiliza la correspondencia de carriles de salida implementada en HCNet. La compatibilidad de las trayectorias reales y la correspondencia de carriles se verifican en campo.

## Microsimulación

Captura un programa de verde, amarillo y todo rojo que cierre el ciclo. En **Microsimulación, colas y emisiones**, configura duración, precalentamiento y semilla. SUMO usa las conexiones y fases del modelo. Las proporciones se aplican al ingreso y el número de vehículos se conserva con redondeo de restos mayores. La semilla controla la secuencia de inserción. Los vehículos pueden cambiar de carril según las reglas de SUMO y los parámetros capturados.

En accesos con carriles compartidos entre fases se cuentan segundos-carril de posible bloqueo cuando un vehículo detenido en cabeza tiene rojo y se observa un seguidor detenido cuyo giro dispone de verde. Se resumen también descargas observadas hacia la salida por movimiento y cambios detectados entre muestras consecutivas de un segundo. Estos diagnósticos dependen de la semilla, el intervalo de muestreo, la red y la calibración. Contrástalos con aforos, colas y trayectorias observadas.

## Verificación numérica

Con dos carriles, un giro de 780 veh/h habilitado en ambos y otro de 540 veh/h habilitado solo en el segundo, el reparto uniforme da 390 y 930 veh/h. Con tasas iguales, el equilibrado da 660 y 660 veh/h. Para \(s=1900\) veh/h, \(g=30\) s, \(C=120\) s y \(F=0.92\), la capacidad es 475 veh/h por carril. Los \(X\) uniformes son 0.892 y 2.128. Los equilibrados son 1.510 en ambos carriles.

[Configuración de conexiones de SUMO](https://sumo.dlr.de/docs/Networks/PlainXML.html#explicitly_setting_which_edge_lane_is_connected_to_which)
