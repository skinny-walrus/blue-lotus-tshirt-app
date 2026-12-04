const virtues={
metta:{name:'Loving-kindness',print:'Loving\nkindness',pali:'Mettā',meaning:'An inclusive wish for the well-being of ourselves and others, offered without asking for anything in return.',practice:'Pause before your next conversation. Silently wish the other person well, then listen with care.',phrase:'May all beings be well.'},
karuna:{name:'Compassion',print:'Compassion',pali:'Karuṇā',meaning:'A caring response to suffering, with the wish to ease it. Compassion turns our attention toward someone who needs support.',practice:'Notice one person having a difficult day. Ask what would help, and offer something you can give.',phrase:'Let care become action.'},
mudita:{name:'Appreciative joy',print:'Appreciative\njoy',pali:'Muditā',meaning:'Taking genuine delight in the happiness and good fortune of others, without making their success a comparison with our own.',practice:'Celebrate someone’s good news today. Give them your full attention and let their happiness be enough.',phrase:'Make room for another’s joy.'},
upekkha:{name:'Equanimity',print:'Equanimity',pali:'Upekkhā',meaning:'An even, caring mind amid life’s changes. Equanimity supports compassion without becoming indifference.',practice:'When something unsettles you, take three breaths. Choose a thoughtful response to what you can influence.',phrase:'Meet change with a steady heart.'}
};
async function loadProductConfig() {
  try {
    const response = await fetch('/api/config');
    if (!response.ok) throw new Error('Product configuration unavailable');
    const config = await response.json();
    return config;
  } catch {
    return JSON.parse(document.getElementById('virtueProductConfig').textContent);
  }
}

