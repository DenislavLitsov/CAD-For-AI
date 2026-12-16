import { Vector4, type MeshStandardMaterial } from "three";

export type Appearance = { mode: "cad" | "studio" | "zebra"; angle: number; stripes: number };
export const original: Appearance = { mode: "cad", angle: 25, stripes: 8 };
export const appearances: Record<Appearance["mode"], string> = {
  cad: "CAD shading",
  studio: "Studio lighting",
  zebra: "Zebra stripes",
};

// This hook changes the base, hover and selected materials' outgoing light. Keep the renderer's
// original clipping, depth, camera projection, colour conversion and alpha path.
// Reflections use the interpolated display normals in camera coordinates.
const light = `
if (cadSurface.x > 0.5) {
  vec3 cadReflect = reflect(-geometryViewDir, normal);
  mat2 cadRotate = mat2(cadSurface.y, -cadSurface.z, cadSurface.z, cadSurface.y);
  vec3 cadRay = vec3(cadRotate * cadReflect.xy, cadReflect.z);
  if (cadSurface.x > 1.5) {
    // Smooth band edges across pixels. Fade subpixel frequencies to grey at
    // grazing angles instead of producing moving aliases on a tight radius.
    float phase = 3.14159265 * (cadRay.x * cadSurface.w + 0.35);
    float footprint = max(fwidth(phase), 0.001);
    float stripe = smoothstep(-0.5*footprint,0.5*footprint,sin(phase));
    stripe = mix(stripe,0.5,smoothstep(1.7,4.0,footprint));
    outgoingLight = mix(vec3(0.009,0.015,0.025),vec3(0.92,0.95,0.985),stripe);
    outgoingLight = mix(outgoingLight,diffuseColor.rgb,cadPickTint);
  } else {
    vec3 cadN = vec3(cadRotate * normal.xy,normal.z);
    float key = max(0.0,dot(cadN,normalize(vec3(-0.55,0.8,0.68))));
    float fill = max(0.0,dot(cadN,normalize(vec3(1.0,0.24,0.18))));
    float rim = pow(1.0-clamp(dot(normal,geometryViewDir),0.0,1.0),3.0);
    // Two broad softboxes, a vertical strip and an overhead diffuser.
    float softbox = smoothstep(0.67,0.94,dot(cadRay,normalize(vec3(-0.75,0.8,0.2))));
    // Intersect the reflected direction with a finite, vertical light panel.
    // A band based on the X direction alone would wrap around the whole sphere.
    vec3 panelNormal = normalize(vec3(0.86,0.0,0.5));
    float depth = dot(cadRay,panelNormal);
    vec2 uv = vec2(dot(cadRay,vec3(panelNormal.z,0.0,-panelNormal.x)),cadRay.y) / max(depth,0.001);
    float strip = (1.0-smoothstep(0.08,0.32,abs(uv.x))) * (1.0-smoothstep(0.62,1.18,abs(uv.y))) * step(0.0,depth);
    float bounce = smoothstep(0.85,0.98,dot(cadRay,normalize(vec3(0.55,-0.86,0.1))));
    float ceiling = smoothstep(-0.15,0.68,cadRay.y);
    vec3 diffuseLight=diffuseColor.rgb*(vec3(0.24,0.27,0.32)+0.67*key+0.27*fill);
    vec3 specularLight=vec3(1.0,0.97,0.91)*(0.47*softbox+0.06*ceiling)
      +vec3(0.76,0.88,1.0)*(0.38*strip+0.17*bounce+0.42*rim);
    outgoingLight = diffuseLight+specularLight;
  }
}
`;
const finalColour = "#include <opaque_fragment>";

export class SurfaceLighting {
  private installed = new WeakSet<MeshStandardMaterial>();
  private uniform = { value: new Vector4(0, 1, 0, 8) };
  private mode: Appearance["mode"] = "cad";

  configure(options: Appearance) {
    // Materials arriving after this point are installed as part of scene loading.
    // Angle and density edits only update a shared uniform, even for large assemblies.
    const installExisting = this.mode === "cad" && options.mode !== "cad";
    const radians = (options.angle * Math.PI) / 180;
    this.mode = options.mode;
    this.uniform.value.set(0, Math.cos(radians), Math.sin(radians), options.stripes);
    return installExisting;
  }

  attach(material: MeshStandardMaterial, tint = 0) {
    if (this.mode === "cad" || this.installed.has(material)) return;
    this.installed.add(material);
    material.customProgramCacheKey = () => "cad-surface-v1";
    material.onBeforeCompile = (shader) => {
      shader.uniforms.cadSurface = this.uniform;
      shader.uniforms.cadPickTint = { value: tint };
      shader.fragmentShader =
        "uniform vec4 cadSurface;\nuniform float cadPickTint;\n" +
        shader.fragmentShader.replace(finalColour, light + finalColour);
    };
    material.needsUpdate = true;
  }

  install(materials: MeshStandardMaterial[]) {
    if (this.mode === "cad") return;
    this.attach(materials[0]);
    this.attach(materials[1], 0.13);
    this.attach(materials[2], 0.32);
  }

  prepare(paused: boolean) {
    this.uniform.value.x = paused || this.mode === "cad" ? 0 : this.mode === "studio" ? 1 : 2;
    return this.uniform.value.x === 2;
  }
}
