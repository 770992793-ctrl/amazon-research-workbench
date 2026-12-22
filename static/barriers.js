"use strict";
/*
 * Local product screening, not a certification decision.
 * Only explicit attributes and title/category evidence are inspected. A broad or
 * conflicting signal stays reviewable; every decision retains the evidence used.
 */
const ProductBarriers=(()=>{
  const rules=[
    {
      id:"toy", label:"玩具 / 婴童", help:"儿童玩具、婴儿用品、幼儿用品。核对适用年龄与产品用途。",
      flags:["is_toy","is_children","is_baby"],
      strong:/\b(?:toys?|playsets?|playmats?|play mats?|play doh|toy cars?|play tents?|toy blocks?|stuffed toys?|teddy bears?|baby rattles?|rattles?|dolls?|dollhouses?|teethers?|pacifiers?|stuffed animals?|action figures?|building blocks?|sensory play|fidget (?:cubes?|spinners?|stones?)|baby products?|baby gyms?|baby bath|bassinets?|strollers?|toddler[s]?|infants?|newborns?|kids?|children|child|babies|baby|ages? (?:[1-9]|1[012])(?: years?)?)\b|玩具|积木|早教|过家家|儿童拼图|玩偶|宝宝爬行垫|婴儿|婴童|婴幼儿|儿童|幼儿|宝宝|奶嘴|安抚牙胶|毛绒公仔|娃娃屋/,
      soft:/\b(?:nursery|youth|playroom|puzzles?|board games?|girls?|boys?|plush|junior)\b|童趣|亲子|少儿|学生用|拼图|娃娃/,
      ignore:/\b(?:toyota|toy story|baby (?:blue|pink|shower|grand|spinach|carrots?)|(?:pet|dog|cat|puppy|kitten|parrot|bird|rabbit|hamster) (?:chew |squeaky |interactive |plush )?toys?|not (?:a |an )?toy|not (?:intended )?for (?:children|kids))\b|非玩具|非儿童用品|成人用品|(?:宠物|猫咪?|狗狗?|犬用|鹦鹉)玩具/g,
      accessory:/\b(?:toys? (?:storage|organizers?|bins?|box(?:es)?|chests?|shelves|shelf|bags?|baskets?)|(?:organizer|storage|bins?|baskets?) for (?:kids |children s )?toys?|toys? for (?:cats?|dogs?|pets?|puppies)|(?:cat|dog|pet|puppy) supplies|(?:pet|cat|dog|puppy|kitten) (?:chew |interactive |plush )?toys?)\b|玩具(?:箱|柜|架|收纳)|(?:猫|狗|宠物)用/,
      override:/\b(?:for kids|for children|toddler|for babies|ages? \d+)\b|适用年龄|幼儿专用/
    },
    {
      id:"electric", label:"带电 / 电池", help:"插电、充电、电池供电、电子设备。核对电源、电芯和无线功能。",
      flags:["is_electric","has_battery","lithium_battery","batteries_required","wireless_device"],
      strong:/\b(?:electric(?:al|ally)?|electronics?|electrically operated|batter(?:y|ies)|rechargeable|recharging|battery operated|li ion|li po|lithium|lithiumion|power banks?|usb (?:c )?(?:powered|charging|rechargeable|chargers?|fans?|lamps?|lights?|hubs?|adapters?|ports?|devices?)|(?:ac|dc|usb) powered|(?:aaa?|cr2032) powered|power supplies|power strips?|table lamps?|desk lamps?|smart plugs?|power inverters?|charging stations?|charging docks?|portable projectors?|remote controlled|remote controls?|fitness trackers?|hair straighteners?|electric toothbrushes?|electric kettles?|security cameras?|digital cameras?|essential oil diffusers?|powered by (?:usb|ac|dc)|chargers?|bluetooth|wi fi|wifi|wireless (?:earbuds?|headphones?|chargers?|speakers?|mouse|keyboard|microphones?|cameras?)|solar powered|motorized|corded|cordless|plug in|mains powered|power adapter|leds?|night lights?|flashlights?|smartwatches?|earbuds?|headphones?|humidifiers?|air purifiers?|hair dryers?|air fryers?|vacuum cleaners?|digital (?:clock|timer|thermometer|scale)s?|robot vacuums?|\d{2,5} ?mah|\d{2,3} ?(?:v|volts?) (?:ac|dc))\b|锂(?:离子)?电|带电|插电|电池|电芯|充电|供电|电动|电子产品|电子表|电子秤|电筒|灯带|电源线|电暖|电磁炉|电蚊|智能手表|智能插座|插线板|投影仪|蓝牙|无线耳机|电热|电源适配器|小夜灯|台灯|电器|加湿器|吹风机|充电宝|插座|遥控车|太阳能灯|电风扇|电机驱动/,
      soft:/\b(?:usb|wireless|digital|powered|smart devices?|lighting|lamps?|light bulbs?|fans?|motor|remote control|sensors?|solar|electronics accessories|switches|headsets?)\b|电子|数码|无线|灯具|智能设备|遥控|太阳能|发光|电源|电线|适配器/,
      ignore:/\b(?:non electric(?:al)?|no (?:electricity|power|batter(?:y|ies))(?: (?:needed|required))?|battery (?:free|less)|without electricity|not electric|electric blue|led by|hand powered)\b|不带电|无电池(?:设计)?|无需(?:供电|电源|电池|充电|用电)|非电动|非电器|不用电|手动免充电/g,
      accessory:/\b(?:batter(?:y|ies)|chargers?|electric toothbrush|electric guitar|air fryer|hair dryer|headphones?|earbuds?|led (?:light strips?|light|strip)s?|vacuum cleaner|power bank|phone|smartwatch|laptop|usb (?:c )?cables?|electronics?|iphone|ipad|cell phone|remote controls?|wireless mouse|wireless keyboard|tablet) (?:storage |organizer |travel |carrying )?(?:box(?:es)?|bags?|cases?|organizers?|holders?|stands?|covers?|pouches?|racks?|mounts?|liners?|straps?|clips?|protectors?|trays?|baskets?|skins?)\b|\b(?:case|bag|holder|stand|cover|organizer|liner|replacement filter|protector) for (?:an? |the )?(?:aaa? batteries|electric|batteries|battery|led|rechargeable|wireless|bluetooth|air fryer)\b|(?:电池|电动牙刷|充电器|耳机|吹风机|电动剃须刀|电源|电子设备|遥控器|智能手表)(?:整理|收纳|保护|支架|挂架|架子|盒|包|壳|套)/,
      override:/\b(?:built in (?:battery|charger|led)|usb powered|batteries required|includes? batteries|rechargeable battery|battery operated|with (?:a )?(?:charger|led light|charging port))\b|内置电池|需装电池|充电功能/
    },
    {
      id:"liquid", label:"液体 / 膏体", help:"液体、油剂、乳液、凝胶、膏体等。空容器与配件单列复核。",
      flags:["is_liquid","contains_liquid","is_gel"],
      strong:/\b(?:liquids?|fluid[s]?|gels?|creams?|paste[s]?|lotions?|serums?|shampoos?|conditioners?|perfumes?|colognes?|essential oils?|oils?|fragrance refills?|reed diffuser refills?|liquid refills?|shaving foam|toilet cleaner|detergents?|sanitizers?|inks?|spray cleaners?|disinfectant sprays?|cleaning sprays?|tinctures?|syrups?|ointments?|mouthwash|toothpaste|nail polish|body wash|hand soap|dish soap|dishwashing soap|cleaning solution|disinfectant spray|hair spray|paint thinner|ink refills?|liquid glue|super glue|eye drops|hand sanitizer|spray paint|sunscreen|eau de parfum|balms?|e liquids?)\b|液体|溶液|乳液|凝胶|膏体|洗发水|洗发露|沐浴露|精华液|精油|润滑油|护理油|香水|指甲油|喷雾剂|牙膏|面霜|洗衣液|清洁液|清洁剂|护手霜|乳霜|滴眼液|墨水|胶水|漱口水|洗手液|防晒霜|软膏|发胶|洗洁精|甲油胶|身体乳|洁面乳|沐浴液|化妆水|清洁喷雾|精华乳|消毒液|洗衣凝珠|油漆|滴眼剂|眼药水|胶状液|香氛液|香薰液/,
      soft:/\b(?:sprays?|mist|mousse|adhesive|paint|cleaners?|shower foam|solvents?|fl oz|resin)\b|喷雾|喷剂|乳状|涂料|油漆|树脂|液态/,
      ignore:/\b(?:liquid free|non liquids?|without liquids?|no liquids?|gel free|oil free|liquid silicone(?: rubber)?|liquid crystal|liquid capacity|liquid measure|liquid tight|liquid proof|solid perfume|solid soap|ink pens?|gel pens?|gel (?:cushion|pad|seat)s?|memory foam gel|cream (?:color|coloured|colorway|white)|ice cream|oil rubbed bronze|oil painting|oil filters?|oil pans?|air conditioners?|conditioner bars?|shampoo bars?)\b|不含液体|非液体|无液体|液[态体]硅胶|液晶|中性笔|油画|奶油色|空调|固体香水/g,
      accessory:/\b(?:empty|refillable|travel bottles?|dispensers?|atomizers?|pump bottles?|bottle caps?|bottle brushes?|silicone bottles?|containers? for|holders?|storage (?:bag|case|rack)|(?:essential )?oil diffusers?|oil sprayers?|oil cruets?|measuring cups?|spray bottles?|perfume trays?|soap dishes?|liquid soap (?:pumps?|bottles?)|ink pads?|shampoo brushes?|serum bottles?|lotion bottles?|tank for|fuel lines?)\b|空瓶|空罐|分装瓶|按压瓶|喷雾瓶|喷壶|收纳架|置物架|皂液器|瓶盖|替换泵头|精油扩香机|油壶|油瓶|香水瓶|洗手液瓶|香薰机|沐浴露瓶|液体容器|液体量杯|液体分配器/,
      override:/\b(?:pre filled|prefilled|filled with|includes? (?:liquid|shampoo|lotion|oil|serum|soap|perfume)|with (?:liquid|shampoo|lotion|soap|perfume|serum) included)\b|已灌装|(?<!不)含液体|附赠精油/
    },
    {
      id:"spray",label:"喷雾 / 压力罐",help:"气雾剂、加压喷罐、压缩气体。核对推进剂与运输条件。",
      flags:["is_aerosol","is_pressurized"],
      strong:/\b(?:aerosol[s]?|compressed (?:air|gas)|pressurized cans?|gas canisters?|butane|propane|spray paints?|hair spray|cooking spray|deodorant spray|co2 cartridges?)\b|气雾剂|气溶胶|加压罐|压力罐|压缩气体|喷漆罐|气罐|发胶喷雾/,
      soft:/\b(?:mist|spray|canned air)\b|喷雾|喷剂|喷罐/,
      ignore:/\bnon aerosol\b|非气雾剂/g,
      accessory:/\b(?:empty|refillable|spray bottles?|can holders?|can racks?)\b|空瓶|空罐|喷雾瓶|罐架/
    },
    {
      id:"magnet",label:"磁铁 / 磁性制品",help:"含磁铁、强磁、小磁珠的商品。核对磁体是否可拆卸。",
      flags:["has_magnet","is_magnetic"],
      strong:/\b(?:magnets?|magnetic|neodymium|rare earth magnets?|magnetized)\b|磁铁|强磁|磁性|磁吸|磁石|磁珠|钕铁硼|磁力/,
      soft:/\b(?:magsafe|magnet compatible)\b|适配磁吸|导磁/,
      ignore:/\b(?:non magnetic|magnet free|without magnets?|no magnets?)\b|无磁性|不带磁|无磁铁|不含磁铁|非磁性/g
    },
    {
      id:"food",label:"食品 / 补充剂",help:"可食用产品、饮品、膳食补充剂和宠物口服产品。核对原料、标签和保质期。",
      flags:["is_food","is_supplement"],
      strong:/\b(?:dietary supplements?|supplements?|vitamins?|multivitamins?|gummies|capsules?|protein powder|protein bars?|probiotics?|fish oil|baby food|dog food|cat food|pet food|dog treats?|cat treats?|breakfast cereals?|granola|snacks?|groceries|grocery(?: and | )gourmet food|coffee beans?|ground coffee|tea bags?|beverages?|energy drinks?|candy|chocolate bars?|herbal teas?)\b|保健食品|食品饮料|零食|膳食补充|营养补充|维生素|益生菌|蛋白粉|软糖|鱼油|胶囊|冲剂|奶粉|代餐|咖啡豆|茶叶|宠物食品|猫粮|狗粮|宠物零食/,
      soft:/\b(?:edible|ingestible|nutrition|food products?|herbal|nutritional|gourmet|flavored)\b|可食用|保健品|营养品|食品类/,
      accessory:/\b(?:containers?|storage|dispensers?|holders?|molds?|racks?|organizers?|box(?:es)?|jars?|scoops?|bowls?|feeders?|bags? for)\b|收纳|容器|罐子|药盒|模具|喂食器|储粮桶/
    },
    {
      id:"contact",label:"食品接触",help:"餐具、杯壶、保鲜容器、烘焙器具和直接处理食物的工具。核对材料与用途。",
      flags:["food_contact"],
      strong:/\b(?:food contact|food containers?|food storage (?:containers?|bags?|jars?)|lunch box(?:es)?|bento box(?:es)?|water bottles?|drinking (?:cups?|glasses?|straws?)|tumblers?|mugs?|dinnerware|tableware|utensils?|cutlery|flatware|cookware|bakeware|spatulas?|cutting boards?|chopping boards?|baking mats?|ice cube trays?|silicone (?:baking |candy )?molds?|measuring cups?|sippy cups?|feeding bottles?|baby bottles?|mixing bowls?|air fryer liners?)\b|食品接触|餐具|厨房用具|厨具|饭盒|保鲜盒|保鲜袋|水杯|水壶|奶瓶|餐盘|筷子|勺子|砧板|菜板|锅铲|烘焙模具|吸管|保温杯|咖啡杯|餐厨具/,
      soft:/\b(?:food grade|kitchen tools?|baking|food storage|serveware|lunch bags?)\b|食品级|烘焙|餐厨|厨用/,
      accessory:/\b(?:racks?|organizers?|stands?|holders?|cases?|cleaning brushes?|sleeves?)\b|杯套|收纳|支架|置物架/
    },
    {
      id:"cosmetic",label:"美妆 / 个护",help:"面部、身体、口腔、头发护理及彩妆产品。区分内容物与工具。",
      flags:["is_cosmetic","cosmetics"],
      strong:/\b(?:cosmetics?|lipstick|lip gloss|mascara|eyeliner|eyeshadow|blush|skin care|skincare|moisturizers?|facial cleanser|face masks?|face cream|body lotion|serums?|shampoo|hair conditioner|body wash|hair dye|perfume|deodorants?|sunscreen|toothpaste|mouthwash|nail polish|lip balms?|makeup remover)\b|彩妆|化妆品|护肤|面膜|面霜|精华液|口红|唇膏|香水|防晒|洗发|染发|沐浴露|身体乳|牙膏|漱口水|美甲胶|指甲油/,
      soft:/\b(?:makeup|personal care|beauty products?|hair care)\b|美妆|个护|个人护理|美发/,
      accessory:/\b(?:brushes|brush|bag|bags|cases?|organizers?|storage|holders?|empty|bottles?|refillable|dispensers?|mirrors?)\b|收纳|化妆包|分装瓶|空瓶|化妆刷|工具架/
    },
    {
      id:"medical",label:"医疗 / 检测",help:"医疗器械、检测用品和带有诊疗用途描述的商品。核对预期用途。",
      flags:["is_medical","medical_device"],
      strong:/\b(?:medical devices?|medical equipment|blood pressure monitors?|blood glucose|glucometers?|pulse oximeters?|nebulizers?|hearing aids?|diagnostic (?:kits?|tests?)|pregnancy tests?|clinical thermometers?|first aid kits?|surgical masks?|wound dressings?|contact lenses?)\b|医疗器械|医用|血压计|血糖仪|血氧仪|助听器|体温计|诊断试剂|检测剂|隐形眼镜|雾化器|创口贴|伤口敷料/,
      soft:/\b(?:medical|therapy|therapeutic|pain relief|orthopedic|sterile|health monitors?|thermometers?|test kits?)\b|医疗|治疗|康复|理疗|缓解疼痛|无菌|试纸/,
      accessory:/\b(?:cases?|covers?|organizers?|carrying bags?|stands?)\b|保护壳|收纳包|收纳盒/
    },
    {
      id:"chemical",label:"化学品 / 胶黏剂",help:"清洁剂、胶水、树脂、溶剂和有危险品属性的商品。核对配方与运输资料。",
      flags:["is_hazmat","is_chemical","flammable"],
      strong:/\b(?:chemicals?|flammable|hazardous materials?|bleach|disinfectants?|pesticides?|herbicides?|insecticides?|repellents?|solvents?|resins?|epoxy|super glues?|liquid glues?|adhesive glues?|glue sticks?|glue gel|cyanoacrylate|detergents?|cleaning solutions?|drain cleaners?|pool treatments?|hand sanitizers?|alcohol wipes?|paint thinner|spray paint)\b|危险品|化学品|易燃|清洁剂|消毒剂|消毒液|杀虫剂|驱虫剂|溶剂|树脂|环氧胶|胶水|强力胶|漂白剂|去污剂|除草剂|洗衣液|洗洁精/,
      soft:/\b(?:glue|adhesives?|paint|cleaning supplies|sealants?)\b|涂料|油漆|粘合剂|胶黏剂|密封剂/,
      ignore:/\b(?:non flammable|not flammable|chemical free|non hazardous)\b|非易燃|不易燃|非危险品/g,
      accessory:/\b(?:molds?|trays?|racks?|holders?|empty|storage|containers?|dispensers?|bottles?)\b|模具|空瓶|收纳|置物架/
    }
  ];
  const byId=new Map(rules.map(r=>[r.id,r]));
  const common=["toy","electric","liquid"];
  const normal=v=>String(v??"").normalize("NFKC").toLowerCase().replace(/[\u200b-\u200d\ufeff]/g,"").replace(/[^\p{L}\p{N}]+/gu," ").trim();
  const yes=v=>v===true||v===1||/^(?:true|yes|y|1|是|有|含有|带电|含电池|含液体|需要)$/i.test(String(v??"").trim());
  function config(value){
    const keys=new Set(Array.isArray(value?.ids)?value.ids:[]);
    const terms=Array.isArray(value?.terms)?value.terms:[];
    const clean=terms.filter(s=>typeof s==="string").map(normal).filter(Boolean);
    return {ids:rules.filter(r=>keys.has(r.id)).map(r=>r.id),terms:[...new Set(clean)],strict:value?.strict===true};
  }
  function termsFrom(text){
    return config({terms:String(text).split(/[\n,，;；、]+/)}).terms;
  }
  function keyword(text,term){
    if(!text.includes(term))return false;
    if(!/^[\da-z ]+$/i.test(term))return true;
    return (" "+text+" ").includes(" "+term+" ");
  }
  const descriptions={toy:"玩具或婴童用途",electric:"电源或电池",liquid:"内容物形态",spray:"喷雾包装",magnet:"磁性部件",food:"是否可食用",contact:"接触食物的部件",cosmetic:"是否含护理成分",medical:"宣称用途",chemical:"成分与包装"};
  const fieldNames={
    is_toy:"玩具",is_children:"儿童产品",is_baby:"婴童产品",is_electric:"带电",has_battery:"含电池",
    lithium_battery:"含锂电池",batteries_required:"需要电池",wireless_device:"无线设备",
    is_liquid:"液体",contains_liquid:"含液体",is_gel:"凝胶或膏体",is_aerosol:"气雾剂",is_pressurized:"压力容器",
    has_magnet:"含磁铁",is_magnetic:"带磁",is_food:"食品",is_supplement:"补充剂",food_contact:"食品接触",
    is_cosmetic:"化妆品",cosmetics:"化妆品",is_medical:"医用",medical_device:"医疗器械",is_hazmat:"危险品",
    is_chemical:"化学品",flammable:"易燃"
  };
  function analyze(p,detail,ids){
    const title=normal(p.title),leaf=normal(p.category);
    const category=normal([p.category,p.category_path,p.top_category,detail?.category_path,detail?.top_category].filter(Boolean).join(" "));
    const form=normal([p.item_form,p.power_source,p.product_type,p.battery_type,detail?.item_form,detail?.power_source,detail?.product_type,detail?.battery_type].filter(Boolean).join(" "));
    const power=normal(p.power_source||detail?.power_source);
    const shape=normal(p.item_form||detail?.item_form);
    const battery=normal(p.battery_type||detail?.battery_type);
    const hits=[];
    const sources=[["属性",form],["标题",title],["类目",category]];
    for(const rule of rules){
      if(ids&&!ids.includes(rule.id))continue;
      const flag=rule.flags.find(f=>yes(p[f])||yes(detail?.[f]));
      if(flag){
        hits.push({id:rule.id,strong:true,why:"属性「"+fieldNames[flag]+"」为是"});continue;
      }
      if(rule.id==="electric"&&/^(?:aaa?|aaa? batter(?:y|ies)|cr\d{4}|li ion|li ?po|lithium ?ion|alkaline|lithium metal|ni ?mh|锂离子电池|碱性电池)$/.test(battery)){
        hits.push({id:rule.id,strong:true,why:"电池类型「"+battery+"」"});continue;
      }
      if(rule.id==="electric"&&/^(?:ac|dc|usb(?: c)?|ac dc|corded electric|solar|mains|插电式|市电|交流电|直流电|太阳能)$/.test(power)){
        hits.push({id:rule.id,strong:true,why:"供电方式「"+power+"」"});continue;
      }
      if(rule.id==="liquid"&&/^(?:液|液态|凝露|乳状|膏状|啫喱|乳膏|啫喱状|乳液状|凝胶状|liquid|gel|paste|lotion|cream)$/.test(shape)){
        hits.push({id:rule.id,strong:true,why:"产品形态「"+shape+"」"});continue;
      }
      let maybe=null;
      for(const [field,original] of sources){
        if(!original)continue;
        const text=rule.ignore?original.replace(rule.ignore," "):original;
        // Generic electronics departments contain many passive cases and cables.
        const specific=field==="类目"&&rule.id==="electric"?text.replace(/\b(?:electronics|electrical)\b/g," "):text;
        const hard=rule.strong.exec(specific);
        const match=hard||rule.soft?.exec(text)||(rule.id==="electric"&&/\b(?:electronics|electrical)\b/.exec(text));
        if(!match)continue;
        const accessory=field!=="属性"&&rule.accessory?.test(title+" "+leaf)&&!rule.override?.test(title);
        const why=field+"「"+match[0]+"」";
        if(hard&&!accessory){maybe={id:rule.id,strong:true,why};break;}
        if(!maybe)maybe={id:rule.id,strong:false,why:why+(accessory?"，需区分本体与配件":"，需确认"+descriptions[rule.id])};
      }
      if(maybe)hits.push(maybe);
    }
    const missing=(!title||title===normal(p.asin)||/^(?:n a|unknown|暂无|无标题|未知)$/.test(title))?
      "缺少可用商品标题":!/[a-z\u3400-\u9fff]/.test(title)?"标题缺少可识别的中英文名称":null;
    return {sources,hits,missing};
  }
  function decide(analysis,selection){
    if(!selection.ids.length&&!selection.terms.length)return {state:"off",reasons:[]};
    const selected=analysis.hits.filter(h=>selection.ids.includes(h.id));
    const strong=selected.filter(h=>h.strong);
    const reasons=selected.map(h=>byId.get(h.id).label+" · "+h.why);
    let word=false;
    for(const term of selection.terms){
      const found=analysis.sources.find(([,text])=>keyword(text,term));
      if(found){word=true;reasons.push("自定义词 · "+found[0]+"「"+term+"」");}
    }
    if(strong.length||word)return {state:"excluded",reasons};
    if(analysis.missing)reasons.push(analysis.missing);
    return {state:reasons.length?"review":"unmatched",reasons};
  }
  return {rules,byId,common,config,termsFrom,analyze,decide};
})();
if(typeof module!=="undefined"&&module.exports)module.exports=ProductBarriers;

