"""Traducción al inglés de los textos de la landing que no pasan por T.en del componente.
Clave: el texto en español tal como se ve (espacios normalizados). Genera web/en.js."""
import json
from pathlib import Path

EN = {
    "1 de cada 6": "1 in 6",
    "1 · En el cuello": "1 · Around the neck",
    "2 · En la casa": "2 · At home",
    "3 · En la nube": "3 · In the cloud",
    "4 · En el celular": "4 · On the phone",
    "687 de 733 caídas simuladas": "687 of 733 simulated falls",
    "Idioma": "Language",
    "Saltar al contenido": "Skip to content",
    "Menú": "Menu",
    "NiceCatch, inicio": "NiceCatch, home",
    "Para quién": "Who it's for",
    "Pie": "Footer",
    "Principal": "Main",
    "Recorrido de un aviso: el collar le avisa al receptor de la casa por radio sin WiFi; el receptor lo sube a Huawei Cloud por Internet; la nube avisa por Telegram a las personas elegidas.":
        "How an alert travels: the pendant tells the home receiver by radio, without WiFi; the receiver sends it to Huawei Cloud over the Internet; the cloud alerts the chosen people on Telegram.",
    "Recorrido del aviso": "How an alert travels",
    "Video sin audio del collar por dentro: la carcasa se abre, se ven el sensor MPU-6050, la placa ESP32-C3, el cargador TP4056 con USB-C y la batería, y se vuelve a cerrar":
        "Silent video of the inside of the pendant: the case opens, showing the MPU-6050 sensor, the ESP32-C3 board, the TP4056 USB-C charger and the battery, and closes again",
    "Video sin audio: una pareja de personas mayores en su living, frente a una computadora, los dos con el collar NiceCatch puesto":
        "Silent video: an older couple in their living room, in front of a computer, both wearing the NiceCatch pendant",
    "Video sin audio: una pareja de personas mayores, abrazados y sonriendo al aire libre, los dos con el collar NiceCatch colgado del cuello":
        "Silent video: an older couple outdoors, hugging and smiling, both wearing the NiceCatch pendant around their necks",
    "Acceso": "Access",
    "Actualización": "Update",
    "Ajustar la IA a cada persona, con su permiso": "Tuning the AI to each person, with their permission",
    "Alertas con quién respondió y cuándo": "Alerts, with who answered and when",
    "Ana pidió ayuda con el botón del collar. Llamala; si no contesta, andá.": "Ana asked for help with the pendant button. Call her; if she doesn't answer, go there.",
    "Ante una emergencia, llamá al 107 o al 911.": "In an emergency, call 107 or 911.",
    "Aprobación": "Approval",
    "Autonomía": "Autonomy",
    "Avisa a la primera persona de la lista y le propone llamar; si no contesta, ir o pedir ayuda al 107 o al 911. Si nadie responde en 2 minutos, avisa a la siguiente. Que el collar pite para que puedas decir «estoy bien» está en desarrollo.":
        "It alerts the first person on the list and suggests calling; if there's no answer, going over or calling 107 or 911. If nobody responds within 2 minutes, it alerts the next person. A beep so you can say «I'm OK» is in development.",
    "Avisa a quien vos elegiste": "Alerts the people you chose",
    "Aviso por Telegram · ejemplo": "Telegram alert · example",
    "Avisos al personal de turno": "Alerts to the staff on duty",
    "Avisos en Telegram": "Telegram alerts",
    "Avisos y panel": "Alerts and panel",
    "Ayuda cuando la pedís": "Help when you ask for it",
    "Batería recargable (su duración todavía no está medida)": "Rechargeable battery (its life has not been measured yet)",
    "Botón propio": "Its own button",
    "Cada alerta con su hora, quién la atendió y cómo terminó.": "Every alert with its time, who handled it and how it ended.",
    "Cada aviso termina en una persona que llama o va.": "Every alert ends with a person who calls or goes.",
    "Cada minuto: pasos, si está erguida o acostada y cuánto tiempo quieta. Alrededor de cada posible caída, unos segundos de señal. También los avisos, quién respondió y los recordatorios. No mide pulso, sueño ni presión. Las alertas de caída y los recordatorios de medicación son datos de salud y los tratamos como sensibles.":
        "Every minute: steps, whether the person is upright or lying down, and how long they stayed still. Around each possible fall, a few seconds of signal. Also the alerts, who answered, and the reminders. It does not measure pulse, sleep or blood pressure. Fall alerts and medication reminders are health data and we treat them as sensitive.",
    "Cada residente decide si lo usa.": "Each resident decides whether to use it.",
    "Cada versión nueva se entrena en ModelArts y tiene que pasar una compuerta de calidad y la aprobación firmada del equipo antes de llegar al collar.":
        "Every new version is trained on ModelArts and has to pass a quality gate and the team's signed approval before it reaches the pendant.",
    "Cada vez más personas viven más años, y muchas eligen hacerlo en su casa, con sus horarios y sus cosas. Envejecer no es el problema. El problema es una caída que nadie se entera, sobre todo cuando la persona no se puede levantar sola.":
        "More and more people live longer, and many choose to do it at home, with their own schedules and their own things. Ageing is not the problem. The problem is a fall nobody finds out about, especially when the person can't get up alone.",
    "Caídas simuladas detectadas en FallAllD": "Simulated falls detected on FallAllD",
    "Collar": "Pendant",
    "Componentes de bajo costo y una nube con capa gratuita.": "Low-cost parts and a cloud with a free tier.",
    "Compuerta": "Gate",
    "Con un cable USB-C. Cuánto dura la batería todavía no lo medimos, y hoy el collar no avisa cuando se está quedando sin carga: es una de las próximas mejoras.":
        "With a USB-C cable. We haven't measured the battery life yet, and today the pendant doesn't warn when it is running low: that is one of the next improvements.",
    "Con «Lo atiendo» el resto sabe que alguien va. El aviso propone primero llamar, y si hace falta, ir o pedir ayuda al 107 o al 911.":
        "With «I'm on it» everyone else knows someone is going. The alert first suggests calling and, if needed, going over or calling 107 or 911.",
    "Con «Lo atiendo», todos saben quién se está ocupando.": "With «I'm on it», everyone knows who is taking care of it.",
    "Contacto": "Contact",
    "Contacto humano": "Human contact",
    "Cuatro piezas que trabajan juntas. Si se corta Internet, el collar sigue detectando y el receptor guarda los avisos importantes hasta que vuelve la conexión. Si el collar se apaga, se queda sin batería o se aleja del receptor, no puede avisar.":
        "Four parts that work together. If the Internet goes down, the pendant keeps detecting and the receiver keeps the important alerts until the connection returns. If the pendant is off, out of battery or too far from the receiver, it cannot alert anyone.",
    "Cuidado que respeta la intimidad de cada residente.": "Care that respects each resident's privacy.",
    "Cuidadores": "Caregivers",
    "Cómo funciona": "How it works",
    "Cómo se siente. Para eso, hablar con ella.": "How she feels. For that, talk to her.",
    "Datos": "Data",
    "Demostrado": "Shown",
    "Detecta aun sin Internet": "Detects even without Internet",
    "Docente asesor": "Faculty advisor",
    "Dos oportunidades de darse cuenta": "Two chances to notice",
    "ESP32-C3 SuperMini: decide y avisa, con su propia IA": "ESP32-C3 SuperMini: decides and alerts, with its own AI",
    "El ciclo de la IA": "The AI cycle",
    "El collar": "The pendant",
    "El collar detecta posibles caídas aunque no haya Internet, y el receptor guarda los avisos importantes hasta que vuelve la conexión. Para que el aviso llegue al celular de alguien sí hace falta Internet en la casa.":
        "The pendant detects possible falls even without Internet, and the receiver keeps the important alerts until the connection returns. For the alert to reach someone's phone, the home does need Internet.",
    "El mismo orden de aviso, con el equipo de la residencia.": "The same alert order, with the care home's staff.",
    "El modelo nuevo opina sin decidir, para compararlo": "The new model gives its opinion without deciding, so we can compare it",
    "El movimiento del collar: cada minuto, pasos, si está erguida o acostada y cuánto tiempo quieta; y unos segundos de señal alrededor de cada posible caída. También los avisos, quién respondió y los recordatorios. Sin cámara, micrófono ni GPS. Para el pronóstico del clima usamos las coordenadas de la casa (vamos a reducirlas a la ciudad), y el sistema nota cuándo el collar se aleja del receptor.":
        "The pendant's movement: every minute, steps, whether the person is upright or lying down, and how long they stayed still; and a few seconds of signal around each possible fall. Also the alerts, who answered, and the reminders. No camera, microphone or GPS. For the weather forecast we use the home's coordinates (we will reduce them to the city), and the system notices when the pendant is away from the receiver.",
    "El receptor": "The receiver",
    "Elegís quién recibe las alertas y quién ve tu rutina.": "You choose who receives the alerts and who sees your routine.",
    "En Huawei Cloud": "On Huawei Cloud",
    "En desarrollo": "In development",
    "En el celular": "On the phone",
    "En el collar, sin Internet": "On the pendant, without Internet",
    "En el cuello": "Around the neck",
    "En exploración: no lo probamos en una residencia, y nadie debería tener que usarlo como condición para vivir ahí":
        "Under exploration: we have not tested it in a care home, and nobody should have to wear it as a condition for living there",
    "En investigación": "In research",
    "Enterarte rápido si algo pasa. Las llamadas, para charlar.": "Find out quickly if something happens. Keep the calls for chatting.",
    "Entrenamiento": "Training",
    "Esta demo usa": "This demo uses",
    "FallAllD (voluntarios jóvenes); tomas propias con el collar, en curso": "FallAllD (young volunteers); our own recordings with the pendant, in progress",
    "Firma digital del equipo": "The team's digital signature",
    "Firmware, datos y análisis": "Firmware, data and analysis",
    "Fuente: Fleming y Brayne, BMJ 2008": "Source: Fleming and Brayne, BMJ 2008",
    "Fuente: OMS, Envejecimiento y salud (2025)": "Source: WHO, Ageing and health (2025)",
    "Fuente: OMS, Falls (21-10-2026)": "Source: WHO, Falls (21-10-2026)",
    "Hardware y collar": "Hardware and pendant",
    "Hasta dónde llega": "How far it goes",
    "Historial claro": "Clear history",
    "Hoy no: el collar necesita estar cerca del receptor de la casa para que los avisos lleguen. Salir no es un problema ni genera alertas.":
        "Not today: the pendant needs to be near the home receiver for alerts to get through. Going out is not a problem and does not trigger alerts.",
    "Huawei Cloud: FunctionGraph, OBS, ModelArts y ModelEngine Nexent. Entrenamiento con MindSpore. IoTDA, cuando el collar esté listo.":
        "Huawei Cloud: FunctionGraph, OBS, ModelArts and ModelEngine Nexent. Training with MindSpore. IoTDA, once the collar is ready.",
    "IA dentro del collar": "AI inside the pendant",
    "IA en el borde": "Edge AI",
    "IA que mejora con cuidado": "AI that improves carefully",
    "Internet": "Internet",
    "La familia": "The family",
    "La nube nunca silencia lo que confirmó el collar. Próximamente, ante una duda el collar va a pitar para que la persona pueda decir «estoy bien»: el pitido todavía no está en el prototipo.":
        "The cloud never silences what the pendant confirmed. Soon, when in doubt, the pendant will beep so the person can say «I'm OK»: the beep is not in the prototype yet.",
    "La nube vuelve a mirar la señal con otro modelo. Si lo que confirmó el collar es claro, avisa enseguida.":
        "The cloud looks at the signal again with another model. If what the pendant confirmed is clear, it alerts right away.",
    "Las alertas con quién respondió y, solo si la persona lo autoriza, su actividad comparada con su propia rutina. El asistente contesta con lo registrado, sin diagnósticos, y dice cuando no tiene datos.":
        "The alerts, with who answered and, only if the person allows it, their activity compared with their own routine. The assistant answers with what was recorded, without diagnoses, and says when it has no data.",
    "Las personas elegidas reciben el aviso en Telegram y una de ellas llama o va.": "The chosen people get the alert on Telegram and one of them calls or goes.",
    "Las personas elegidas reciben los avisos por Telegram y responden con un toque. El panel web muestra los datos reales a quien la persona habilita; se publica en las próximas semanas.":
        "The chosen people get the alerts on Telegram and answer with one tap. The web panel shows the real data to whoever the person allows; it goes live in the coming weeks.",
    "Las posibles caídas y los pedidos de ayuda llegan por Telegram, si hay Internet en la casa, con lo que conviene hacer.":
        "Possible falls and requests for help arrive on Telegram, if the home has Internet, with what to do next.",
    "Las reglas del collar son rápidas pero pierden caídas. Por eso sumamos un segundo disparador: cuando el movimiento es raro, el collar le pasa la señal a la IA aunque las reglas no la hayan confirmado. Ninguna tecnología detecta todas las caídas.":
        "The pendant's rules are fast but miss falls. That's why we added a second trigger: when the movement looks unusual, the pendant hands the signal to the AI even if the rules didn't confirm it. No technology detects every fall.",
    "Las reglas y la IA del collar intentan distinguir una caída de sentarse de golpe. A veces se equivocan, y por eso avisan igual.":
        "The pendant's rules and AI try to tell a fall from sitting down abruptly. Sometimes they get it wrong, and that's why they alert anyway.",
    "Legal": "Legal",
    "Lo atiendo": "I'm on it",
    "Lo atiendo · Resuelto": "I'm on it · Resolved",
    "Lo mínimo": "The bare minimum",
    "Lo mínimo necesario: sin cámaras, micrófono ni GPS.": "Only what's needed: no cameras, microphone or GPS.",
    "Lo podés pausar": "You can pause it",
    "Lo que la app no sabe": "What the app doesn't know",
    "Lo usás colgado del cuello": "You wear it around your neck",
    "Líder del equipo": "Team leader",
    "MPU-6050: siente aceleración y giro": "MPU-6050: senses acceleration and rotation",
    "Manteniendo apretado el botón 3 segundos, pedís ayuda (SOS).": "Holding the button for 3 seconds asks for help (SOS).",
    "Mide el movimiento 100 veces por segundo": "Measures movement 100 times per second",
    "ModelArts con MindSpore": "ModelArts with MindSpore",
    "NiceCatch no está registrado como producto médico, no hace diagnósticos y puede equivocarse: puede no detectar una caída o avisar sin que la haya. Si el collar no está puesto, no tiene batería o está lejos del receptor, no puede avisar. No reemplaza la atención médica ni los servicios de emergencia.":
        "NiceCatch is not registered as a medical device, does not diagnose and can be wrong: it may miss a fall or alert when there was none. If the pendant is not worn, has no battery or is far from the receiver, it cannot alert anyone. It does not replace medical care or emergency services.",
    "No. NiceCatch acompaña y avisa a la familia, pero no reemplaza a un servicio de emergencias ni a la atención médica. Ante una emergencia, llamá al 107 o al 911.":
        "No. NiceCatch supports and alerts the family, but it does not replace emergency services or medical care. In an emergency, call 107 or 911.",
    "No. Tampoco micrófono ni GPS: un sensor de movimiento y un botón.": "No. No microphone or GPS either: a motion sensor and a button.",
    "Nosotros": "About us",
    "Nube": "Cloud",
    "Nunca como condición para vivir en la residencia ni para evaluar al personal.": "Never as a condition for living in the care home or for evaluating staff.",
    "Nunca silencia al collar": "Never silences the pendant",
    "ODS 3 · Salud y bienestar": "SDG 3 · Good health and well-being",
    "Orden de aviso": "Alert order",
    "Paso 1": "Step 1",
    "Paso 2": "Step 2",
    "Paso 3": "Step 3",
    "Paso 4": "Step 4",
    "Pausar": "Pause",
    "Personalización": "Personalization",
    "Personas": "People",
    "Personas elegidas": "Chosen people",
    "Por Telegram, a las personas que elige quien usa el collar. Si la primera no responde en 2 minutos, el aviso pasa a la siguiente. En un grupo familiar llegan solo las alertas: el resumen y la rutina van por chat privado a quien vos habilites.":
        "On Telegram, to the people chosen by whoever wears the pendant. If the first one doesn't answer within 2 minutes, the alert moves on to the next. A family group gets only the alerts: the summary and the routine go by private chat to the people you allow.",
    "Por aire hasta el collar, firmada y con vuelta atrás": "Over the air to the pendant, signed and with rollback",
    "Preguntas": "Questions",
    "Privacidad": "Privacy",
    "Producto": "Product",
    "Proyecto": "Project",
    "Proyecto de estudiantes de la UAI en la Huawei ICT Competition 2026-2027. No es un dispositivo médico.": "A UAI student project in the Huawei ICT Competition 2026-2027. Not a medical device.",
    "Quien lo usa": "The wearer",
    "Quien lo usa decide si lo usa, cuándo lo pausa y quién ve qué.": "The wearer decides whether to use it, when to pause it and who sees what.",
    "Quien usa el collar es la dueña o el dueño de sus datos. Decide quién recibe las alertas y quién ve su rutina, y puede cambiarlo cuando quiera. Si necesita ayuda para decidir, la decisión sigue siendo suya.":
        "The person who wears the pendant owns their data. They decide who receives the alerts and who sees their routine, and can change it whenever they want. If they need help deciding, the decision is still theirs.",
    "Quién lo ve": "Who sees it",
    "Quién recibe las alertas, quién ve tu rutina y cuándo pausar el collar (los permisos los cambiás desde el panel; sumar un contacto nuevo todavía lo hace el equipo con vos).":
        "Who receives the alerts, who sees your routine and when to pause the pendant (you change permissions from the panel; adding a new contact is still done by the team with you).",
    "Qué registra": "What it records",
    "Radio, sin WiFi": "Radio, no WiFi",
    "Receptor": "Receiver",
    "Reconoce movimientos bruscos": "Recognizes sudden movements",
    "Recordatorios": "Reminders",
    "Reglas": "Rules",
    "Repositorio": "Repository",
    "Reproducir": "Play",
    "Residencias": "Care homes",
    "Resuelto": "Resolved",
    "Revisa antes de avisar": "Checks before alerting",
    "Revisión en la nube": "Cloud check",
    "Saber cuándo hace falta ir, sin mirar todo el día.": "Know when you need to go, without watching all day.",
    "Saber quién va": "Know who's going",
    "Seguir con tu vida a tu manera, y que si te caés alguien se entere.": "Keep living your life your way, and if you fall, someone will know.",
    "Segunda IA": "Second AI",
    "Segunda revisión": "Second check",
    "Sensor de movimiento": "Motion sensor",
    "Si la primera persona no responde en 2 minutos, el aviso pasa a la siguiente.": "If the first person doesn't answer within 2 minutes, the alert moves on to the next.",
    "Si las reglas confirman la caída, el collar avisa enseguida, si hay Internet en la casa. Si dudan, un segundo disparador le pasa la señal a la IA que corre en el collar.":
        "If the rules confirm the fall, the pendant alerts right away, if the home has Internet. If they are unsure, a second trigger hands the signal to the AI running on the pendant.",
    "Si nadie responde en 2 minutos, avisa a la siguiente persona": "If nobody answers within 2 minutes, it alerts the next person",
    "Siente el movimiento 100 veces por segundo. Decide en el momento con reglas y con su propia IA. Tiene un botón para pedir ayuda.":
        "It senses movement 100 times per second. It decides on the spot with rules and its own AI. It has a button to ask for help.",
    "Sin GPS": "No GPS",
    "Sin cámara": "No camera",
    "Sin cámaras en las habitaciones": "No cameras in the rooms",
    "Sin cámaras, micrófono ni GPS": "No cameras, microphone or GPS",
    "Sin cámaras, micrófono ni GPS. Registra movimiento, y solo lo ven las personas que vos autorizás.": "No cameras, microphone or GPS. It records movement, and only the people you authorize can see it.",
    "Sin micrófono": "No microphone",
    "Sin métricas de actividad. Antes de ofrecerlo, consulta regulatoria (ANMAT).": "No activity metrics. Before offering it, a regulatory consultation (ANMAT).",
    "Sin pantallas": "No screens",
    "Solo alertas": "Alerts only",
    "Solo las personas que elige quien usa el collar. Las alertas urgentes y el detalle de la rutina son permisos separados. Los permisos se cambian desde el panel web; los datos están en Huawei Cloud (San Pablo, Brasil) y todavía no se borran solos: los borramos a pedido. Objetivo: 90 días.":
        "Only the people chosen by the wearer. Urgent alerts and routine details are separate permissions. Permissions are changed from the web panel; the data are on Huawei Cloud (São Paulo, Brazil) and are not deleted automatically yet: we delete them on request. Goal: 90 days.",
    "Solo las personas que vos elegís, y podés cambiarlas cuando quieras. Los datos están en Huawei Cloud, en San Pablo (Brasil). Todavía no se borran solos: si pedís tus datos o que los borremos, lo hacemos. Objetivo: borrarlos a los 90 días.":
        "Only the people you choose, and you can change them whenever you want. The data are on Huawei Cloud, in São Paulo (Brazil). They are not deleted automatically yet: if you ask for your data or for us to delete it, we do. Goal: delete them after 90 days.",
    "Solo lo necesario": "Only what's needed",
    "Solo pasa si no empeora la detección": "It only passes if detection does not get worse",
    "Sombra": "Shadow",
    "Somos estudiantes de la Universidad Abierta Interamericana (UAI). NiceCatch nació como proyecto de investigación con el nombre GuardLife, presentado en CoNaIISI 2026, y hoy compite en la Huawei ICT Competition 2026-2027 (Innovation, Latinoamérica).":
        "We are students at Universidad Abierta Interamericana (UAI, Argentina). NiceCatch started as a research project called GuardLife, presented at CoNaIISI 2026, and now competes in the Huawei ICT Competition 2026-2027 (Innovation, Latin America).",
    "Su rutina, solo si Ana la comparte": "Her routine, only if Ana shares it",
    "Su rutina, solo si te la comparte": "Their routine, only if they share it with you",
    "Sí. Un toque corto al botón pausa o reanuda la detección, y podés dejar de usarlo cuando quieras. Mientras está pausado no detecta caídas.":
        "Yes. A short press of the button pauses or resumes detection, and you can stop using it whenever you want. While paused, it does not detect falls.",
    "TP4056: carga la batería por USB-C": "TP4056: charges the battery over USB-C",
    "Tecnología": "Technology",
    "Turnos y medicación, cargados desde el chat, para quien la persona elija.": "Appointments and medication, set up from the chat, for whoever the person chooses.",
    "Tus datos, tu decisión": "Your data, your decision",
    "Un asistente que dice cuándo no sabe": "An assistant that says when it doesn't know",
    "Un botón y una luz. Se aprende en unos minutos.": "One button and one light. You learn it in a few minutes.",
    "Un cuidador puede recibir solo alertas, sin ver la rutina.": "A caregiver can receive alerts only, without seeing the routine.",
    "Un resumen de actividad, solo si la persona lo autoriza.": "An activity summary, only if the person allows it.",
    "Un sensor de aceleración y giro, como el de los celulares, sigue el movimiento. No graba imágenes ni sonido. Si lo pausás, deja de medir.":
        "An acceleration and rotation sensor, like the one in phones, follows movement. It records no images or sound. If you pause it, it stops measuring.",
    "Un solo botón: mantenerlo 3 segundos pide ayuda; un toque corto pausa o reanuda la detección. Se carga por USB-C.":
        "A single button: hold it for 3 seconds to ask for help; a short press pauses or resumes detection. It charges over USB-C.",
    "Una caja chica, impresa en 3D, con cuatro piezas adentro. Animación sin audio armada por Matías Montiel a partir del diseño del prototipo. Las etiquetas del video están en español.":
        "A small 3D-printed case with four parts inside. Silent animation made by Matías Montiel from the prototype design. The video labels are in Spanish.",
    "Una placa enchufada que escucha al collar sin pasar por el WiFi y manda los avisos a la nube. Si no hay Internet, los guarda.":
        "A plugged-in board that listens to the pendant without going through WiFi and sends alerts to the cloud. If there is no Internet, it keeps them.",
    "Una red neuronal entrenada con MindSpore corre dentro del collar: si ve una caída, avisa aunque no haya Internet.":
        "A neural network trained with MindSpore runs inside the pendant: if it sees a fall, it alerts even without Internet.",
    "Una segunda IA revisa cada posible caída y avisa a las personas elegidas, en el orden elegido. Solo aprende de esos casos si quien usa el collar lo acepta.":
        "A second AI checks every possible fall and alerts the chosen people, in the chosen order. It only learns from those cases if the wearer agrees.",
    "Una segunda opinión en la nube": "A second opinion in the cloud",
    "Video": "Video",
    "Voluntario": "Voluntary",
    "Vos decidís": "You decide",
    "Vos elegís quién recibe los avisos": "You choose who gets the alerts",
    "datos ficticios": "fictitious data",
    "de las muertes por caídas en 2023 fueron de personas de 60 años o más. La OMS también recomienda ejercicios de equilibrio y fuerza: en ensayos redujeron las caídas un 23 %. NiceCatch no los reemplaza.":
        "of deaths from falls in 2023 were among people aged 60 or older. The WHO also recommends balance and strength exercises: in trials they reduced falls by 23%. NiceCatch does not replace them.",
    "de las personas de 90 años o más que se cayeron en un estudio en Inglaterra pasó una hora o más en el piso. Es una población específica, pero muestra por qué importa que alguien se entere.":
        "of people aged 90 or older who fell in a study in England spent an hour or more on the floor. It is a specific population, but it shows why it matters that someone finds out.",
    "detecta y pide ayuda": "detects and asks for help",
    "guarda si no hay red": "stores if there's no network",
    "llaman o van": "call or go",
    "personas en el mundo tendrá 60 años o más en 2030. Más vida, y más personas que eligen vivirla en su casa.":
        "people in the world will be 60 or older by 2030. Longer lives, and more people choosing to live them at home.",
    "reglas + IA + segundo disparador. Antes: 82,8 % con reglas + IA y 59,2 % solo con reglas. A cambio, las falsas alarmas en actividades cotidianas pasaron de 29 a 36. Son 14 voluntarios jóvenes en laboratorio: con personas mayores en su casa el resultado puede ser otro, y todavía no lo probamos.":
        "rules + AI + second trigger. Before: 82.8% with rules + AI and 59.2% with rules only. In exchange, false alarms in daily activities went from 29 to 36. These are 14 young volunteers in a lab: with older people at home the result may differ, and we have not tested it yet.",
    "revisa con otra IA": "checks with another AI",
    "y todavía no está conectada al collar. Tocá las secciones para recorrerla.": "and is not connected to the pendant yet. Tap the sections to explore it.",
    "¿Cómo llegan las alertas?": "How do alerts arrive?",
    "¿Cómo se carga el collar?": "How is the pendant charged?",
    "¿Funciona fuera de casa?": "Does it work away from home?",
    "¿Necesita Internet para funcionar?": "Does it need Internet to work?",
    "¿Puedo pausarlo o dejar de usarlo?": "Can I pause it or stop using it?",
    "¿Quién puede acceder a mis datos?": "Who can access my data?",
    "¿Qué información registra?": "What information does it record?",
    "¿Qué sucede si detecta una posible caída?": "What happens if it detects a possible fall?",
    "¿Reemplaza un servicio de emergencia?": "Does it replace an emergency service?",
    "¿Utiliza cámaras?": "Does it use cameras?",
}

if __name__ == "__main__":
    js = ("/* Textos en inglés de la landing que no pasan por T.en (generado por web/en_textos.py). */\n"
          "const EN_TEXTOS = " + json.dumps(EN, ensure_ascii=False, indent=0) + ";\n")
    (Path(__file__).parent / "en.js").write_text(js, encoding="utf-8")
    print(len(EN), "textos")
