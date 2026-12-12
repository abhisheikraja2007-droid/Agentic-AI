import { Suspense, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls, Stars, Html, useTexture } from '@react-three/drei';
import { useReducedMotion } from 'framer-motion';
import * as THREE from 'three';
import type { CategoryId } from '../mock/auditData';
import { validateGlobeMarkers, type GlobeMarker } from '../types/globe';

function latLngToVec3(lat: number, lng: number, radius: number): THREE.Vector3 {
  const phi = (90 - lat) * (Math.PI / 180);
  const theta = (lng + 180) * (Math.PI / 180);
  const x = -(radius * Math.sin(phi) * Math.cos(theta));
  const z = radius * Math.sin(phi) * Math.sin(theta);
  const y = radius * Math.cos(phi);
  return new THREE.Vector3(x, y, z);
}

const FRESNEL_VERTEX = `
  varying vec3 vNormal;
  varying vec3 vPositionNormal;
  void main() {
    vNormal = normalize(normalMatrix * normal);
    vPositionNormal = normalize((modelViewMatrix * vec4(position, 1.0)).xyz);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const FRESNEL_FRAGMENT = `
  varying vec3 vNormal;
  varying vec3 vPositionNormal;
  void main() {
    float intensity = pow(0.68 - dot(vNormal, vec3(0.0, 0.0, 1.0)), 3.0);
    gl_FragColor = vec4(0.13, 0.83, 0.93, 1.0) * intensity * 1.15;
  }
