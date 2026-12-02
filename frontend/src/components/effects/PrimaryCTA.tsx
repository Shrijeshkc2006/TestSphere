import { useEffect, useRef, type ButtonHTMLAttributes } from 'react'
import './primary-cta.css'

export function PrimaryCTA({ children, className = '', type = 'button', ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  const ref = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const button = ref.current
    if (!button) return
    const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)')
    let width = 1
    let x = 0
    let target = 0
    let spread = 0
    let velocity = 0
    let corner = 0
    let energy = 0
    let inside = false
    let frame = 0
    let lastTime = 0

    function render(now: number) {
      frame = 0
      const dt = lastTime ? Math.min(3, Math.max(0.1, (now - lastTime) / (1000 / 60))) : 1
      lastTime = now
      const ease = (rate: number) => reducedMotion.matches ? 1 : 1 - Math.pow(1 - rate, dt)
      const previousX = x
      x += (target - x) * ease(0.105)
      velocity += (Math.abs(x - previousX) / dt - velocity) * ease(0.12)
      const cornerTarget = Math.pow(Math.abs(x - width / 2) / (width / 2), 2)
      corner += (cornerTarget - corner) * ease(0.12)
      const scale = width / 280
      const stretch = reducedMotion.matches ? 0 : Math.min(65 * scale, velocity * 5)
      const targetSpread = (105 + 25 * corner) * scale + stretch
      spread += (targetSpread - spread) * ease(0.09)
      energy += (Number(inside) - energy) * ease(0.09)
      if (!inside && energy < 0.002) energy = 0

      const style = button!.style
      style.setProperty('--x', x.toFixed(2) + 'px')
      style.setProperty('--spread', spread.toFixed(2) + 'px')
      style.setProperty('--energy', energy.toFixed(4))
      style.setProperty('--corner', corner.toFixed(4))
      if ((inside || energy > 0) && (Math.abs(target - x) > 0.05 || velocity > 0.02 ||
          Math.abs(targetSpread - spread) > 0.05 || Math.abs(cornerTarget - corner) > 0.001 ||
          Math.abs(Number(inside) - energy) > 0.001)) {
        frame = requestAnimationFrame(render)
      } else {
        lastTime = 0
      }
    }

    function track(event: PointerEvent) {
      if (event.pointerType === 'touch') return
      const rect = button!.getBoundingClientRect()
      width = rect.width
      target = Math.max(0, Math.min(width, event.clientX - rect.left))
      if (!inside && !energy) {
        x = target
        velocity = 0
        spread = width * 105 / 280
        corner = Math.pow(Math.abs(x - width / 2) / (width / 2), 2)
      }
      inside = true
      if (!frame) frame = requestAnimationFrame(render)
    }
    function leave() {
      inside = false
      target = x
      if (!frame && energy) frame = requestAnimationFrame(render)
    }
    button.addEventListener('pointerenter', track)
    button.addEventListener('pointermove', track)
    button.addEventListener('pointerleave', leave)
    button.addEventListener('pointercancel', leave)
    return () => {
      cancelAnimationFrame(frame)
      button.removeEventListener('pointerenter', track)
      button.removeEventListener('pointermove', track)
      button.removeEventListener('pointerleave', leave)
      button.removeEventListener('pointercancel', leave)
    }
  }, [])

  return <button ref={ref} type={type} className={`button button-primary liquid-cta ${className}`} {...props}>
    <span aria-hidden="true" className="cta-halo" />
    <span aria-hidden="true" className="cta-base" />
    <span aria-hidden="true" className="cta-flow" />
    <span aria-hidden="true" className="cta-edge" />
    <span className="cta-label">{children}</span>
  </button>
}
