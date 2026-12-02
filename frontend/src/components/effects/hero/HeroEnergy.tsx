import { useEffect, useRef } from 'react'
import { atmosphere, liquid, vertex } from './lightShaders'
import './hero-energy.css'

function makeLayer(canvas: HTMLCanvasElement, source: string, transparent: boolean) {
  const gl = canvas.getContext('webgl', {
    alpha: transparent, antialias: false, depth: false, stencil: false,
    premultipliedAlpha: true, powerPreference: 'low-power',
  })
  if (!gl) return null
  const program = gl.createProgram()
  if (!program) return null
  for (const [type, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, source]] as const) {
    const shader = gl.createShader(type)
    if (!shader) { gl.deleteProgram(program); return null }
    gl.shaderSource(shader, code)
    gl.compileShader(shader)
    gl.attachShader(program, shader)
    gl.deleteShader(shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.warn('Hero lighting shader:', gl.getProgramInfoLog(program))
    gl.deleteProgram(program)
    return null
  }
  const buffer = gl.createBuffer()
  gl.useProgram(program)
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW)
  const position = gl.getAttribLocation(program, 'position')
  gl.enableVertexAttribArray(position)
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0)
  const uniform = (name: string) => gl.getUniformLocation(program, name)
  const time=uniform('uTime'), resolution=uniform('uResolution'), box=uniform('uBox')
  const mouse=uniform('uMouse'), reveal=uniform('uReveal'), radius=uniform('uRadius')
  return {
    resize(width: number, height: number, scale: number) {
      const w=Math.max(1,Math.round(width*scale)), h=Math.max(1,Math.round(height*scale))
      if (canvas.width!==w || canvas.height!==h) { canvas.width=w; canvas.height=h }
      gl.viewport(0,0,w,h)
      gl.uniform2f(resolution,width,height)
    },
    geometry(bounds: Float32Array, rounding: number) {
      gl.uniform4fv(box,bounds)
      gl.uniform1f(radius,rounding)
    },
    draw(seconds: number, x: number, y: number, strength: number) {
      gl.uniform1f(time,seconds)
      gl.uniform2f(mouse,x,y)
      gl.uniform1f(reveal,strength)
      gl.drawArrays(gl.TRIANGLES,0,3)
    },
    dispose() {
      gl.deleteBuffer(buffer)
      gl.useProgram(null)
      gl.deleteProgram(program)
    },
  }
}

export function HeroEnergy() {
  const fog = useRef<HTMLCanvasElement>(null)
  const flow = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const sky=fog.current, surface=flow.current
    const hero=sky?.closest<HTMLElement>('.hero')
    const showcase=hero?.querySelector<HTMLElement>('.hero-tour')
    const scene=showcase?.parentElement
    if (!hero || !sky || !surface || !showcase || !scene) return
    const motion=matchMedia('(prefers-reduced-motion: reduce)')
    const box=new Float32Array(4)
    let air=makeLayer(sky,atmosphere,false), water=makeLayer(surface,liquid,true)
    let visible=false, dirty=true, frame=0, last=0, time=0, lastFog=-1
    let pageX=0, pageY=0, targetX=0, targetY=0, x=0, y=0, strength=0, hovering=false
    let quality=1, slowFrames=0

    function measure() {
      const area=hero!.getBoundingClientRect(), rect=showcase!.getBoundingClientRect()
      pageX=area.left+scrollX; pageY=area.top+scrollY
      box.set([rect.left-area.left,rect.top-area.top,rect.width,rect.height])
      const radius=parseFloat(getComputedStyle(showcase!).borderTopLeftRadius)
      const ratio=Math.min(devicePixelRatio,1.25,1400/area.width)*quality
      air?.resize(area.width,area.height,ratio*.42)
      water?.resize(area.width,area.height,ratio)
      air?.geometry(box,radius)
      water?.geometry(box,radius)
      dirty=false
      lastFog=-1
    }
    function schedule() {
      if (!frame && visible && !document.hidden && air && water) frame=requestAnimationFrame(render)
    }
    function invalidate() { dirty=true; schedule() }
    function render(now: number) {
      frame=0
      const delta=last ? (now-last)/1000 : 0
      // The fog is deliberately softer and updates less often than the surface detail.
      if (!dirty && !motion.matches && last && delta<1/40) { schedule(); return }
      if (last && delta>.073) slowFrames++; else slowFrames=Math.max(0,slowFrames-1)
      if (slowFrames>=8 && quality>.6) { quality*=.8; dirty=true; slowFrames=0 }
      if (dirty) measure()
      last=now
      if (!motion.matches) time+=Math.min(delta,.12)
      const ease=motion.matches ? 1 : 1-Math.exp(-Math.max(delta,.016)*12)
      x+=(targetX-x)*ease; y+=(targetY-y)*ease
      strength+=(Number(hovering)-strength)*ease
      if (now-lastFog>=60 || lastFog<0 || motion.matches) {
        air?.draw(time,x,y,strength)
        lastFog=now
      }
      water?.draw(time,x,y,strength)
      hero!.dataset.energy='ready'
      if (!motion.matches) schedule()
    }
    function pointer(event: PointerEvent) {
      if (event.pointerType==='touch') return
      targetX=event.pageX-pageX; targetY=event.pageY-pageY
      if (!hovering && strength<.01) {x=targetX; y=targetY}
      hovering=true; schedule()
    }
    function leave() { hovering=false; schedule() }
    function sync() {
      cancelAnimationFrame(frame); frame=0; last=0; lastFog=-1
      schedule()
    }
    function lost(event: Event) {
      event.preventDefault()
      cancelAnimationFrame(frame); frame=0
      air?.dispose(); water?.dispose(); air=null; water=null
      delete hero!.dataset.energy
    }
    function restore() {
      if (air || water) return
      air=makeLayer(sky!,atmosphere,false); water=makeLayer(surface!,liquid,true)
      if (!air || !water) { air?.dispose(); water?.dispose(); air=null; water=null }
      invalidate()
    }
    const visibility=new IntersectionObserver(([entry])=>{ visible=entry.isIntersecting; sync() })
    const resize=new ResizeObserver(invalidate)
    // GSAP translates the showcase during its existing entrance transition.
    const entrance=new MutationObserver(invalidate)
    entrance.observe(scene,{attributes:true,attributeFilter:['style']})
    visibility.observe(hero); resize.observe(hero); resize.observe(showcase)
    for (const canvas of [sky,surface]) {
      canvas.addEventListener('webglcontextlost',lost)
      canvas.addEventListener('webglcontextrestored',restore)
    }
    hero.addEventListener('pointermove',pointer)
    hero.addEventListener('pointerenter',pointer)
    hero.addEventListener('pointerleave',leave)
    document.addEventListener('visibilitychange',sync)
    motion.addEventListener('change',sync)
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect(); visibility.disconnect(); entrance.disconnect()
      motion.removeEventListener('change',sync)
      document.removeEventListener('visibilitychange',sync)
      hero.removeEventListener('pointermove',pointer)
      hero.removeEventListener('pointerenter',pointer)
      hero.removeEventListener('pointerleave',leave)
      for (const canvas of [sky,surface]) {
        canvas.removeEventListener('webglcontextlost',lost)
        canvas.removeEventListener('webglcontextrestored',restore)
      }
      air?.dispose(); water?.dispose()
      delete hero.dataset.energy
    }
  }, [])
  return <>
    <canvas ref={fog} aria-hidden="true" className="energy-air"/>
    <canvas ref={flow} aria-hidden="true" className="energy-flow"/>
  </>
}
