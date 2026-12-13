# Clave de aprobación de NiceCatch (Windows)

Quien aprueba versiones (Magalí) genera su clave UNA vez. La privada nunca sale de su computadora (y una copia en
un pendrive guardado). La pública se comparte: va al collar y a FunctionGraph.

## 1. Instalar Python (si no lo tenés)
1. Bajá Python 3.12 de https://www.python.org/downloads/windows/ y en el instalador tildá **"Add python.exe to PATH"**.
2. Abrí **PowerShell** y verificá:  `py --version`

## 2. Instalar la librería de firmas
```
py -m pip install cryptography
```

## 3. Generar la clave
En PowerShell, dentro de esta carpeta (`Descargas\nicecatch-aprobacion`):
```
py generar_clave.py
```
- Crea `%USERPROFILE%\NiceCatch-clave\aprobacion_privada.pem` (PRIVADA: no la subas, no la mandes, no la pegues).
- Se niega a guardarla dentro de un repositorio o de una carpeta de OneDrive/Drive/Dropbox.
- Imprime la clave **pública** en base64: pegala en el chat. Con eso actualizo FunctionGraph
  (`NICECATCH_APPROVAL_PUBKEY`) y el firmware (`model_pubkey.h`).
- Copiá la carpeta `NiceCatch-clave` a un pendrive y guardalo. Si la clave se pierde, no se pueden aprobar
  versiones nuevas (hay que crear otra y volver a cargar la pública en el collar y la función).

## 4. Aprobar una versión (cuando una candidata pase la compuerta vigente y la sombra)
1. Bajá de OBS `modelarts/registro/vN/manifest.json` y `cnn.json` a una carpeta, p. ej. `Descargas\vN`.
2. `py aprobar.py --carpeta "$env:USERPROFILE\Downloads\vN" --version vN --por "Magalí Bolivar Cruz" --nota "motivo"`
3. Revisá las reglas que muestra y escribí SI para firmar.
4. Subí a OBS `modelarts/registro/vN/`: `aprobacion.json`, `aprobacion.sig`, `paquete_vN.ncm`.

Hoy **v3 no se puede aprobar**: fue evaluada con la compuerta anterior (sin la regla pareada ni la anticolapso).
La primera candidata aprobable será la que pase la compuerta vigente (v4).
