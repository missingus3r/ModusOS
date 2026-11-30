# ModusOS

**El software murió. Pedilo y listo.** · [English](README.md)

Durante cincuenta años nos adaptamos a los programas: buscar uno, instalarlo, aprenderlo y aguantar lo que no hace.
Tenía sentido cuando escribir software era difícil. Ya no lo es: una IA puede construir lo que necesitás, cuando lo
necesitás y a tu manera.

Faltaba una computadora **preparada para eso**. ModusOS es esa computadora. Arranca casi vacía. Decís qué necesitás y un
agente (Claude Code o Codex) lo instala, lo construye, o modifica el propio sistema mientras mirás.

![Pedir un widget y verlo aparecer](docs/img/demo.gif)

## Cómo funciona

```mermaid
flowchart LR
    Vos(["Pedís algo"]) --> Agente["Agente<br/>Claude Code o Codex"]
    Agente -->|"tu escritorio y archivos"| Escritorio["Escritorio<br/>cambia en vivo"]
    Agente -->|"cambios de sistema"| Guardia{"Guardia"}
    Guardia -->|"vos aprobás"| Sistema["Sistema<br/>apps, servicios, ajustes"]
    Guardia -.->|"siempre rechazado"| Kernel["Kernel<br/>y arranque"]
    Escritorio --> Deshacer["Deshacer"]
    Sistema --> Deshacer
```

1. **Pedís.** `Super + Espacio` y lo escribís con tus palabras.
2. **El agente lo hace.** Todo el escritorio es código editable que se recarga al guardarse.
3. **Vos mandás.** Lo que toca el sistema necesita tu aprobación y se puede deshacer.

Debajo hay un kernel Debian 13 estándar. El agente puede cambiar todo menos eso.

## Un recorrido

| | |
|---|---|
| ![](docs/img/welcome.png) **Hola.** Arranca en segundos | ![](docs/img/engine.png) **Elegís tu agente**, descargado de su fabricante |
| ![](docs/img/signin.png) **Entrás** con un plan o una API key. Sin eso no hay escritorio | ![](docs/img/request.png) **Pedís.** Esa tarjeta del clima no existía hace un momento |
| ![](docs/img/parallel.png) **Varios a la vez.** Cada pedido es su ventana, hasta seis en paralelo | ![](docs/img/approval.png) **Aprobás.** Un diálogo que el agente no puede pulsar |
| ![](docs/img/activity.png) **Deshacés** un cambio o todo el sistema | ![](docs/img/terminal.png) **Terminal completa** para sesiones interactivas |
| ![](docs/img/system.png) **Tu equipo** de un vistazo | ![](docs/img/kernel.png) **Kernel a mano**, con un botón o `modus kernel update` |

<sub>Capturado en una máquina virtual. El escritorio, el programa del agente y las aprobaciones son reales; las respuestas del modelo fueron guionadas para la prueba.</sub>

## ¿Es seguro?

- El agente es un usuario común: sin contraseña de administrador y sin sudo.
- Los cambios de sistema pasan por un guardia que los clasifica, te pregunta, toma un snapshot y los ejecuta en un sandbox.
- El diálogo de aprobación es de otro usuario y exige una tecla o click reales. Los simulados se rechazan.
- Kernel, arranque, discos crudos y el propio guardia son de solo lectura para el agente, incluso en algo que aprobaste.
- Si rompe el escritorio, el escritorio se restaura solo.

No es magia: lo que aprobás corre como administrador, y los servicios que instala siguen corriendo fuera del sandbox. Leé antes de aprobar.

## Probarlo

**[Descargá la ISO](https://github.com/missingus3r/ModusOS/releases/latest)** y arrancala en una máquina virtual o un pendrive
(4 GB de memoria recomendados). O compilala vos:

```bash
sudo apt install mmdebstrap debian-archive-keyring mtools xorriso squashfs-tools dosfstools python3-cairo
build/base.sh && build/image.sh        # out/modusos-1.0.iso
vm/create-libvirt.sh                   # opcional: máquina virtual lista en virt-manager
```

Arranca en UEFI (con Secure Boot) y BIOS. Se usa en vivo o se instala (borra el disco que elijas).

## Estado

Un experimento, versión 1.0. Probado en máquinas virtuales, todavía no en muchos equipos reales. Claude Code se probó con su programa
real contra una API guionada, y el login con plan hasta la página de ingreso. Codex sigue su documentación pública y solo se probó
con un sustituto. Las placas NVIDIA usan gráficos básicos.

Más detalle en [docs/DESIGN.md](docs/DESIGN.md). 

## Licencia

[MIT](LICENSE) para ModusOS. La ISO incluye además paquetes de Debian, cada uno con su licencia. Sin relación con Anthropic, OpenAI ni Debian.
