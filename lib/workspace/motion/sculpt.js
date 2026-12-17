export const sculptable=['sphere','blob','lathe','tube','torus','box','extrude','cone','cylinder']
// The scene studio and the renderer replay identical object-local strokes.
// Re-land on the nearest point along the brush normal after a base shape edit.
export function sculpt(T, geometry, strokes) {
  const p=geometry.attributes.position
  if (!strokes.length) return
  if (p.count*strokes.length>4000000) throw Error('Sculpt limit. Reduce mesh detail or undo recent strokes.')
  const v=new T.Vector3(), delta=new T.Vector3(), normal=new T.Vector3()
  const caster=new T.Raycaster(), skin=new T.MeshBasicMaterial({side:T.DoubleSide})
  const surface=new T.Mesh(geometry,skin)
  try {
    for (const stroke of strokes) {
      const {mode,radius,at,strength}=stroke
      const center=new T.Vector3().fromArray(at)
      normal.fromArray(stroke.normal).normalize()
      geometry.computeBoundingSphere()
      const extent=center.distanceTo(geometry.boundingSphere.center)+geometry.boundingSphere.radius+1
      caster.set(v.copy(center).addScaledVector(normal,extent),normal.clone().negate())
      const hits=caster.intersectObject(surface,false)
      if(hits.length) {
        const target=hits.reduce((a,b)=>Math.abs(a.distance-extent)<Math.abs(b.distance-extent)?a:b)
        center.copy(target.point)
      }
      const twin=center.clone();twin.x*=-1
      const reflected=normal.clone();reflected.x*=-1
      const avg=new T.Vector3()
      let sum=0
      if(mode==='smooth') {
        for(let i=0;i<p.count;i++) {
          v.fromBufferAttribute(p,i)
          const w=1-v.distanceToSquared(center)/(radius*radius)
          if(w>0){avg.addScaledVector(v,w);sum+=w}
        }
        if(sum)avg.divideScalar(sum)
      }
      let changed=false
      for(let i=0;i<p.count;i++){
        v.fromBufferAttribute(p,i)
        const mirrored=stroke.mirror && v.distanceToSquared(twin)<v.distanceToSquared(center)
        const n=mirrored?reflected:normal
        delta.subVectors(v,mirrored?twin:center)
        const w=1-delta.lengthSq()/(radius*radius)
        if(w<=0)continue
        const k=strength*w*w
        if(mode==='pinch')v.addScaledVector(delta,-k)
        else if(mode==='flatten')v.addScaledVector(n,-k*delta.dot(n))
        else if(mode==='smooth' && sum)v.addScaledVector(n,k*(avg.dot(normal)-v.dot(n)))
        else if(mode==='push'||mode==='pull')v.addScaledVector(n,k*radius*(mode==='pull'?1:-1))
        p.setXYZ(i,v.x,v.y,v.z);changed=true
      }
      if(!changed)throw Error('Brush missed the vertices. Increase radius or move onto a more detailed surface.')
      geometry.computeBoundingBox()
    }
    p.needsUpdate=true
    geometry.computeBoundingSphere()
    geometry.computeVertexNormals()
  } finally {skin.dispose()}
}
