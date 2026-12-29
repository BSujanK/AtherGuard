import { useThree } from '@react-three/fiber'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { type Group, WebGLRenderTarget } from 'three'

/** The scene is drawn into the bloom's buffer, not to the screen; a shader is compiled for the kind of target it draws to. */
const TARGET = new WebGLRenderTarget(1, 1)

interface PrecompiledProps {
  children: ReactNode
  /** Called once the shaders are linked and the children are shown. */
  onReady?: () => void
}

/** Shows its children once their shaders are linked. The browser links them off the main thread, so no frame waits for it. */
export default function Precompiled({ children, onReady }: PrecompiledProps) {
  const group = useRef<Group>(null)
  const { gl, scene, camera, invalidate } = useThree()
  const [ready, setReady] = useState(false)

  useEffect(() => {
    let mounted = true
    const before = gl.getRenderTarget()
    gl.setRenderTarget(TARGET)
    const linked = gl.compileAsync(group.current!, camera, scene)
    gl.setRenderTarget(before)
    void linked.then(() => {
      if (mounted) setReady(true)
    })
    return () => {
      mounted = false
    }
  }, [gl, scene, camera])

  useEffect(() => {
    if (!ready) return
    invalidate()
    onReady?.()
  }, [ready, invalidate, onReady])

  return (
    <group ref={group} visible={ready}>
      {children}
    </group>
  )
}
