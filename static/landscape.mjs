// Layered hills, water and ink silhouettes for the player's background.
export function landscape(){
  let seed=879
  const rand=()=>((seed=seed*16807%2147483647)/2147483647)
  const pt=x=>Number(x.toFixed(1))
  const path=(d,fill,attrs='')=>'<path d="'+d+'" fill="'+fill+'" '+attrs+'/>'
  const grad=(id,a,b)=>'<linearGradient id="'+id+'" x2="0" y2="1"><stop stop-color="'+a+'"/><stop offset="1" stop-color="'+b+'"/></linearGradient>'
  let svg='<svg viewBox="0 0 1180 228" preserveAspectRatio="xMaxYMid slice" xmlns="http://www.w3.org/2000/svg"><defs>'+
     grad('sky','#7abaaa','#ffeca8')+grad('water','#8cc5a9','#276e63')+
     grad('m1','#6ba999','#b3d4b2')+grad('m2','#378878','#92bf9e')+grad('m3','#276e63','#5d9a7e')+
     '<linearGradient id="fade"><stop stop-color="#0f5044"/><stop offset=".48" stop-color="#10574b"/><stop offset=".58" stop-color="#155a4f" stop-opacity=".9"/><stop offset=".78" stop-color="#175d52" stop-opacity=".07"/><stop offset="1" stop-color="#155b4e" stop-opacity="0"/></linearGradient>'+
     '<radialGradient id="glow"><stop stop-color="#fff2b5" stop-opacity=".82"/><stop offset="1" stop-color="#ffe8a5" stop-opacity="0"/></radialGradient>'+
     '<filter id="grain"><feTurbulence baseFrequency=".72" numOctaves="3" stitchTiles="stitch"/></filter></defs>'+
     '<path fill="url(#sky)" d="M0 0h1180v228H0z"/><ellipse cx="966" cy="98" rx="219" ry="154" fill="url(#glow)"/><circle cx="966" cy="82" r="36" fill="#fff5c0"/>'
  for(let i=0;i<30;i++){
    let x=690+rand()*510,y=28+rand()*87
    svg+=path('M'+pt(x)+' '+pt(y)+'q'+pt(rand()*44)+' -5 '+pt(16+rand()*105)+' 0','#fff6ce','opacity=".14"')
  }
  function tree(x,y,h,col){
    let d='M0 0L-.022 .93L.022 .93Z'
    for(let j=1;j<=8;j++){
      const a=j*.1, w=.042+a*.17
      d+='M0 '+pt(a-.1)+'L'+(-w*(rand()*.6+.7)).toFixed(2)+' '+(a+.1)+'L0 '+a+'L'+(w*(rand()*.6+.7)).toFixed(2)+' '+(a+.1)+'Z'
    }
    return path(d,col,'transform="translate('+pt(x)+' '+pt(y-h)+') scale('+pt(h)+')"')
  }
  function hill(coords,fill,base,noise=1,trees=0){
    if(coords[0][0]<780)coords.unshift([408,coords[0][1]])
    let d='M'+coords[0][0]+' '+base, branches=''
    for(let i=1;i<coords.length;i++){
      const [x0,y0]=coords[i-1], [x1,y1]=coords[i]
      for(let x=x0;x<x1;x+=2){
        const y=y0+(y1-y0)*(x-x0)/(x1-x0)+noise*(Math.sin(x/8)*1.2+Math.cos(x/3)*.6+rand()*1.7)
        d+='L'+x+' '+pt(y)
        if(trees&&rand()>.55) branches+=tree(x,y+2,trees*(rand()+.28),fill)
      }
    }
    return branches+path(d+'L'+coords.at(-1)[0]+' '+base+'Z',fill)
  }
  svg+=hill([[530,61],[710,35],[753,40],[801,69],[856,87],[882,80],[942,109],[980,113],[1034,77],[1050,79],[1104,52],[1182,76]],'url(#m1)',160,1.4)
  svg+=hill([[590,52],[719,82],[755,72],[796,95],[817,97],[869,115],[918,121],[947,134],[1017,109],[1045,111],[1140,63],[1184,63]],'url(#m2)',165)
  svg+=hill([[569,80],[705,62],[754,105],[804,116],[842,129],[873,127],[930,149],[978,139],[1008,141],[1102,99],[1184,98]],'url(#m3)',170)
  svg+='<path d="M0 153H1180V228H0Z" fill="url(#water)"/>'
  for(let i=0;i<225;i++){
    const x=750+rand()*440, y=154+rand()*74
    svg+=path('M'+pt(x)+' '+pt(y)+'h'+pt(rand()*49)+'l-14 .8z',rand()>.4?'#e6f3cc':'#165346','opacity=".27"')
  }
  for(let i=0;i<52;i++){
    const y=153+rand()*68
    svg+=path('M'+pt(964+(rand()-.5)*(y-106))+' '+pt(y)+'h'+pt(rand()*24)+'l-9 .9z','#fff4b9','opacity=".7"')
  }
  svg+=hill([[615,85],[690,99],[748,128],[785,133],[853,149],[906,155]],'#266f62',156,1,7)
  svg+=hill([[983,156],[1035,138],[1075,125],[1118,96],[1184,92]],'#2a7160',158,.69,7)
  svg+=hill([[1031,173],[1071,163],[1093,155],[1134,144],[1184,115]],'#1c5a50',174,1,15)
  svg+=hill([[662,129],[730,134],[773,158],[838,170],[875,182]],'#185349',183,1,16)
  svg+=hill([[1077,230],[1111,204],[1168,181],[1185,180]],'#104337',242,1,31)
  for(const [x,h] of [[1152,90],[1141,67],[1178,130],[1121,46],[733,68],[783,55]])svg+=tree(x,x>1000?204:179,h,'#124b41')
  svg+=hill([[692,150],[773,179],[815,202],[857,212],[889,232]],'#103e37',240,1,14)
  for(const [x,y,s] of [[857,52,1],[882,42,.78],[903,59,.59],[1012,82,.56],[1023,75,.31],[840,64,.48]]){
    svg+=path('M-11-3Q-5-4 0 1Q4-5 10-6Q3-2 0 4Q-6-2-11-3','#1c5149','transform="translate('+x+' '+y+') scale('+s+')"')
  }
  svg+='<g transform="translate(1001 190)" fill="#174539"><path d="M-28-4Q-5 1 26-5L18 2L-18 3Z"/><path d="M-17-2Q-15-17 2-11L9-2Z"/><path d="M9-2l1-10 4-5 2 9 1 6z"/><circle cx="13" cy="-18" r="2"/><path d="M7-18l6-5 6 4z"/><path d="M11-12l19 20" stroke="#174539"/></g>'
  svg+='<path fill="url(#fade)" d="M0 0h1180v228H0z"/><path d="M0 0h1180v228H0z" filter="url(#grain)" opacity=".09" style="mix-blend-mode:soft-light"/></svg>'
  return svg
}
