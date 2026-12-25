// The wash room itself: windows, specimens, floor, trough, water, light and dust. Nothing here is data.
import * as THREE from 'three';
import { canvas, CHALK, floorTexture, plateTexture, wallTexture } from './textures.js';

export const WATER_Y = 0.14;
export const TROUGH_Z = 2.5;

/** Light through moving water: a cheap net of bright lines. */
export const CAUSTIC = `
  float caustic(vec2 p, float t){
    vec2 q = p + vec2(sin(p.y*1.7+t*.9), cos(p.x*1.3-t*.7))*.45;
    float a = abs(sin(q.x*2.3+t*.6)+sin(q.y*3.1-t*.8)+sin((q.x+q.y)*1.9+t*.5));
    return pow(1.-clamp(a*.55,0.,1.), 3.);
  }`;

export function texture(source) {
  const t = new THREE.CanvasTexture(source);
  t.anisotropy = 4;
  return t;
}

const flat = (w, h, map, extra = {}) => new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, ...extra }));

export function buildRoom(time) {
  const group = new THREE.Group();
  const shaded = []; // materials that darken under the safelight
  const add = (mesh, shade = true) => {
    group.add(mesh);
    if (shade) shaded.push(mesh.material);
    return mesh;
  };

  add(flat(52, 26, texture(wallTexture()))).position.set(0, 12.4, -13);

  for (const side of [-1, 1])
    for (let i = 0; i < 3; i++) {
      const plate = add(flat(3.4, 4.5, texture(plateTexture(`plate${side}${i}`))));
      plate.position.set(side * (12.6 - i * 0.7), 3.2 + (i % 2) * 3.4, -9.5 + i * 4);
      plate.rotation.y = -side * 0.85;
      for (const x of [-1.3, 1.3]) {
        const cord = new THREE.Mesh(new THREE.BoxGeometry(0.02, 18, 0.02), new THREE.MeshBasicMaterial({ color: '#7fa3cc' }));
        cord.position.set(x, 11.2, 0);
        plate.add(cord);
      }
    }

  const tiles = texture(floorTexture());
  tiles.wrapS = tiles.wrapT = THREE.RepeatWrapping;
  tiles.repeat.set(9, 3);
  // Two halves, leaving the trough open so that the prints can be seen reflected in it.
  for (const [depth, z] of [[14, -6.3], [14, 11.4]]) {
    const floor = add(flat(56, depth, tiles));
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(0, -0.3, z);
  }

  const stone = new THREE.MeshBasicMaterial({ color: '#8fb0d4' });
  const face = new THREE.MeshBasicMaterial({ color: '#335f94' });
  const side = new THREE.MeshBasicMaterial({ color: '#24508a' });
  const block = new THREE.BoxGeometry(1, 1, 1);
  const rim = (w, h, d, x, y, z) => {
    const mesh = new THREE.Mesh(block, [side, side, stone, side, face, side]);
    mesh.scale.set(w, h, d);
    mesh.position.set(x, y, z);
    group.add(mesh);
  };
  rim(22, 0.55, 0.28, 0, 0, TROUGH_Z + 1.85);
  rim(22, 0.55, 0.22, 0, 0, TROUGH_Z - 1.85);
  rim(0.28, 0.55, 3.7, -11, 0, TROUGH_Z);
  rim(0.28, 0.55, 3.7, 11, 0, TROUGH_Z);
  shaded.push(stone, face, side);

  const drops = Array.from({ length: 10 }, () => new THREE.Vector4(0, 0, -100, 0));
  const water = new THREE.Mesh(
    new THREE.PlaneGeometry(21.8, 3.6),
    new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: { time, drops: { value: drops }, safe: { value: 0 } },
      vertexShader: `varying vec3 p; void main(){ p=(modelMatrix*vec4(position,1.)).xyz; gl_Position=projectionMatrix*viewMatrix*vec4(p,1.); }`,
      fragmentShader: `
        uniform float time, safe; uniform vec4 drops[10]; varying vec3 p;
        ${CAUSTIC}
        void main(){
          float wave = sin(p.x*2.1+time*.6+sin(p.z*3.+time*.4)*1.5)*sin(p.z*6.-time*.8+p.x*.7);
          float glint = smoothstep(.6,1.,wave);
          float streak = pow(max(0.,sin(p.z*11.+sin(p.x*1.6+time)*1.8-time*1.7)),14.)*(.5+.5*sin(p.x*.9-time*.4));
          float net = caustic(p.xz*1.6, time);
          float ring = 0.;
          for(int i=0;i<10;i++){
            float age = time-drops[i].z; if(age<0.||age>3.) continue;
            float d = distance(p.xz, drops[i].xy);
            ring += drops[i].w*smoothstep(.1,0.,abs(d-age*.9))*(1.-age/3.);
            ring += drops[i].w*.6*smoothstep(.08,0.,abs(d-age*.55))*(1.-age/3.);
          }
          // Deeper toward the middle of the trough, with the windows' light lying along the far side.
          float far = smoothstep(1.,4.4,2.5-p.z+2.6);
          vec3 col = mix(vec3(.03,.17,.36), vec3(.12,.36,.62), far*.8);
          col = mix(col, vec3(.03,.08,.17), safe*.85);
          vec3 light = mix(vec3(.72,.86,.98), vec3(1.,.72,.32), safe*.7);
          col = mix(col, light, clamp(glint*.25+streak*.45+net*.4+ring,0.,1.));
          gl_FragColor = vec4(col, .62+clamp(glint*.18+streak*.3+net*.25+ring,0.,.36));
        }`,
    }),
  );
  water.rotation.x = -Math.PI / 2;
  water.position.set(0, WATER_Y, TROUGH_Z);
  water.renderOrder = 2;
  group.add(water);
  // Caustics thrown up on to the floor and the far rim.
  const thrown = new THREE.Mesh(
    new THREE.PlaneGeometry(26, 7),
    new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      uniforms: { time, safe: { value: 0 } },
      vertexShader: `varying vec2 u; varying vec3 p; void main(){ u=uv; p=(modelMatrix*vec4(position,1.)).xyz; gl_Position=projectionMatrix*viewMatrix*vec4(p,1.); }`,
      fragmentShader: `uniform float time, safe; varying vec2 u; varying vec3 p; ${CAUSTIC}
        void main(){
          float fade = smoothstep(0.,.45,u.y)*smoothstep(1.,.55,u.y)*smoothstep(0.,.2,u.x)*smoothstep(1.,.8,u.x);
          gl_FragColor = vec4(mix(vec3(.3,.55,.85), vec3(.6,.36,.1), safe)*caustic(p.xz*1.1, time*.8)*fade*.55, 1.);
        }`,
    }),
  );
  thrown.rotation.x = -Math.PI / 2;
  thrown.position.set(0, -0.27, TROUGH_Z - 4.2);
  group.add(thrown);

  // Empty lines and pegs close to the eye, which slide past the far ones as the camera moves.
  const near = new THREE.MeshBasicMaterial({ color: '#0a2243' });
  for (const [x, y, z, tilt] of [[-8, 10.6, 3.5, -0.05], [9, 9.8, 5, 0.07]]) {
    const line = new THREE.Mesh(new THREE.BoxGeometry(15, 0.035, 0.035), near);
    line.position.set(x, y, z);
    line.rotation.z = tilt;
    group.add(line);
    for (let i = -6; i <= 6; i += 3) {
      const peg = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.34, 0.11), near);
      peg.position.set(i, -0.08, 0);
      line.add(peg);
    }
  }

  // The drying loft behind: timber posts and rafters, and racks of blank prints under the windows.
  const timber = new THREE.MeshBasicMaterial({ color: '#173a66' });
  shaded.push(timber);
  const beamAt = (w, h, d, x, y, z) => {
    const mesh = new THREE.Mesh(block, timber);
    mesh.scale.set(w, h, d);
    mesh.position.set(x, y, z);
    group.add(mesh);
  };
  for (const x of [-16, 16]) for (const z of [-10, -3, 4]) beamAt(0.45, 14, 0.45, x, 6.7, z);
  for (const z of [-10, -3]) beamAt(33, 0.4, 0.4, 0, 13.6, z);
  for (const x of [-16, 16]) beamAt(0.4, 0.4, 14, x, 13.2, -3);
  const sheet = new THREE.MeshBasicMaterial({ color: '#3f74ad' });
  shaded.push(sheet);
  for (const [z, y] of [[-11.6, 4.4], [-10.8, 2.1]]) {
    beamAt(24, 0.04, 0.04, 0, y, z);
    for (let i = 0; i < 17; i++) {
      const hung = new THREE.Mesh(new THREE.PlaneGeometry(0.85, 1.15 + ((i * 0.618) % 1) * 0.35), sheet);
      hung.position.set(-11.2 + i * 1.4, y - 0.75, z);
      hung.rotation.y = Math.sin(i * 5.3) * 0.5;
      group.add(hung);
    }
  }

  let nextDrop = 0;
  const splash = (x, z, strength = 0.8) => drops[nextDrop++ % drops.length].set(x, z, time.value, strength);

  // Slanting daylight from the windows.
  const beam = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide,
    uniforms: { time, safe: { value: 0 } },
    vertexShader: `varying vec2 u; void main(){ u=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
    fragmentShader: `
      uniform float time, safe; varying vec2 u;
      void main(){
        float edge = smoothstep(0.,.35,u.x)*smoothstep(1.,.65,u.x);
        float fall = smoothstep(0.,.5,u.y)*(1.-smoothstep(.75,1.,u.y)*.6);
        float breathe = .85+.15*sin(time*.35+u.x*7.);
        gl_FragColor = vec4(vec3(.5,.7,.95)*edge*fall*breathe*.13*(1.-safe*.8), 1.);
      }`,
  });
  for (const x of [-9.5, -3.2, 3.2, 9.5]) {
    const shaft = new THREE.Mesh(new THREE.PlaneGeometry(2.2, 17), beam);
    shaft.position.set(x + 2.2, 6.4, -8.5);
    shaft.rotation.set(0.42, 0, 0.3);
    group.add(shaft);
  }

  const count = 260;
  const motes = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) motes.set([Math.sin(i * 12.9) * 13, ((i * 0.618) % 1) * 11, -7 + ((i * 0.317) % 1) * 12], i * 3);
  const dustGeometry = new THREE.BufferGeometry();
  dustGeometry.setAttribute('position', new THREE.BufferAttribute(motes, 3));
  const dust = new THREE.Points(dustGeometry, new THREE.PointsMaterial({ color: CHALK, size: 0.035, transparent: true, opacity: 0.5, depthWrite: false }));
  group.add(dust);

  // The safelight: lit while someone is being erased.
  const lamp = new THREE.Group();
  const [glowCanvas, gg] = canvas(128, 128);
  const radial = gg.createRadialGradient(64, 64, 0, 64, 64, 64);
  radial.addColorStop(0, 'rgba(255,196,90,0.95)');
  radial.addColorStop(0.25, 'rgba(255,170,40,0.35)');
  radial.addColorStop(1, 'rgba(255,170,40,0)');
  gg.fillStyle = radial;
  gg.fillRect(0, 0, 128, 128);
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture(glowCanvas), transparent: true, depthWrite: false, opacity: 0 }));
  glow.scale.set(9, 9, 1);
  const hood = new THREE.Mesh(new THREE.ConeGeometry(0.55, 0.45, 20, 1, true), new THREE.MeshBasicMaterial({ color: '#081d3a', side: THREE.DoubleSide }));
  hood.position.y = 0.28;
  const cord = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 14), new THREE.MeshBasicMaterial({ color: '#081d3a' }));
  cord.position.y = 7.4;
  lamp.add(glow, hood, cord);
  lamp.position.set(0, 11.2, -9);
  group.add(lamp);

  const white = new THREE.Color('#ffffff');
  const dark = new THREE.Color('#5d6f96');
  const bases = shaded.map((m) => m.color.clone());
  return {
    group,
    splash,
    lamp,
    setSafe(v) {
      shaded.forEach((m, i) => m.color.copy(bases[i]).multiply(white.clone().lerp(dark, v)));
      water.material.uniforms.safe.value = beam.uniforms.safe.value = thrown.material.uniforms.safe.value = v;
      glow.material.opacity = v;
    },
    animate(t) {
      dust.position.y = Math.sin(t * 0.11) * 0.4;
      dust.position.x = Math.sin(t * 0.05) * 0.6;
    },
  };
}