`;

const STATUS_COLORS: Record<GlobeMarker['verificationStatus'], string> = {
  verified: '#00ff9d',
  partial: '#ffb020',
  contradicted: '#ff3b5c',
  unverified: '#22d3ee',
};

function RealisticEarth({
  markers,
  selectedCategory,
  zooming,
  onSelectMarker,
}: {
  markers: GlobeMarker[];
  selectedCategory?: CategoryId;
  zooming: boolean;
  onSelectMarker?: (marker: GlobeMarker) => void;
}) {
  const earthGroupRef = useRef<THREE.Group>(null);
  const cloudsRef = useRef<THREE.Mesh>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const shouldReduceMotion = useReducedMotion();

  const [dayMap, nightMap, normalMap, specularMap, cloudsMap] = useTexture([
    '/textures/earth_daymap.jpg',
    '/textures/earth_night.jpg',
    '/textures/earth_bump.jpg',
    '/textures/earth_specular.jpg',
    '/textures/earth_clouds.png',
  ]);

  const validMarkers = useMemo(() => {
    const validated = validateGlobeMarkers(markers);
    const filtered = selectedCategory
      ? validated.filter((m) => m.category === selectedCategory)
      : validated;
    return filtered.map((m) => ({
      ...m,
      pos: latLngToVec3(m.lat, m.lng, 2.03),
      color: m.accentColor ?? STATUS_COLORS[m.verificationStatus],
    }));
  }, [markers, selectedCategory]);

  const arcs = useMemo(() => {
    if (validMarkers.length < 2) return [];
    const origin = validMarkers[0].pos;
    return validMarkers.slice(1).map((m) => {
      const mid = origin
        .clone()
        .add(m.pos)
        .multiplyScalar(0.5)
        .normalize()
        .multiplyScalar(2.38);
      const curve = new THREE.QuadraticBezierCurve3(origin, mid, m.pos);
      return { id: m.id, color: m.color, points: curve.getPoints(28) };
    });
  }, [validMarkers]);

  useFrame((state, delta) => {
    if (cloudsRef.current && !shouldReduceMotion) {
      cloudsRef.current.rotation.y += delta * 0.025;
    }
    if (zooming && validMarkers.length > 0) {
      const target = validMarkers[0].pos.clone().normalize().multiplyScalar(2.65);
      state.camera.position.lerp(target, 0.07);
      state.camera.lookAt(0, 0, 0);
    }
  });

  return (
    <>
      <ambientLight intensity={0.22} />
      <directionalLight position={[6, 2.5, 5]} intensity={1.85} color="#fff7ed" />
      <Stars radius={80} depth={50} count={3000} factor={3.2} fade speed={0.4} />

      <group ref={earthGroupRef}>
        <mesh>
          <sphereGeometry args={[2, 64, 64]} />
          <meshPhongMaterial
            map={dayMap}
            normalMap={normalMap}
            specularMap={specularMap}
            specular={new THREE.Color('#38bdf8')}
            shininess={18}
            emissiveMap={nightMap}
            emissive={new THREE.Color('#ffb020')}
            emissiveIntensity={0.45}
          />
        </mesh>

        <mesh ref={cloudsRef}>
          <sphereGeometry args={[2.018, 64, 64]} />
          <meshPhongMaterial
            map={cloudsMap}
            transparent
            opacity={0.4}
            depthWrite={false}
          />
        </mesh>

        <mesh>
          <sphereGeometry args={[2.12, 64, 64]} />
          <shaderMaterial
            vertexShader={FRESNEL_VERTEX}
            fragmentShader={FRESNEL_FRAGMENT}
            blending={THREE.AdditiveBlending}
            side={THREE.BackSide}
            transparent
            depthWrite={false}
          />
        </mesh>

        {arcs.map((arc) => (
          <line key={arc.id}>
            <bufferGeometry>
              <bufferAttribute
                attach="attributes-position"
                args={[
                  new Float32Array(arc.points.flatMap((v) => [v.x, v.y, v.z])),
                  3,
                ]}
              />
            </bufferGeometry>
            <lineBasicMaterial color={arc.color} transparent opacity={0.65} />
          </line>
        ))}

        {validMarkers.map((marker) => {
          const isHovered = hoveredId === marker.id;
          return (
            <group key={marker.id} position={marker.pos}>
              <mesh
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectMarker?.(marker);
                }}
                onPointerOver={() => setHoveredId(marker.id)}
                onPointerOut={() => setHoveredId(null)}
              >
                <sphereGeometry args={[isHovered ? 0.068 : 0.045, 16, 16]} />
                <meshBasicMaterial color={marker.color} />
              </mesh>
              {isHovered && (
                <Html distanceFactor={6} center>
                  <div className="mono pointer-events-none whitespace-nowrap rounded-lg border border-white/20 bg-[#0a0e14]/90 px-2.5 py-1.5 text-[10px] text-white shadow-xl backdrop-blur-md">
                    <div className="font-semibold" style={{ color: marker.color }}>
                      {marker.locationName}
                    </div>
                    <div className="text-slate-300">
                      {marker.metric !== null
                        ? `${marker.metric} ${marker.unit}`
                        : 'No measurement'}{' '}
                      • {marker.verificationStatus.toUpperCase()}
                    </div>
                    <div className="text-slate-500">
                      {marker.dataSource} ({marker.observationDate})
                    </div>
                  </div>
                </Html>
              )}
            </group>
          );
        })}
      </group>

      <OrbitControls
        enablePan={false}
        enableDamping
        dampingFactor={0.06}
        enableZoom
        minDistance={2.8}
        maxDistance={8}
        autoRotate={!zooming && !shouldReduceMotion}
        autoRotateSpeed={0.35}
      />
    </>
  );
}

export default function GlobeIntro3D({
  markers = [],
  selectedCategory,
  zooming,
  onSelectMarker,
}: {
  markers?: GlobeMarker[];
  selectedCategory?: CategoryId;
  zooming: boolean;
  onSelectMarker?: (marker: GlobeMarker) => void;
}) {
  const hasMarkers = useMemo(() => {
    const valid = validateGlobeMarkers(markers);
    return selectedCategory
      ? valid.some((m) => m.category === selectedCategory)
      : valid.length > 0;
  }, [markers, selectedCategory]);

  return (
    <div className="relative h-full w-full bg-[#06090e]">
      <Canvas camera={{ position: [0, 1.4, 5.2], fov: 45 }}>
        <Suspense fallback={null}>
          <RealisticEarth
            markers={markers}
            selectedCategory={selectedCategory}
            zooming={zooming}
            onSelectMarker={onSelectMarker}
          />
        </Suspense>
      </Canvas>

      <div className="pointer-events-none absolute bottom-20 left-1/2 -translate-x-1/2 rounded-full border border-white/15 bg-black/60 px-4 py-1.5 text-center backdrop-blur-md">
        <span className="mono text-[11px] text-cyan-300">
          {hasMarkers
            ? 'DRAG TO ROTATE • SCROLL TO ZOOM • CLICK A MARKER TO AUDIT'
            : 'NO ENVIRONMENTAL DATA AVAILABLE FOR THIS CATEGORY • CONNECT DATA PROVIDER'}
        </span>
      </div>
    </div>
  );
}
