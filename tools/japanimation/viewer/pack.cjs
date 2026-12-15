// Pack local static GLB geometry and Three.js into an offline page.
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const [source, output, title = '3D Viewer'] = process.argv.slice(2);
if (!source || !output || !output.endsWith('.html')) {
  throw Error('Usage: node pack.cjs input.glb output.html [title]');
}
const original = fs.readFileSync(source);
if (original.toString('ascii', 0, 4) !== 'glTF' || original.readUInt32LE(4) !== 2 ||
    original.readUInt32LE(8) !== original.length || original.toString('ascii', 16, 20) !== 'JSON') {
  throw Error('Expected a GLB 2.0 file');
}
const gltf = JSON.parse(original.toString('utf8', 20, 20 + original.readUInt32LE(12)));
for (const item of [...(gltf.buffers || []), ...(gltf.images || [])]) {
  if (item.uri && !item.uri.startsWith('data:')) throw Error('Embed external resources before packing');
}
if (!gltf.meshes?.length || gltf.skins?.length || gltf.animations?.length ||
    gltf.meshes.some(m => m.primitives.some(p => p.targets || (p.mode ?? 4) !== 4))) {
  throw Error('Export a static triangle mesh without animation, skins or morphs');
}
const modules = path.resolve(__dirname, '../../../build/preview/node_modules');
const esbuild = require(require.resolve('esbuild', { paths: [__dirname, path.dirname(modules)] }));
const bundled = esbuild.buildSync({
  entryPoints: [path.join(__dirname, 'viewer.js')], nodePaths: [modules], bundle: true,
  write: false, minify: true, platform: 'browser', format: 'iife', target: 'es2020', legalComments: 'inline'
});
const three = require.resolve('three', { paths: [__dirname, path.dirname(modules)] });
const license = fs.readFileSync(path.resolve(path.dirname(three), '../LICENSE'), 'utf8');
const escaped = title.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const html = fs.readFileSync(path.join(__dirname, 'shell.html'), 'utf8')
  .replace('__MODEL__', () => zlib.gzipSync(original).toString('base64'))
  .replace('__JS__', () => bundled.outputFiles[0].text.replace(/<\/script/gi, '<\\/script'))
  .replace('__LICENSE__', () => license)
  .replaceAll('__TITLE__', () => escaped);
fs.writeFileSync(output, html, { flag: 'wx' });
