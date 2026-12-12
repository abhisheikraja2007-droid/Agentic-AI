import { useMemo } from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { useAuditStore } from '../store/auditStore';

function TerrainMesh() {
  const { claim, timeYearProgress } = useAuditStore();
  const isLoss = claim.ndviDelta < 0;
  const scaleFactor = 0.4 + timeYearProgress * 0.6;
  const extrudeHeight = Math.max(0.35, Math.abs(claim.ndviDelta) * 5 * scaleFactor);

  const terrainGeo = useMemo(() => {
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
    return geo;
  }, []);

  return (
    <>
      <ambientLight intensity={0.7} />
      <directionalLight position={[5, 10, 5]} intensity={1.2} color="#22d3ee" />

      <mesh geometry={terrainGeo}>
        <meshStandardMaterial
          color="#0f172a"
          wireframe
          emissive="#082f49"
          emissiveIntensity={0.45}
        />
      </mesh>

      <mesh
        position={[0, isLoss ? -extrudeHeight / 2 + 0.1 : extrudeHeight / 2, 0]}
      >
        <boxGeometry args={[2.8, extrudeHeight, 2.2]} />
        <meshStandardMaterial
          color={isLoss ? '#ff3b5c' : '#00ff9d'}
          emissive={isLoss ? '#ff3b5c' : '#00ff9d'}
          emissiveIntensity={0.45}
          transparent
          opacity={0.75}
        />
      </mesh>

      <OrbitControls enablePan={false} maxPolarAngle={Math.PI / 2.1} />
    </>
  );
}

export default function Terrain3DScene() {
  return (
    <div className="h-full w-full bg-[#06090e]">
      <Canvas camera={{ position: [0, 5.5, 8.5], fov: 45 }}>
        <TerrainMesh />
      </Canvas>
    </div>
  );
}
