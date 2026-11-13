'use strict';
/* SENKAIMON REBORN — backend (Node 18+, sin dependencias). Uso: ADMIN_PASSWORD="clave" node server.js
   Persistencia: data/db.json (cámbialo por PostgreSQL/Mongo al escalar). Imágenes: carpeta uploads/. */
const http=require('http'),fs=require('fs'),path=require('path'),crypto=require('crypto');
const PORT=process.env.PORT||3000,PASS=process.env.ADMIN_PASSWORD||'';
const SECRET=process.env.SECRET||crypto.randomBytes(32).toString('hex');
const DATA=path.join(__dirname,'data'),DBF=path.join(DATA,'db.json'),UP=path.join(__dirname,'uploads');
fs.mkdirSync(DATA,{recursive:true});fs.mkdirSync(UP,{recursive:true});
let db={settings:{whatsapp:'10000000000',email:'contacto@ejemplo.com',instagram:'',social:[],hours:'Lunes a sábado, 10:00–20:00',desc:'Tecnología y gaming con atención personalizada.',about:'SENKAIMON REBORN conecta a jugadores y entusiastas con hardware y servicios digitales confiables.'},products:[],orders:[],reviews:[]};
try{db={...db,...JSON.parse(fs.readFileSync(DBF,'utf8'))}}catch{}
const save=()=>{fs.writeFileSync(DBF+'.tmp',JSON.stringify(db,null,1));fs.renameSync(DBF+'.tmp',DBF)};
if(!PASS)console.warn('AVISO: define ADMIN_PASSWORD o el panel /admin no permitirá entrar.');

/* ---------- utilidades y seguridad ---------- */
const E=(m,c=400)=>Object.assign(new Error(m),{c});
const str=(v,m)=>String(v??'').trim().slice(0,m);
const sha=s=>crypto.createHash('sha256').update(s).digest();
const sign=s=>crypto.createHmac('sha256',SECRET).update(s).digest('hex');
const mkTok=()=>{const e=Date.now()+12*36e5;return e+'.'+sign(''+e)};
const okTok=t=>{const[e,s]=(t||'').split('.');return !!(e&&s&&+e>Date.now()&&s.length===64&&crypto.timingSafeEqual(Buffer.from(s),Buffer.from(sign(e))))};
const hits={};const limit=(k,max,ms)=>{const n=Date.now();hits[k]=(hits[k]||[]).filter(t=>n-t<ms);if(hits[k].length>=max)throw E('Demasiados intentos, espera un momento',429);hits[k].push(n)};
function saveImg(d){const m=/^data:image\/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$/.exec(d||'');if(!m)throw E('Imagen inválida');const b=Buffer.from(m[2],'base64');if(b.length>2e6)throw E('Imagen demasiado grande (máx. 2 MB)');const f=crypto.randomUUID()+'.'+(m[1]==='jpeg'?'jpg':m[1]);fs.writeFileSync(path.join(UP,f),b);return '/uploads/'+f}
const TYPES=['tech','topup','steam','key','other'];
function cleanP(b,id){const n=str(b.name,120),pr=+b.price;if(!n||!(pr>=0)||!TYPES.includes(b.type))throw E('Producto inválido: revisa nombre, precio y tipo');
  const im=str(b.img,500);if(im&&!/^(https:\/\/|\/uploads\/)/.test(im))throw E('Imagen: usa una URL https o sube un archivo');
  const arr=v=>(Array.isArray(v)?v:[]).map(x=>str(x,80)).filter(Boolean).slice(0,20),g=str(b.game,60),fl=arr(b.fields);
  return{id,type:b.type,cat:str(b.cat,60),brand:str(b.brand,60),name:n,price:Math.round(pr*100)/100,stock:!!b.stock,feat:!!b.feat,desc:str(b.desc,300),specs:arr(b.specs),...(im&&{img:im}),...(g&&{game:g}),...(fl.length&&{fields:fl})}}

/* ---------- rutas ---------- */
const R=[];const on=(m,p,f,a)=>R.push({m,a,f,re:new RegExp('^'+p.replace(/:(\w+)/g,'(?<$1>[^/]+)')+'$')});
const PUB=['whatsapp','email','instagram','hours','desc','about'];
on('GET','/api/config',()=>({...Object.fromEntries(PUB.map(k=>[k,db.settings[k]])),social:db.settings.social}));
on('GET','/api/products',()=>db.products);
on('GET','/api/reviews',()=>db.reviews.filter(r=>r.status==='aprobada').map(({n,s,c,p,d})=>({n,s,c,p,d})).sort((a,b)=>b.d-a.d));
on('POST','/api/orders',({body,ip})=>{limit('o'+ip,10,36e5);
  const items=Array.isArray(body.items)?body.items.slice(0,50):[];if(!items.length)throw E('El pedido está vacío');
  let total=0;const lines=items.map(i=>{const p=db.products.find(x=>x.id===i.id),q=Math.floor(+i.q);
    if(!p||!p.stock)throw E('Producto no disponible: '+str(i.id,40));if(!(q>=1&&q<=99))throw E('Cantidad inválida');
    const data={};for(const f of p.fields||[]){const v=str(i.data?.[f],60);if(!v)throw E(`Falta "${f}" en ${p.name}`);data[f]=v}
    total+=Math.round(p.price*100)*q;return{id:p.id,name:p.name,price:p.price,q,data}}); // precios siempre del servidor
  const o={id:String(1001+db.orders.length),date:Date.now(),customer:str(body.customer,60),notes:str(body.notes,300),items:lines,total,status:'nuevo'};
  db.orders.push(o);save();return{id:o.id,total}});
