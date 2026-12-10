// Reproducible CommonJS packaging; this does not evaluate vendor/app sources.
const fs=require('fs'),path=require('path'),crypto=require('crypto');
const root=path.resolve(process.argv[2]),destination=path.resolve(process.argv[3]);
const pkg=JSON.parse(fs.readFileSync(path.join(root,'package.json'),'utf8'));
if(pkg.name!=='@xmldom/xmldom'||pkg.version!=='0.9.12')throw Error('Unexpected DOM source');
const license=fs.readFileSync(path.join(root,'LICENSE'),'utf8');
let source='/* @xmldom/xmldom 0.9.12\n'+license+'\n*/\nvar ONDOM=(function(modules){var cache={};function load(name){if(cache[name])return cache[name].exports;var m={exports:{}};cache[name]=m;modules[name](m,m.exports,function(spec){if(spec.indexOf("./")!==0)throw new Error("Unsupported DOM import: "+spec);return load(spec.slice(2)+".js");});return m.exports;}return load("index.js");})({\n';
const files=fs.readdirSync(path.join(root,'lib')).filter(n=>n.endsWith('.js')).sort();
source+=files.map(name=>JSON.stringify(name)+':function(module,exports,require){\n'+fs.readFileSync(path.join(root,'lib',name),'utf8')+'\n}').join(',\n')+'\n});\n';
fs.mkdirSync(destination,{recursive:true});fs.writeFileSync(path.join(destination,'xmldom.js'),source);fs.writeFileSync(path.join(destination,'LICENSE'),license);
fs.writeFileSync(path.join(destination,'provenance.json'),JSON.stringify({package:pkg.name,version:pkg.version,license:pkg.license,source:'https://www.npmjs.com/package/@xmldom/xmldom/v/0.9.12',sha256:crypto.createHash('sha256').update(source).digest('hex'),modules:files},null,2)+'\n');
console.log('Packaged standards DOM:',files.length,'modules;',Buffer.byteLength(source),'bytes');
