import { useMemo } from "react";
import * as THREE from "three";

export type View = "iso" | "top" | "bottom" | "front" | "back" | "right" | "left";

const FACES: { v: View; label: string; t: string }[] = [
  { v: "front", label: "Front", t: "translateZ(var(--h))" },
  { v: "back", label: "Back", t: "rotateY(180deg) translateZ(var(--h))" },
  { v: "right", label: "Right", t: "rotateY(90deg) translateZ(var(--h))" },
  { v: "left", label: "Left", t: "rotateY(-90deg) translateZ(var(--h))" },
  { v: "top", label: "Top", t: "rotateX(90deg) translateZ(var(--h))" },
  { v: "bottom", label: "Bottom", t: "rotateX(-90deg) translateZ(var(--h))" },
];

/** CSS 3D cube that follows the camera; click a face to look along it. */
export function ViewCube(props: { quat: THREE.Quaternion; onView: (v: View) => void }) {
  const transform = useMemo(() => {
    const e = new THREE.Matrix4().makeRotationFromQuaternion(props.quat.clone().invert()).elements.slice();
    // three is Y-up, CSS is Y-down: conjugate by diag(1,-1,1,1)
    for (let col = 0; col < 4; col++) for (let row = 0; row < 4; row++) if ((row === 1) !== (col === 1)) e[col * 4 + row] = -e[col * 4 + row];
    return `matrix3d(${e.map((x) => x.toFixed(6)).join(",")})`;
  }, [props.quat]);
  return (
    <div className="viewcube" aria-label="View cube">
      <div className="vc-stage">
        <div className="vc-cube" style={{ transform }}>
          {FACES.map((f) => (
            <button key={f.v} className="vc-face" style={{ transform: f.t }} onClick={() => props.onView(f.v)} title={`${f.label} view`}>
              {f.label}
            </button>
          ))}
        </div>
      </div>
      <button className="btn small vc-iso" onClick={() => props.onView("iso")} title="Isometric view">Iso</button>
    </div>
  );
}