on('POST','/api/reviews',({body,ip})=>{limit('r'+ip,5,36e5);
  const n=str(body.n,30),c=str(body.c,500),s=Math.floor(+body.s);if(n.length<2||c.length<10||!(s>=1&&s<=5))throw E('Datos de opinión inválidos');
  db.reviews.push({id:crypto.randomUUID().slice(0,8),n,s,c,p:body.p?saveImg(body.p):'',d:Date.now(),status:'pendiente'});save();return{ok:true}});
// --- administración (requiere token) ---
on('POST','/api/admin/login',({body,ip})=>{limit('l'+ip,8,9e5);
  if(!PASS||!crypto.timingSafeEqual(sha(String(body.password||'')),sha(PASS)))throw E('Contraseña incorrecta',401);return{token:mkTok()}});
on('POST','/api/admin/products',({body})=>{const id=(str(body.name,40).toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'')||'p')+'-'+crypto.randomUUID().slice(0,4);
  const p=cleanP(body,id);db.products.push(p);save();return p},1);
on('PUT','/api/admin/products/:id',({body,g})=>{const i=db.products.findIndex(p=>p.id===g.id);if(i<0)throw E('No existe',404);db.products[i]=cleanP(body,g.id);save();return db.products[i]},1);
on('DELETE','/api/admin/products/:id',({g})=>{db.products=db.products.filter(p=>p.id!==g.id);save();return{ok:true}},1);
on('POST','/api/admin/upload',({body})=>({url:saveImg(body.data)}),1);
on('GET','/api/admin/orders',()=>[...db.orders].reverse(),1);
on('PATCH','/api/admin/orders/:id',({body,g})=>{const o=db.orders.find(x=>x.id===g.id);if(!o||!['nuevo','confirmado','pagado','entregado','cancelado'].includes(body.status))throw E('Dato inválido');o.status=body.status;save();return o},1);
on('GET','/api/admin/reviews',()=>[...db.reviews].reverse(),1);
on('PATCH','/api/admin/reviews/:id',({body,g})=>{const r=db.reviews.find(x=>x.id===g.id);if(!r||!['aprobada','rechazada','pendiente'].includes(body.status))throw E('Dato inválido');r.status=body.status;save();return r},1);
on('DELETE','/api/admin/reviews/:id',({g})=>{db.reviews=db.reviews.filter(r=>r.id!==g.id);save();return{ok:true}},1);
on('PUT','/api/admin/config',({body})=>{for(const k of PUB)if(body[k]!==undefined)db.settings[k]=str(body[k],k==='about'?600:200);
  if(Array.isArray(body.social))db.settings.social=body.social.map(x=>[str(x[0],30),str(x[1],200)]).filter(x=>x[0]&&/^https:\/\//.test(x[1])).slice(0,8);
  if(!/^\d{8,15}$/.test(db.settings.whatsapp))throw E('WhatsApp: solo dígitos con código de país');save();return db.settings},1);

/* ---------- servidor HTTP + estáticos ---------- */
const MIME={'.html':'text/html; charset=utf-8','.jpg':'image/jpeg','.png':'image/png','.webp':'image/webp'};
const serve=(res,f)=>fs.readFile(f,(e,d)=>{if(e){res.writeHead(404);return res.end('No encontrado')}res.writeHead(200,{'Content-Type':MIME[path.extname(f)]||'application/octet-stream','X-Content-Type-Options':'nosniff'});res.end(d)});
http.createServer(async(req,res)=>{
  const p=new URL(req.url,'http://x').pathname;
  const send=(c,o)=>{res.writeHead(c,{'Content-Type':'application/json','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(o))};
  try{
    if(req.method==='GET'&&!p.startsWith('/api/'))
      return p==='/'?serve(res,path.join(__dirname,'index (1).html')):p==='/admin'?serve(res,path.join(__dirname,'admin.html')):p.startsWith('/uploads/')?serve(res,path.join(UP,path.basename(p))):(res.writeHead(404),res.end('No encontrado'));
    const r=R.find(x=>x.m===req.method&&x.re.test(p));if(!r)return send(404,{error:'No existe'});
    if(r.a&&!okTok((req.headers.authorization||'').replace('Bearer ','')))return send(401,{error:'No autorizado'});
    let body={};if(req.method!=='GET'&&req.method!=='DELETE'){const ch=[];let n=0;for await(const c of req){n+=c.length;if(n>4e6)throw E('Cuerpo demasiado grande',413);ch.push(c)}const s=Buffer.concat(ch).toString();body=s?JSON.parse(s):{}}
    send(200,await r.f({body,g:p.match(r.re).groups||{},ip:req.socket.remoteAddress}));
  }catch(e){send(e.c||(e instanceof SyntaxError?400:500),{error:e.c?e.message:e instanceof SyntaxError?'JSON inválido':'Error interno'});if(!e.c&&!(e instanceof SyntaxError))console.error(e)}
}).listen(PORT,()=>console.log('SENKAIMON REBORN en http://localhost:'+PORT+'  ·  panel: /admin'));
