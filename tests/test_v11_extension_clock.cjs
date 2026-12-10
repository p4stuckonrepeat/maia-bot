const fs=require('node:fs'),vm=require('node:vm'),test=require('node:test'),assert=require('node:assert/strict');
const src=fs.readFileSync('extensions/tal-v11.user.js','utf8');
const body=src.slice(src.indexOf('  function readLiveClock('),src.indexOf('  async function analyze('));
function read(clock,control,explicit=null){
 const document={querySelector:s=>s.startsWith('.clock-')?(clock===null?null:{textContent:clock}):(control===null?null:{textContent:control,getAttribute:()=>explicit})};
 return vm.runInNewContext(body+'; JSON.stringify(readLiveClock("8/8/8/8/8/8/8/8 w - - 0 1"))',{document});
}
test('reads explicit remaining and increment, including fractions',()=>assert.deepEqual(JSON.parse(read('09:58.3','15 | 10')),{remaining_ms:598300,increment_ms:10000,age_ms:0}));
test('unknown increment and missing clock never become mode-derived data',()=>{assert.equal(read('01:00','Rapid'),'null');assert.equal(read(null,'3 + 2'),'null');assert.equal(read('01:99','3 + 2'),'null');});
test('supports hour clock and explicit millisecond increment',()=>assert.deepEqual(JSON.parse(read('1:02:03','', '3000')),{remaining_ms:3723000,increment_ms:3000,age_ms:0}));