const {colors: colorOptions, sizes, logo_styles: logoStyles, pricing} = await loadProductConfig();
const colors = Object.fromEntries(colorOptions.map(({name, ...details}) => [name, details]));
const products={metta:{name:'Mettā Loving-kindness',file:'metta-loving-kindness.png'},karuna:{name:'Karuṇā Compassion',file:'karuna-softer-heart.png'},karuna_crane:{name:'Karuṇā Compassion · Crane',file:'compassion-crane.png'},mudita:{name:'Muditā Joy',file:'mudita-joy.png'},upekkha:{name:'Upekkhā Equanimity',file:'upekkha-equanimity.png'},upekkha_koi:{name:'Upekkhā Equanimity – Koi',file:'upekkha-equanimity-koi.png'}};
products.metta_cap={name:'Mettā Loving-kindness Cap',file:'loving-kindness-cap.png',cap:true};
products.karuna_cap={name:'Karuṇā Compassion Cap',file:'compassion-cap.png',cap:true};
const selections={...virtues,metta_cap:{...virtues.metta},karuna_cap:{...virtues.karuna},upekkha_koi:{...virtues.upekkha,name:'Equanimity – Koi'},karuna_crane:{...virtues.karuna,name:'Compassion · Crane'}};
let state={virtue:'metta',color:'Gray',size:'M',side:'back',logoStyle:'printed'};
const $=id=>document.getElementById(id);
const artwork=$('mettaArt');
const chestLogo=$('chestLogo');
const printedLogo=chestLogo.getAttribute('src');
const embroideryLogo=logoStyles.find(style=>style.value==='embroidered')?.artwork_path;
const previewLayout=JSON.parse($('virtuePreviewLayout').textContent);
const mockupPhotos=JSON.parse($('virtueMockupPhotos').textContent);
const money=n=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(n/100);
let cart=[];try{const saved=JSON.parse(localStorage.getItem('blueLotusCart')||'[]');if(Array.isArray(saved))cart=saved.filter(x=>x&&typeof x.breed==='string'&&(Object.values(products).some(p=>p.cap&&p.name===x.breed)?x.color==='Stone'&&x.size==='One size fits all':Object.hasOwn(colors,x.color)&&sizes.includes(x.size))&&Number.isInteger(x.quantity)&&x.quantity>=1&&x.quantity<=10)}catch{}
function quantity(){return Number($('quantity').value)}
function priceFor(size, logoStyle){
 return pricing.base_cents
   +(size==='2XL'?pricing['2xl_surcharge_cents']:0)
   +(logoStyle==='embroidered'?pricing.embroidery_surcharge_cents:0);
}
function update(){
 const cap=Boolean(products[state.virtue]?.cap);
 const v=selections[state.virtue],c=colors[state.color],front=state.side==='front';
 $('virtue').value=state.virtue;$('productName').textContent=v.name+(cap?' Cap':' Tee');$('previewTitle').textContent=v.name+' · '+(cap?'Stone':state.color);
 $('meaning').textContent=v.meaning;$('practice').textContent=v.practice;$('pali').textContent=v.pali+' / '+v.name;
 $('printName').textContent=v.print;$('printName').style.whiteSpace='pre-line';$('printPali').textContent=v.pali;$('printPhrase').textContent=v.phrase;
 $('shirt').className='shirt '+state.side;
 const product=products[state.virtue];
 const logoStyle=cap?'printed':state.logoStyle;
 const embroideredFront=front&&logoStyle==='embroidered';
 $('logoStyleOption').hidden=cap||!embroideryLogo;
 $('logoStyle').value=state.logoStyle;
 chestLogo.classList.toggle('is-embroidered',embroideredFront);
 if(!cap){
  const printedView=previewLayout[state.color]?.[product?.name]?.[state.side];
  const view=printedView&&embroideredFront?{...printedView,artwork_path:embroideryLogo}:printedView;
  $('garment').alt=state.color+' shirt '+state.side;
  const photo=front&&embroideryLogo?null:mockupPhotos[state.color]?.[product?.name]?.[state.side];
  if(!applyPrintfulPreview($('shirt'),view,state.side,photo)){
   const channels=c.hex.slice(1).match(/../g).map(h=>parseInt(h,16)/220);
   $('garmentTintMatrix').setAttribute('values',channels.flatMap(v=>[.2126*v,.7152*v,.0722*v,0,0]).concat([0,0,0,1,0]).join(' '));
   $('garment').src=c.colorized_templates
     ? '/static/'+(state.side==='front'?c.image:c.back_image)
     : '/static/garment-ivory.png';
   if(c.colorized_templates){
    $('shirt').classList.add('single');
    $('shirt').style.aspectRatio='1';
   }
   $('garment').style.filter=state.color==='Ivory'||c.colorized_templates?'none':'url(#garmentTint)';
   chestLogo.src=embroideredFront?embroideryLogo:printedLogo;
   if(product)artwork.src='/static/previews/'+product.file.replace(/\.png$/,'.webp');
  }
  if(product)artwork.alt=product.name+' artwork and blessing';
 }
 $('chestLogo').hidden=!front;$('printArea').hidden=front||Boolean(product);artwork.hidden=front||!product;$('placement').textContent=front?'Front · Bhante Sujatha logo on wearer’s left chest':product?'Back · '+v.pali+' artwork':'Back · Planned virtue artwork placement';
 $('frontButton').setAttribute('aria-pressed',String(front));$('backButton').setAttribute('aria-pressed',String(!front));
 const unitPrice=priceFor(cap?'One size fits all':state.size,logoStyle);
 $('price').textContent=money(unitPrice);
 const available=Boolean(product),valid=$('quantity').checkValidity();$('addButton').disabled=!available||!valid;$('addButton').textContent=available?'Add to cart · '+money(unitPrice*(valid?quantity():1)):'Artwork coming soon';$('availability').textContent=available?'Shipping and tax will be confirmed by email. No payment is collected here.':'This virtue’s artwork is still in development.';
 $('capFrame').hidden=!cap;$('capFrame').dataset.design=state.virtue;$('capPreview').hidden=!cap;$('shirt').hidden=cap;
 $('capPreview').src=cap?'/static/'+product.file+'?v=correct-scale':'';$('capPreview').alt=cap?v.name+' cap in Stone':'';
 document.querySelector('.toggle').hidden=cap;
 $('logoCaption').hidden=cap;
 document.querySelector('.product-info').textContent=cap?'Stone cap · One size fits all':'Comfort Colors® garment-dyed cotton. Virtue artwork on the back. Bhante Sujatha logo on the heart side.';
 $('colors').hidden=cap;$('sizes').hidden=cap;
 $('capColor').hidden=!cap;$('capSize').hidden=!cap;
 if(cap)$('placement').textContent='Front · '+v.name+' cap';
 document.querySelectorAll('[data-color]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.color===state.color)));
 document.querySelectorAll('[data-size]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.size===state.size)));
}
for(const [id,parent,text] of [['capColor','colors','Stone'],['capSize','sizes','One size fits all']]){const label=document.createElement('p');label.id=id;label.textContent=text;label.hidden=true;$(parent).after(label)}
for(const {name,hex} of colorOptions){const b=document.createElement('button');b.type='button';b.dataset.color=name;b.title=name;b.setAttribute('aria-label',name);const swatch=document.createElement('i');swatch.style.background=hex;swatch.setAttribute('aria-hidden','true');const label=document.createElement('small');label.textContent=name;b.append(swatch,label);b.onclick=()=>{state.color=name;update()};$('colors').append(b)}
for(const size of sizes){const b=document.createElement('button');b.type='button';b.dataset.size=size;b.textContent=size;b.onclick=()=>{state.size=size;update()};$('sizes').append(b)}
Object.entries(virtues).forEach(([key,v],i)=>{const card=document.createElement('article');card.className='virtue-card';card.innerHTML=`<span class="virtue-number">0${i+1}</span><h3>${v.name}</h3><span class="pali">${v.pali}</span><p>${v.meaning}</p><button type="button">Explore ${v.name.toLowerCase()} ↗</button>`;card.querySelector('button').onclick=()=>{state.virtue=key;state.side='back';update();$('virtue').focus({preventScroll:true});document.querySelector('.product').scrollIntoView({block:'start'})};$('virtueCards').append(card)});
$('logoStyle').onchange=event=>{
 state.logoStyle=event.target.value;
 state.side='front';
 update();
};
 $('virtue').onchange=e=>{state.virtue=e.target.value;update()};$('frontButton').onclick=()=>{state.side='front';update()};$('backButton').onclick=()=>{state.side='back';update()};$('quantity').oninput=update;
for(const [id,step] of [['quantityDown',-1],['quantityUp',1]])$(id).onclick=()=>{const current=quantity();$('quantity').value=Math.max(1,Math.min(10,(Number.isFinite(current)?current:1)+step));update()};update();
function saveCart(){try{localStorage.setItem('blueLotusCart',JSON.stringify(cart));return true}catch{$('cartMessage').textContent='Your browser could not save the cart. Please allow local storage and try again.';return false}}
function renderCart(){
 $('cartCount').textContent=cart.reduce((n,x)=>n+x.quantity,0);$('cartItems').replaceChildren();
 if(!cart.length)$('cartItems').textContent='Your cart is empty. Choose a shirt to begin.';
 cart.forEach((item,index)=>{const row=document.createElement('article');row.className='cart-item';const detail=document.createElement('div'),name=document.createElement('strong'),info=document.createElement('p');name.textContent=item.breed+(item.breed.endsWith(' Cap')?'':' Tee');info.textContent=item.color+' · '+item.size+(Object.hasOwn(item,'logo_style')?' · '+(item.logo_style==='embroidered'?'Embroidered':'Printed'):'')+' · Qty '+item.quantity+' · '+money(priceFor(item.size,item.logo_style)*item.quantity);detail.append(name,info);const remove=document.createElement('button');remove.type='button';remove.textContent='Remove';remove.setAttribute('aria-label','Remove '+item.breed+' '+item.color+' '+item.size);remove.onclick=()=>{cart.splice(index,1);saveCart();renderCart()};row.append(detail,remove);$('cartItems').append(row)});
 $('subtotal').textContent=money(cart.reduce((n,x)=>n+priceFor(x.size,x.logo_style)*x.quantity,0));$('checkoutButton').disabled=!cart.length;
}
$('addButton').onclick=()=>{
 if(!products[state.virtue]||!$('quantity').reportValidity())return;
 const product=products[state.virtue];
 const item={
  breed:product.name,
  color:product.cap?'Stone':state.color,
  size:product.cap?'One size fits all':state.size,
  quantity:quantity(),
 };
 if(!product.cap)item.logo_style=state.logoStyle;
 item.unit_price_cents=priceFor(item.size,item.logo_style);
 const same=cart.find(x=>x.breed===item.breed&&x.color===item.color&&x.size===item.size&&(x.logo_style??'printed')===(item.logo_style??'printed'));
 if(same&&same.quantity+item.quantity>10){$('cartMessage').textContent='You can add up to 10 of the same shirt. Adjust the quantity in your cart first.';return}
 if(!same&&cart.length>=20){$('cartMessage').textContent='Your cart can contain up to 20 selections.';return}
 const previous=JSON.stringify(cart);if(same)same.quantity+=item.quantity;else cart.push(item);
 if(!saveCart()){cart=JSON.parse(previous);return}renderCart();$('cartMessage').textContent='Added to your cart.';$('cartDialog').showModal();
};
$('cartOpen').onclick=()=>{renderCart();$('cartDialog').showModal()};$('cartClose').onclick=()=>$('cartDialog').close();$('checkoutButton').onclick=()=>{if(cart.length&&saveCart())location.href='/checkout'};renderCart();
if(document.modelContext?.registerTool){try{Promise.resolve(document.modelContext.registerTool({name:'configure_virtue_preview',description:'Change the virtue shirt preview. Does not place or submit an order.',inputSchema:{type:'object',properties:{virtue:{type:'string',enum:Object.keys(selections)},color:{type:'string',enum:Object.keys(colors)},size:{type:'string',enum:sizes},side:{type:'string',enum:['front','back']}},additionalProperties:false},annotations:{readOnlyHint:false,untrustedContentHint:false},execute(input){if(!input||typeof input!=='object'||Array.isArray(input))throw Error('Invalid configuration');for(const [k,v] of Object.entries(input)){const allowed={virtue:Object.keys(selections),color:Object.keys(colors),size:sizes,side:['front','back']}[k];if(!allowed?.includes(v))throw Error('Invalid '+k)}state={...state,...input};update();return {...state,orderSubmitted:false}}})).catch(()=>{})}catch{}}
