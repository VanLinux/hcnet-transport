# Programa semafórico y estudios de intersección

## Captura desde el diagrama de bandas

En **Semaforización**, el botón **Definir programa semafórico** o **Editar programa semafórico** lleva a las mismas tarjetas de fases. El editor y el diagrama informan el ciclo configurado, la suma de los intervalos y el saldo. Un saldo positivo indica segundos faltantes y uno negativo, un exceso. Antes de reproducir, corrige los intervalos, las fases pendientes y las asignaciones de movimientos y semáforos. La comprobación del cierre conserva la tolerancia de 0.011 s.

**Importar programa existente** permite revisar los intervalos guardados y completar las fases pendientes. Para una fase con un solo verde efectivo registrado, HCNet propone un verde real usando la pérdida efectiva y los despejes capturados. Los intervalos requieren confirmación del analista. Si los movimientos de una fase tienen verdes efectivos diferentes, el editor muestra los valores y deja la captura sin resolver. Si falta el dato previo, el mismo editor identifica el verde mínimo como punto de partida. Cancelar descarta los cambios de la ventana.

| Dato | Uso en HCNet |
| --- | --- |
| Verde real \(G\), amarillo \(Y\) y todo rojo \(R\) | Diagrama de bandas, reproducción y programa de SUMO. |
| Verde efectivo \(g\) | Capacidad, saturación y demora analíticas. |
| Pérdida efectiva \(l\) | Convención \(g=G+Y+R-l\) cuando se elige cálculo por pérdida. Incluye las hipótesis de arranque y despeje. |

El ciclo se verifica con \(C=\sum(G+Y+R)\). En el cálculo con pérdida, el valor se captura por fase, con el valor de proyecto como referencia inicial. También puedes ingresar \(g\) medido, calibrado o declarado. Indicar \(g\) directamente implica \(l=G+Y+R-g\). La capacidad se calcula con \(c=s\,g/C\). Esta versión admite fases consecutivas. Se usa el verde real para verificar el mínimo de la fase.

En una alternativa con tiempos efectivos confirmados se conserva la pérdida efectiva de cada fase. Webster distribuye el presupuesto de verde efectivo y devuelve el verde real que cierra el ciclo. Los escenarios guardados con el supuesto heredado mantienen su interpretación, y las modificaciones de fase no reescriben su captura ni sus corridas.

## Proyectos anteriores

El esquema 10 registra la procedencia de \(g\). Al cargar un esquema anterior con fases explícitas, la captura original de los movimientos se conserva. Para que los proyectos anteriores mantengan sus resultados, el cálculo usa temporalmente el supuesto anterior \(g=G\). Revisa en las tarjetas las diferencias entre el \(g\) registrado y el cálculo legado. Selecciona la pérdida efectiva o el \(g\) aplicable cuando los tengas confirmados. La migración se guarda únicamente cuando guardas el proyecto.

Con verdes efectivos por movimiento y sin programa real se puede calcular la situación analítica básica. Para simular o reproducir el ciclo, revisa y confirma los intervalos físicos en el editor.

## Microsimulación, colas y emisiones

El estudio abre con resultados analíticos parciales y sin corridas previas. Un cero representa una cola estimada igual a cero. El símbolo «—» o el texto «no estimable» indica que falta una estimación. Cuando algunos carriles del ramal tengan resultados y otros queden sin estimación por bloqueo, se identifica el ramal como no estimable y se muestran únicamente los resultados individuales disponibles.

SUMO usa el programa real y las condiciones de red. Con un programa válido se puede simular aunque falten estimaciones analíticas de demora, viaje, P95 o LOS. Al terminar la corrida, la pestaña **Colas** reproduce la serie de SUMO por ramal o carril. **Exportar estudio LaTeX…** guarda el estudio seleccionado, incluyendo sus resultados de simulación cuando estén disponibles. Al repetir una simulación en un escenario se conserva la anterior como histórica. El diagnóstico de bloqueo es un indicador de la simulación y depende de la geometría, las fases, la semilla y la calibración.

En caso de error de software, el aviso incluye **Mostrar detalles**. El registro se guarda en el directorio de datos locales de HCNet, en **logs/diagnostico.log**. En Linux, la base de datos locales de aplicación se determina a partir de **XDG_DATA_HOME**, normalmente **~/.local/share**. El registro incluye la versión, la operación y la pila técnica con nombres de archivos, funciones y líneas.

## Prueba reproducible

El caso sintético de tres fases usa 7 580 veh/h y un ciclo de 120 s. Los \(G\) son 49, 31 y 28 s. Con \(Y=3\) s, \(R=1\) s y \(l=5\) s por fase, los \(g\) son 48, 30 y 27 s. Si se capturan estos últimos valores como verdes reales, el contador indica un faltante de 3 s. La simulación con semilla 42 comprueba la red, el programa real, la conservación de vehículos programados y el indicador de posible bloqueo. En condiciones de sobresaturación, algunos vehículos pueden quedar por insertar o completar el viaje.

Desde el repositorio, el comando siguiente ejecuta el caso reproducible y las pruebas de migración y diagnóstico.

    QT_QPA_PLATFORM=offscreen PATH="$PWD/.venv/bin:$PATH" \
      .venv/bin/python -m pytest tests/test_signal_recovery.py -q

Las pruebas de la interfaz verifican el contador, la propuesta de verde y la distinción entre cola cero y no estimable.

    QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_ui_smoke.py \
      -k 'phase_editor_suggests or static_queue_shows or unexpected_study' -q
