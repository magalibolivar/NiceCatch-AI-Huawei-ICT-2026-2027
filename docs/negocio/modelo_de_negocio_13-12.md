# Modelo de negocio de NiceCatch: costo fabricando 100, versiones y precio de hipótesis (13-12-2026)

Complementa la sección 3.6 («Modelo de ingresos») de la Planificación Estratégica (12-12). Todo lo que dice
«hipótesis» se valida con la encuesta de las fiestas y el experimento de precio; no es un precio decidido.

## 1. Costo estimado fabricando 100 unidades

El prototipo usa módulos de hobby (placa ESP32-C3 SuperMini y módulo GY-521) y cuesta menos de USD 10 en
componentes a precio minorista. Para fabricar 100 con piezas originales conviene una placa propia con el módulo
certificado de Espressif y el sensor original de TDK: **sale más caro que el prototipo**, sobre todo por el sensor.

Precios publicados por 100 unidades, en USD, sin envío, impuestos de importación ni homologación.

### Collar

| Componente | Bajo | Alto | Fuente |
| --- | --- | --- | --- |
| Módulo ESP32-C3-MINI-1-N4 (Espressif) | 2,66 | 2,66 | LCSC, 100+ |
| Sensor MPU-6050 original (TDK InvenSense) | 4,68 | 6,04 | LCSC C24112, 100+ (dos publicaciones) |
| Batería LiPo 3,7 V 400 mAh | 2,30 | 6,04 | Core Electronics AUD 3,53 sin GST a 100+ (≈ USD 2,30 con AUD a 0,65); Master Electronics (SparkFun PRT-13851) USD 6,04 a 100 |
| Cargador y protección de la batería (TP4056) | 0,10 | 0,30 | Yiwugo, módulo a CN¥ 0,59; en la placa propia, el chip y pasivos |
| Zumbador, botón, LED, conector USB-C y pasivos | 0,50 | 1,00 | Supuesto (a cotizar) |
| Placa y ensamblado (PCBA) | 1,00 | 2,00 | Supuesto (a cotizar con un ensamblador) |
| Carcasa impresa y cordón | 1,00 | 2,00 | Supuesto |
| **Total collar** | **≈ 12** | **≈ 20** | |

### Receptor de la casa

| Componente | Bajo | Alto | Fuente |
| --- | --- | --- | --- |
| Módulo ESP32-C3-MINI-1-N4 | 2,66 | 2,66 | LCSC, 100+ |
| Placa y ensamblado | 0,50 | 1,00 | Supuesto |
| Fuente USB 5 V y cable | 1,00 | 2,00 | Supuesto |
| Caja | 0,50 | 1,00 | Supuesto |
| **Total receptor** | **≈ 5** | **≈ 7** | |

**Collar más receptor: USD 17 a 27** por casa, en origen.

Falta sumar y cotizar:
- **Envío e importación.** La franquicia de USD 400 del régimen courier es para consumo personal (hasta 5 envíos
  por año); 100 unidades para vender van por el régimen general, con derechos, tasa de estadística e IVA, a
  cotizar con un despachante.
- **Homologación ENACOM** (RAMATEL) antes de vender; no hay aranceles publicados.
- Soporte, garantía y reposición.

## 2. Dos versiones

| Versión | Para quién | Cómo se paga | Qué es y qué no |
| --- | --- | --- | --- |
| **NiceCatch armado** | Personas mayores que viven en su casa y sus familias; después, servicios de cuidado domiciliario, obras sociales y municipios | Comodato (se presta el equipo) con un abono mensual; o que pague un tercero por dispositivo y por mes | Es el producto. Se valida con personas mayores; tiene soporte y garantía |
| **Kit abierto de desarrollo** | Universidades, escuelas técnicas, makers y ONG | Precio cercano al costo, más un margen chico | Hardware y código abiertos (licencia MIT). Se presenta como kit educativo y de desarrollo, **no apto como único sistema de seguridad** |

El kit no es el modelo principal: quien lo necesita no arma un kit, y un kit mal armado que falla en una caída es
un riesgo. Sí suma comunidad, reproducibilidad y un ingreso temprano, y permite que una ONG o un municipio de una
zona con pocos recursos arme sus propios equipos: **democratizar el acceso a la teleasistencia**.

## 3. Precio de hipótesis (a validar)

Costo por casa y por mes, estimado:

| Rubro | USD por mes | Supuesto |
| --- | --- | --- |
| Equipo (USD ≈ 22, punto medio) amortizado en 24 meses | ≈ 0,90 | Vida útil de 2 años |
| Nube (FunctionGraph, OBS, asistente) | ≈ 1,00 | Ya estimado en el Template |
| Soporte y reposición | ≈ 1,00 | Supuesto |
| **Total** | **≈ 2,90** (≈ ARS 4.800 con el dólar BNA a ARS 1.655, 10/12/2026) | |

- **Hipótesis para familias:** comodato con un abono de **alrededor de ARS 10.000 por mes** (≈ USD 6), menos
  de la mitad del abono más barato publicado con detección de caídas (Cuidados: ARS 20.954 + IVA ≈ ARS 25.354).
- **Hipótesis para instituciones:** precio por dispositivo y por mes, a negociar por volumen.
- **Kit:** precio cercano al costo puesto en la Argentina; se fija con la cotización de importación.

Cómo se valida: pregunta de disposición a pagar en la encuesta de las fiestas («¿lo armaría usted o alguien de
su familia, o lo preferiría listo para usar?» y rangos de abono) y, después del piloto, el experimento de precio
de la Planificación (sección 12.3). Meta del tablero: al menos una carta de intención o reserva reembolsable.

## 4. Encuadre regulatorio (resumen)

NiceCatch es un **sistema de alerta y comunicación con contactos de confianza**: dice «posible caída», no
diagnostica ni trata, y **no está registrado como producto médico** (ANMAT, Disp. 64/2025: consultar el encuadre
antes de vender). Los datos se tratan según la **Ley 25.326**, con consentimiento de la persona, aparte del de sus
contactos; la transferencia a la región de la nube (Brasil) requiere cláusulas con el proveedor o consentimiento
expreso (AAIP). Los equipos de radio se homologan ante el ENACOM antes de vender; el piloto va como uso propio.
Detalle completo en la Planificación Estratégica, tabla de normativa.

## Fuentes

- LCSC, ESP32-C3-MINI-1-N4 (C2838502): USD 2,6572 a 100+.
- LCSC, MPU-6050 (C24112): USD 4,68 a 6,04 a 100+ según la publicación.
- Core Electronics, LiPo 3,7 V 400 mAh (CE04375): AUD 3,53 sin GST a 100+.
- Master Electronics, SparkFun PRT-13851 (LiPo 400 mAh): USD 6,04 a 100.
- Yiwugo, módulo TP4056 Type-C con protección: CN¥ 0,59.
- ARCA, régimen de courier: franquicia de USD 400 por envío para consumo personal, hasta 5 por año (Dec. 1065/2024; Dec. 604/2026).
- Dólar BNA venta ARS 1.655 (10/12/2026), dolarhistorico.com.
- Abonos de la competencia: Template v10.3 y Planificación Estratégica (precios publicados, diciembre de 2026).
