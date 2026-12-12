import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { X } from 'lucide-react';
import { useAuditStore } from '../store/auditStore';

export default function Terrain3DModal({ onClose }: { onClose: () => void }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { claim } = useAuditStore();

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#06090e');

    const camera = new THREE.PerspectiveCamera(
      45,
      el.clientWidth / el.clientHeight,
      0.1,
      100
    );
    camera.position.set(0, 6, 9);
    camera.lookAt(0, 0, 0);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(el.clientWidth, el.clientHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);

    const ambient = new THREE.AmbientLight(0xffffff, 0.7);
    scene.add(ambient);
    const dir = new THREE.DirectionalLight(0x22d3ee, 1.2);
    dir.position.set(5, 10, 5);
    scene.add(dir);

    // Procedural terrain plane
    const geo = new THREE.PlaneGeometry(10, 10, 40, 40);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i);
      const z = pos.getZ(i);
      const y =
        Math.sin(x * 0.8) * Math.cos(z * 0.8) * 0.35 +
        Math.sin(x * 1.7 + z) * 0.12;
      pos.setY(i, y);
    }
    geo.computeVertexNormals();

    const terrainMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      wireframe: true,
      emissive: 0x082f49,
      emissiveIntensity: 0.4,
    });
    const terrain = new THREE.Mesh(geo, terrainMat);
    scene.add(terrain);

    // Extruded claimed polygon based on NDVI delta
    const isLoss = claim.ndviDelta < 0;
    const extrudeHeight = Math.max(0.4, Math.abs(claim.ndviDelta) * 5);
    const boxGeo = new THREE.BoxGeometry(2.8, extrudeHeight, 2.2);
    const boxMat = new THREE.MeshStandardMaterial({
      color: isLoss ? 0xff3b5c : 0x00ff9d,
      emissive: isLoss ? 0xff3b5c : 0x00ff9d,
      emissiveIntensity: 0.45,
      transparent: true,
      opacity: 0.75,
    });
    const polygonMesh = new THREE.Mesh(boxGeo, boxMat);
    polygonMesh.position.y = isLoss ? -extrudeHeight / 2 + 0.1 : extrudeHeight / 2;
    scene.add(polygonMesh);

    let angle = 0;
    let frameId = 0;
    const animate = () => {
      angle += 0.005;
      camera.position.x = Math.sin(angle) * 9;
      camera.position.z = Math.cos(angle) * 9;
      camera.lookAt(0, 0, 0);
      renderer.render(scene, camera);
      frameId = requestAnimationFrame(animate);
    };
    animate();

    const onResize = () => {
      if (!el) return;
      camera.aspect = el.clientWidth / el.clientHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(el.clientWidth, el.clientHeight);
    };
    window.addEventListener('resize', onResize);

    return () => {
      cancelAnimationFrame(frameId);
      window.removeEventListener('resize', onResize);
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, [claim]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm">
      <div className="glass relative flex h-[75vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-cyan-400/30 bg-[#0a0e14]">
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3">
          <div>
            <span className="mono text-[10px] text-cyan-300">
              3D PROCEDURAL NDVI TERRAIN
            </span>
            <h3 className="text-sm font-semibold text-white">
              {claim.company} — {claim.location} (NDVI Δ{' '}
              {claim.ndviDelta >= 0 ? '+' : ''}
              {claim.ndviDelta.toFixed(2)})
            </h3>
          </div>
          <button
            onClick={onClose}
            aria-label="Close 3D terrain"
            className="rounded-lg border border-white/15 p-1.5 text-slate-300 hover:bg-white/10"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div ref={containerRef} className="flex-1 min-h-0" />
      </div>
    </div>
  );
}
