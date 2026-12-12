// Shared by the interactive plate and the offline image exporter.
// One scratch GL context per document. No plate data survives between draws.
let engine

async function createEngine(wasm) {
  const bytes = wasm || await (await fetch('/iris-paper.wasm')).arrayBuffer()
  const { instance } = await WebAssembly.instantiate(bytes)
  const { memory, paper } = instance.exports
  const field = new Uint8Array(memory.buffer, paper(), 512 * 512 * 4)
  const surface = document.createElement('canvas')
  const gl = surface.getContext('webgl2', { antialias:false, depth:false })
  if (!gl) throw Error('WebGL 2 unavailable')
  surface.onwebglcontextlost = () => { engine = undefined }
  const program = gl.createProgram()
  function shader(type, source) {
    const s = gl.createShader(type)
    gl.shaderSource(s, source)
    gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s))
    gl.attachShader(program,s)
    gl.deleteShader(s)
  }
  shader(gl.VERTEX_SHADER, `#version 300 es
    out vec2 uv;
    void main(){
      vec2 p=vec2(gl_VertexID==1?2.:0.,gl_VertexID==2?2.:0.);
      uv=vec2(p.x,1.-p.y);
      gl_Position=vec4(2.*p-1.,0.,1.);
    }`)
  shader(gl.FRAGMENT_SHADER, `#version 300 es
    precision highp float;
    uniform sampler2D pigment, grain;
    uniform float wet;
    in vec2 uv;
    out vec4 color;
    void main(){
      vec2 size=vec2(textureSize(pigment,0));
      float unit=max(size.x,size.y)/1600.;
      vec4 f=texture(grain,uv*size/(512.*unit))-.5;
      vec2 p=uv+f.xy*(1.5+wet*11.)*unit/size;
      vec4 src=texture(pigment,p);
      vec4 spread=vec4(0.);
      float edge=0.;
      for(int i=0;i<12;i++){
        float a=float(i)*2.39996;
        vec2 ray=vec2(cos(a),sin(a))*sqrt(float(i)+1.);
        vec4 neighbor=texture(pigment,p+ray*unit*(.22+wet*(1.35+f.a))/size);
        spread+=neighbor;
        edge+=length(neighbor.rgb-src.rgb);
      }
      spread/=12.;
      vec4 wash=mix(src,spread,.08+wet*.57);
      // Keep transparency premultiplied, including on isolated strokes.
      vec3 density=wash.a-wash.rgb;
      float pool=min(.35,edge*.08)*wet;
      density*=1.+pool+wet*(f.a*.42+f.b*.19);
      vec3 rgb=wash.a-density+wash.a*(f.b*.11+f.a*.045);
      color=vec4(clamp(rgb,vec3(0.),vec3(wash.a)),wash.a);
    }`)
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  for (const [i,name] of ['pigment','grain'].entries()) {
    gl.activeTexture(gl.TEXTURE0+i)
    gl.bindTexture(gl.TEXTURE_2D,gl.createTexture())
    gl.uniform1i(gl.getUniformLocation(program,name),i)
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
    if (i) gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,512,512,0,gl.RGBA,gl.UNSIGNED_BYTE,field)
    else for (const side of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D,side,gl.CLAMP_TO_EDGE)
  }
  gl.activeTexture(gl.TEXTURE0)
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
  const wet = gl.getUniformLocation(program,'wet')
  return (ctx,source,value) => {
    const {width,height} = source
    if (surface.width !== width) surface.width=width
    if (surface.height !== height) surface.height=height
    gl.viewport(0,0,width,height)
    gl.uniform1f(wet,value)
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source)
    gl.drawArrays(gl.TRIANGLES,0,3)
    if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw Error('Painting surface unavailable')
    ctx.drawImage(surface,0,0)
  }
}

// SVG stays inert in an image, never attached to the page. Brushes build up
// translucent passes around the source path while leaving its geometry editable.
export async function paint(canvas, body, wasm = null) {
  const doc=new DOMParser().parseFromString(body,'image/svg+xml')
  const svg=doc.documentElement
  if (svg.localName !== 'svg') throw Error('Invalid SVG')
  const water=svg.getAttribute('data-paint')==='watercolor'
  const wet=Number(svg.getAttribute('data-wet') ?? .55)
  const strokes=svg.querySelectorAll('path[data-brush="wash"],path[data-brush="dry"]')
  if (strokes.length>4096) throw Error('Split the drawing into smaller plates')
  for (const path of strokes) {
    const width=Number(path.getAttribute('stroke-width'))
    if (!(width>0)) continue
    const dry=path.getAttribute('data-brush')==='dry'
    const group=doc.createElementNS(svg.namespaceURI,'g')
    group.setAttribute('opacity',path.getAttribute('opacity')||'1')
    for(let i=0;i<7;i++) {
      const pass=path.cloneNode(false)
      pass.removeAttribute('id')
      if (!pass.hasAttribute('stroke-linecap')) pass.setAttribute('stroke-linecap','round')
      pass.setAttribute('opacity',dry?'.58':'.108')
      pass.setAttribute('stroke-width',String(width*(dry?.071:.48+i*.11)))
      if(dry) {
        pass.setAttribute('transform','translate('+width*.054*(i-3)+' '+width*.128*(i-3)+') '+(path.getAttribute('transform')||''))
        pass.setAttribute('stroke-dasharray',width*(.4+i*.31)+' '+width*.16)
      }
      group.append(pass)
    }
    path.replaceWith(group)
  }
  svg.setAttribute('width',canvas.width)
  svg.setAttribute('height',canvas.height)
  const image=new Image()
  image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg))
  await image.decode()
  const ctx=canvas.getContext('2d')
  ctx.clearRect(0,0,canvas.width,canvas.height)
  if(!water) {ctx.drawImage(image,0,0);return}
  const source=document.createElement('canvas')
  source.width=canvas.width
  source.height=canvas.height
  source.getContext('2d').drawImage(image,0,0)
  engine ??= createEngine(wasm).catch(e=>{engine=undefined;throw e})
  const draw=await engine
  draw(ctx,source,Number.isFinite(wet)?Math.max(0,Math.min(1,wet)):.55)
}
