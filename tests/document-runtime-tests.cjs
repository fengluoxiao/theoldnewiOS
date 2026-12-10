// Local algorithm evidence only; the same contract runs in native iOS27 JSC.
const fs=require('fs'),vm=require('vm'),path=require('path');
const root=path.resolve(__dirname,'..'),context=vm.createContext({console});
for(const name of ['runtime/src/frameworks/private_media/dom/xmldom.js','runtime/src/frameworks/private_media/document_runtime.js','scripts/native-probes/document_contract.js'])
    vm.runInContext(fs.readFileSync(path.join(root,name),'utf8'),context,{filename:name});
console.log('Local XML DOM/event/adoption/navigation contract passed; not an iOS application result.');
