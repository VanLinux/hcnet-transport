# Instalación y actualización en Windows

Descarga el instalador completo oficial desde [GitHub Releases](https://github.com/VanLinux/hcnet-transport/releases).

1. Guarda tu estudio y cierra HCNet, incluidas las simulaciones.
2. Ejecuta el nuevo instalador. Si ya está instalado, reutilizará su ubicación registrada y sus accesos directos.
3. Abre HCNet. En **Ayuda → Acerca de → Buscar actualizaciones** puedes consultar manualmente las nuevas publicaciones estables con instalador de Windows. Al elegir **Ir a la descarga** se abre la publicación en el navegador.
4. Para conservar una copia independiente, guarda tus estudios .hcnet y los archivos externos que utilicen las simulaciones.

No se solicitan credenciales. Una consulta fallida no impide usar HCNet. El instalador
completo es acumulativo desde las publicaciones 3.6.0, 3.6.1, 3.7.0 y 3.7.1
(con la identidad de instalación NSIS histórica). No se utilizan parches diferenciales.
El nuevo instalador bloquea actualizaciones si detecta una versión registrada superior
o procesos que pertenecen a la carpeta instalada. Los instaladores antiguos no pueden
adquirir retroactivamente esta protección: utiliza siempre el instalador de la versión
más reciente. Una instalación no registrada o con identidad desconocida requiere revisión.

Si se interrumpe una actualización, vuelve a ejecutar el mismo instalador para recuperar
los componentes anteriores y completar la operación. No borres la carpeta .hcnet-update
si existe. No ejecutes el desinstalador antiguo para solucionar una actualización fallida.
Los archivos ajenos al inventario del instalador se conservan, incluso en la carpeta del
programa. Si un archivo personal coincide con un nuevo componente, se cancela la instalación.

La protección de archivos no sustituye el guardado del estudio en curso. El archivo
SHA256 publicado permite verificar la integridad del ejecutable descargado.
En Linux continúa utilizándose Git y el entorno virtual existente; SUMO no se reinstala.

Los inventarios de transición proceden de los cuatro instaladores publicados; se conservan sus SHA256 en packaging/windows/legacy-files.json. Las versiones nuevas usan el inventario de la instalación previa.
