// Run with node tests/barriers.test.js. No browser, package installation or network is needed.
"use strict";
const assert=require("node:assert/strict");
const deny = () => { process.exitCode=1; assert.fail("Offline I/O forbidden"); };
const net = require("node:net");
net.connect=net.createConnection=net.Socket.prototype.connect=net.Server.prototype.listen=deny;
for (const mod of ["node:http", "node:https"]) {
  const protocol=require(mod);
  protocol.request=protocol.get=deny;
}
globalThis.fetch=deny;
const child=require("node:child_process");
for (const name of ["exec","execFile","spawn","fork","execSync","execFileSync","spawnSync"]) child[name]=deny;
const {rules,config,termsFrom,analyze,decide}=require("../static/barriers.js");
let count=0;
function screen(p,id,expected,detail,terms=[]){
  const choice=config({ids:id?[id]:[],terms});
  assert.equal(decide(analyze(p,detail,choice.ids),choice).state,expected,JSON.stringify([p,id,terms]));
  count++;
}
for(const r of rules){
  screen({title:"Item",[r.flags[0]]:"是"},r.id,"excluded");
  screen({title:"Item",[r.flags[0]]:"false"},r.id,"unmatched");
  screen({title:"Item"},r.id,"excluded",{[r.flags[0]]:true});
}
screen({title:"Dog chew toy"},"toy","unmatched");
screen({title:"儿童积木"},"toy","excluded");
screen({title:"Toy storage bin"},"toy","review");
screen({title:"Manual pump, no batteries required"},"electric","unmatched");
screen({title:"Battery storage case"},"electric","review");
screen({title:"USB powered lamp"},"electric","excluded");
screen({title:"Container",item_form:"gel"},"liquid","excluded");
screen({title:"Holder",battery_type:"AA"},"electric","excluded");
screen({title:"Green book"},"magnet","unmatched",{is_magnetic:"0"});
screen({title:"B012345678",asin:"B012345678"},"food","review");
screen({title:"Brush"},null,"excluded",null,termsFrom("ＢＲＵＳＨ，brush"));
screen({title:"Paintbrush"},null,"unmatched",null,["brush"]);
screen({title:"旅行水壶"},null,"excluded",null,["水壶"]);
screen({title:"Toy"},null,"off");
console.log("PASS barrier checks:",count,"categories:",rules.length);
