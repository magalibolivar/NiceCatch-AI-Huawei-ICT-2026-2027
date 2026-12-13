import { copyFileSync, lstatSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const source = fileURLToPath(new URL('../../web/', import.meta.url));
const destination = fileURLToPath(new URL('./dist/', import.meta.url));
const publicFiles = ['index.html', 'app.js', 'en.js', '_headers'];
const noBackend = [
  ['Una red neuronal entrenada con MindSpore corre dentro del collar: si ve una caída, avisa aunque no haya Internet.',
   'Una red neuronal entrenada con MindSpore corre dentro del collar y detecta posibles caídas sin Internet.',
   'A neural network trained with MindSpore runs inside the pendant and can detect possible falls offline.'],
  ['Una placa enchufada que escucha al collar sin pasar por el WiFi y manda los avisos a la nube. Si no hay Internet, los guarda.',
   'El receptor escucha al collar por radio. Si se corta Internet, guarda temporalmente los avisos mientras siga encendido. Telegram necesita Internet.',
   'The receiver listens to the pendant over radio. If the internet goes down, it temporarily queues alerts while it stays powered on. Telegram needs an internet connection.'],
  ['Cuatro piezas que trabajan juntas. Si se corta Internet, el collar sigue detectando y el receptor guarda los avisos importantes hasta que vuelve la conexión. Si el collar se apaga, se queda sin batería o se aleja del receptor, no puede avisar.',
   'Cuatro piezas trabajan juntas. Sin Internet, el collar sigue detectando y el receptor encendido guarda temporalmente los avisos. Los envía al volver la conexión. Si el collar se apaga, se queda sin batería o se aleja del receptor, no puede avisar.',
   'Four pieces work together. Without internet, the pendant still detects falls and the powered receiver temporarily queues alerts. It sends them when connectivity returns. If the pendant turns off, runs out of battery or moves out of range, it cannot send alerts.'],
  ['Las personas elegidas reciben los avisos por Telegram y responden con un toque. El panel web muestra los datos reales a quien la persona habilita; se publica en las próximas semanas.',
   'Las personas elegidas reciben los avisos por Telegram y responden con un toque. En esta página podés recorrer la demo del panel con datos ficticios.',
   'The chosen people receive alerts on Telegram and can respond with one tap. On this site you can explore a dashboard demo using fictional data.'],
];

const read = (name) => {
  const path = join(source, name);
  if (!lstatSync(path).isFile()) throw new Error('Expected a regular file: ' + name);
  return readFileSync(path, 'utf8');
};
let html = read('index.html');
let english = read('en.js');
const accessLink = /<a\b[^>]*\bhref=["']\/panel\/?["'][^>]*>[\s\S]*?<\/a>/gi;
html = html.replace(accessLink, '');
if (/\bhref\s*=\s*["']\/panel\b/i.test(html) || !html.includes('href="#panel"')) {
  throw new Error('Check the private panel links and keep the public demo.');
}
for (const [oldText, newText, translation] of noBackend) {
  const key = JSON.stringify(oldText);
  if (!html.includes(oldText) || !english.includes(key + ':')) {
    continue; // Editable source changed; preserve its current wording and translation.
  }
  html = html.replaceAll(oldText, newText);
  const lines = english.split(/\r?\n/);
  english = lines.map((line) => line.trimStart().startsWith(key + ':')
    ? JSON.stringify(newText) + ': ' + JSON.stringify(translation) + ',' : line).join('\n');
}
const allowed = /^(?!\.)[\w.-]+\.(?:avif|webp|png|jpe?g|gif|mp4|webm|woff2|ico)$/i;
const assetsPath = join(source, 'assets');
const assets = readdirSync(assetsPath, { withFileTypes: true });
for (const file of assets) {
  const path = join(assetsPath, file.name);
  if (!file.isFile() || !allowed.test(file.name) || lstatSync(path).size > 25 * 1024 ** 2) {
    throw new Error('Asset needs review before publishing: ' + file.name);
  }
}
const publicDir = join(destination, 'assets');
mkdirSync(publicDir, { recursive: true });
if (!lstatSync(destination).isDirectory() || !lstatSync(publicDir).isDirectory()) {
  throw new Error('Expected regular output directories.');
}
const checkOutput = (path, names) => {
  if (readdirSync(path, { withFileTypes: true }).some((e) => !e.isFile() || !names.includes(e.name))) {
    throw new Error('Unexpected item in the deploy output: ' + path);
  }
};
const rootNames = readdirSync(destination, { withFileTypes: true });
if (rootNames.some((e) => e.name === 'assets' ? !e.isDirectory() : !e.isFile() || !publicFiles.includes(e.name))) {
  throw new Error('Unexpected item in the deploy output: ' + destination);
}
checkOutput(publicDir, assets.map((a) => a.name));

writeFileSync(join(destination, 'index.html'), html);
writeFileSync(join(destination, 'en.js'), english);
writeFileSync(join(destination, 'app.js'), read('app.js'));
writeFileSync(join(destination, '_headers'),
  '/*\n  X-Content-Type-Options: nosniff\n  X-Frame-Options: DENY\n  Referrer-Policy: strict-origin-when-cross-origin\n');
for (const asset of assets) copyFileSync(join(assetsPath, asset.name), join(publicDir, asset.name));
console.log('Ready to deploy: ' + (publicFiles.length + assets.length) + ' public landing files.');
