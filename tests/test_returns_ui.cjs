// Run with Node.js: node tests/test_returns_ui.cjs
// Executes the real returns script using a small DOM test double; no browser needed.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
function element(value = '') {
  return {value, textContent:'', disabled:false, dataset:{}, handlers:{}, children:[],
    classList:{add(){},remove(){}},focus(){},replaceChildren(){this.children=[]},
    append(child){this.children.push(child)},addEventListener(type,fn){this.handlers[type]=fn}};
}
const script = fs.readFileSync(require('node:path').join(__dirname,'../static/js/returns.js'),'utf8');
function setup(invoice=false) {
  const ids={};
  for(const key of ['returnForm','returnError','refundAmount','returnSubtotal','refundSubmit','returnSearchResults','returnProductId','selectedMedicine','returnProductName','returnStock']) ids[key]=element();
  const lines=invoice?[element('0')]:[];
  if(invoice){lines[0].dataset={paidCents:'25000',sold:'3',returned:'1'};lines[0].max='2';}
  else {ids.returnSearch=element();ids.returnQty=element('1');}
  const context={document:{getElementById:key=>ids[key]||null,querySelectorAll:()=>lines,createElement:()=>element()},
    window:{addEventListener(){}},clearTimeout(){},setTimeout(fn){context.pending=fn;},
    fetch:async()=>({ok:true,json:async()=>[{id:1,name:'Demo',unit:'Piece',stock_qty:2,selling_price:72.5}]})};
  vm.runInNewContext(script,context);
  return {ids,lines,context};
}
(async()=>{
  let {ids,context}=setup();
  ids.returnSearch.value='Demo';ids.returnSearch.handlers.input();await context.pending();
  ids.returnSearchResults.children[0].handlers.click();
  assert.equal(ids.refundAmount.value,'72.50');
  ids.returnQty.value='2';ids.returnQty.handlers.input();
  assert.equal(ids.returnSubtotal.textContent,'Rs. 145.00');assert.equal(ids.refundAmount.value,'145.00');
  ids.refundAmount.value='140';ids.refundAmount.handlers.input();
  ids.returnQty.value='1';ids.returnQty.handlers.input();assert.equal(ids.refundAmount.value,'140');
  ids.returnQty.value='2';ids.returnQty.handlers.input();assert.equal(ids.refundAmount.value,'140');
  ids.returnSearch.value='other';ids.returnSearch.handlers.input();
  assert.equal(ids.returnSubtotal.textContent,'Rs. 0.00');assert.equal(ids.returnProductId.value,'');
  let prevented=false;ids.returnForm.handlers.submit({preventDefault(){prevented=true}});assert(prevented);
  const inv=setup(true);inv.lines[0].value='1';inv.lines[0].handlers.input();
  assert.equal(inv.ids.refundAmount.value,'83.34');
  inv.lines[0].value='2';inv.lines[0].handlers.input();assert.equal(inv.ids.refundAmount.value,'166.67');
  inv.lines[0].value='3';inv.lines[0].handlers.input();assert.equal(inv.ids.refundAmount.value,'');
  console.log('PASS: real returns.js automatic value, custom cash preservation, stale selection, validation, invoice cent allocation.');
})().catch(e=>{console.error(e);process.exit(1)});
