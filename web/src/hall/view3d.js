// The room in 3D. It is told what to show (a model) and where to look (a shot); it invents nothing.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { ease } from '../clock.js';
import { layout, PRINT } from '../layout.js';
import { threads } from '../model.js';
import * as sound from '../sound.js';
import { buildRoom, CAUSTIC, texture, TROUGH_Z, WATER_Y } from './room.js';
import { AMBER, canvas, CHALK, drawPrint, drawProof, drawReport, drawSlip, drawTag, PRINT_PX, PROOF_PX, REPORT_PX } from './textures.js';

const vertexShader = `
  uniform float time, phase, mirror, sway; varying vec2 vUv; varying float vShade, vDepth, vAbove; varying vec3 vWorld;
  void main(){
    vUv = uv;
    vec3 p = position;
    float low = 1.-uv.y;
    p.z += sin(uv.x*3.14159)*.07 + sin(time*1.1+phase+uv.x*2.3)*.035*low*sway;
    p.x += sin(time*.7+phase)*.02*low*sway;
    vShade = .9 + uv.y*.1 + sin(uv.x*3.14159)*.04;
    vec4 world = modelMatrix*vec4(p,1.);
    vAbove = world.y - ${WATER_Y.toFixed(2)};
    vWorld = world.xyz;
    if(mirror>.5){ world.y = ${(WATER_Y * 2).toFixed(2)} - world.y; world.x += sin(world.y*7.+time*1.6)*.07 + sin(world.y*17.-time*2.3)*.025; }
    vec4 view = viewMatrix*world;
    vDepth = -view.z;
    gl_Position = projectionMatrix*view;
  }`;

const fragmentShader = `
  uniform sampler2D map, next; uniform float blend, wipe, glow, sweep, warm, wet, dim, mirror, time, opacity;
  varying vec2 vUv; varying float vShade, vDepth, vAbove; varying vec3 vWorld;
  float hash(vec2 p){ return fract(sin(dot(p,vec2(41.3,289.1)))*43758.5453); }
  float noise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
    return mix(mix(hash(i),hash(i+vec2(1,0)),f.x), mix(hash(i+vec2(0,1)),hash(i+1.),f.x), f.y); }
  ${CAUSTIC}
  void main(){
    vec4 a = texture2D(map, vUv);
    if(a.a < .5 || (mirror>.5 && vAbove < 0.)) discard;
    vec3 col = a.rgb;
    if(blend > 0.){
      if(wipe > .5){
        // The reader's view is developed from the top down, behind a bright edge.
        float line = 1.08 - blend*1.16;
        col = mix(col, texture2D(next, vUv).rgb, smoothstep(line-.01, line+.01, vUv.y));
        col += vec3(.75,.88,1.)*(1.-smoothstep(0.,.045,abs(vUv.y-line)));
      } else {
        float n = noise(vUv*vec2(5.,7.))*.65 + noise(vUv*19.)*.35;
        float front = blend*1.5 - .25;
        float done = smoothstep(n-.06, n+.06, front);
        col = mix(col, texture2D(next, vUv).rgb, done);
        col = mix(col, vec3(.08,.29,.55), (1.-smoothstep(0.,.16,abs(n-front)))*.85);
      }
    }
    // Wet rag paper goes dark and blue from the water up, with a ragged tide mark.
    if(wet > 0.){
      float tide = wet*1.15 + (noise(vUv*vec2(9.,3.))-.5)*.14;
      col *= mix(vec3(1.), vec3(.6,.72,.86), (1.-smoothstep(tide-.04, tide+.02, vUv.y))*min(1.,wet*3.));
      col += vec3(.2)*pow(max(0.,sin(vUv.x*31.+noise(vUv*6.)*5.)),24.)*smoothstep(.0,.6,1.-vUv.y)*wet;
    }
    col *= vShade;
    // Safelight: warm on the person asking, falling off toward the foot of the sheet.
    col *= mix(vec3(1.), vec3(1.09,.96,.78)*(.86+.2*vUv.y), warm);
    col += vec3(.16,.3,.45)*caustic(vWorld.xy*2.2, time)*smoothstep(2.6,0.,vAbove)*.5;
    float edge = min(min(vUv.x, 1.-vUv.x)*${PRINT.w.toFixed(2)}, min(vUv.y, 1.-vUv.y)*${PRINT.h.toFixed(2)});
    col = mix(col, vec3(1.,.68,.17), glow*(1.-smoothstep(.04,.095,edge)));
    // Found: one amber sweep across the sheet, not a dissolve.
    if(sweep > 0. && sweep < 1.){
      float d = abs((vUv.x+vUv.y)*.5 - (sweep*1.4-.2));
      col = mix(col, vec3(1.,.74,.24), (1.-smoothstep(0.,.13,d))*.8);
    }
    col = mix(col, vec3(.05,.15,.3), dim);
    float alpha = opacity;
    if(mirror>.5) alpha *= .62;
    col = mix(col, vec3(.06,.2,.4), smoothstep(30.,70.,vDepth));
    gl_FragColor = vec4(col, alpha);
  }`;

const threadShader = {
  vertexShader: `varying float u; void main(){ u=uv.x; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
  fragmentShader: `
    uniform vec3 color; uniform float progress, opacity, pulse, time; varying float u;
    void main(){
      if(u>progress) discard;
      float spark = pulse*smoothstep(.09,0.,abs(u-fract(time*.45)));
      gl_FragColor = vec4(mix(color, vec3(1.), spark*.8), opacity+spark);
    }`,
};

const REPORT_AT = [0, 3.3, 4.6];
const HANG = new THREE.PlaneGeometry(PRINT.w, PRINT.h, 10, 12).translate(0, -PRINT.h / 2, 0);
const PEG = new THREE.BoxGeometry(0.075, 0.24, 0.09);
const SLIP = new THREE.PlaneGeometry(1.28, 0.28);

export class HallView {
  constructor(host, clock, { reduced, onPick }) {
    this.clock = clock;
    this.reduced = reduced;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    // Colours are painted as they should appear; no colour-space conversion.
    THREE.ColorManagement.enabled = false;
    this.renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
    this.renderer.setClearColor('#0d3363');
    this.ratio = Math.min(devicePixelRatio, 1.5);
    this.renderer.setPixelRatio(this.ratio);
    this.canvas = this.renderer.domElement;
    this.canvas.setAttribute('aria-hidden', 'true');
    host.replaceChildren(this.canvas);
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(36, 1, 0.1, 120);
    this.time = { value: 0 };
    this.room = buildRoom(this.time);
    this.scene.add(this.room.group);
    this.prints = new Map();
    this.threadMeshes = new Map();
    this.rowGroup = new THREE.Group();
    this.scene.add(this.rowGroup);
    this.pegMaterial = new THREE.MeshBasicMaterial({ color: '#d9c9a3' });
    this.hotPeg = new THREE.MeshBasicMaterial({ color: AMBER });
    this.model = null;
    this.layout = null;
    this.safe = 0;
    this.insets = () => ({ top: 0, right: 0, bottom: 0, left: 0 });
    this.base = new THREE.Vector3(0, 2, 10);
    this.shots = 0;
    this.look = new THREE.Vector3(0, 4, 0);
    this.camera.position.set(0, 2, 10);
    this.offset = new THREE.Vector2();
    this.spec = { kind: 'overview' };
    this.dirty = true;
    this.slow = 0;
    this.lens = 'stored';
    this.held = 0;
    this.sheet = null;
    this.proofs = [];
    this.staged = null;
    this.drips = [];
    this.dripGeometry = new THREE.PlaneGeometry(0.028, 0.13);
    this.dripMaterial = new THREE.MeshBasicMaterial({ color: '#cfe6fb', transparent: true, opacity: 0.85 });

    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enabled = false;
    this.controls.enableDamping = !reduced;
    this.controls.minDistance = 2.5;
    this.controls.maxDistance = 60;
    this.controls.maxPolarAngle = Math.PI * 0.56;
    this.controls.minPolarAngle = Math.PI * 0.22;
    this.controls.minAzimuthAngle = -0.9;
    this.controls.maxAzimuthAngle = 0.9;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener('change', () => {
      this.dirty = true;
      // Panning stops at the edge of the room, so that the prints can never be lost altogether.
      const bounds = this.layout?.bounds;
      if (!bounds) return;
      const target = this.controls.target;
      const back = target.clone().clamp(new THREE.Vector3(...bounds.min), new THREE.Vector3(...bounds.max)).sub(target);
      if (back.lengthSq() > 1e-8) {
        target.add(back);
        this.camera.position.add(back);
      }
    });

    const ray = new THREE.Raycaster();
    let down = null;
    this.canvas.addEventListener('pointerdown', (e) => (down = [e.clientX, e.clientY]));
    this.canvas.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 8) return;
      const box = this.canvas.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - box.left) / box.width) * 2 - 1, 1 - ((e.clientY - box.top) / box.height) * 2), this.camera);
      const hit = ray.intersectObjects([...this.prints.values()].map((p) => p.mesh))[0];
      if (hit) onPick(hit.object.userData.id);
    });
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(host);
    this.host = host;
    this.resize();
  }

  destroy() {
    this.clearProof();
    this.clearReport();
    this.observer.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.canvas.remove();
  }

  get portrait() {
    return this.host.clientWidth < this.host.clientHeight * 0.9;
  }

  /** New size for the canvas; the camera keeps what it was doing. */
  fit() {
    const w = this.host.clientWidth || 1;
    const h = this.host.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  }

  resize() {
    this.fit();
    if (this.model && this.wasPortrait !== this.portrait) this.setModel(this.model);
    // While the viewer is steering, the camera is theirs.
    if (!this.controls.enabled) this.shot(this.spec, 0);
  }

  // -- prints ---------------------------------------------------------------------------------

  face(item, model) {
    const [source, g] = canvas(...PRINT_PX);
    drawPrint(g, item, { marks: model.hot.includes(item.id) ? model.marks : [], target: model.target, lens: this.lens });
    const t = texture(source);
    return { key: this.faceKey(item, model), t };
  }

  faceKey(item, model) {
    return [item.state, item.shown, item.stored, this.lens, model.target, model.hot.includes(item.id) ? model.marks.join() : ''].join('|');
  }

  /** Show what Meko holds ('stored') or what a reader with the vault is given ('reader'). */
  setLens(lens, animate = true) {
    if (lens === this.lens) return Promise.resolve();
    this.lens = lens;
    return this.model ? this.setModel(this.model, { animate }) : Promise.resolve();
  }

  createPrint(item, model) {
    const { key, t } = this.face(item, model);
    const uniforms = {
      time: this.time, phase: { value: (this.prints.size * 1.7) % 6.28 }, mirror: { value: 0 }, sway: { value: this.reduced ? 0 : 1 },
      map: { value: t }, next: { value: t }, blend: { value: 0 }, wipe: { value: 0 }, sweep: { value: 0 }, warm: { value: 0 }, wet: { value: 0 }, glow: { value: 0 }, dim: { value: 0 }, opacity: { value: 1 },
    };
    const material = new THREE.ShaderMaterial({ uniforms, vertexShader, fragmentShader, side: THREE.DoubleSide, transparent: true });
    const mesh = new THREE.Mesh(HANG, material);
    mesh.userData.id = item.id;
    mesh.frustumCulled = false;
    const mirrorMaterial = material.clone();
    mirrorMaterial.uniforms = { ...uniforms, mirror: { value: 1 } };
    mirrorMaterial.depthWrite = false;
    const mirror = new THREE.Mesh(HANG, mirrorMaterial);
    mirror.frustumCulled = false;
    mirror.renderOrder = 1;
    const pegs = [-0.45, 0.45].map((x) => {
      const peg = new THREE.Mesh(PEG, this.pegMaterial);
      peg.position.set(x, -0.02, 0.09);
      mesh.add(peg);
      return peg;
    });
    this.scene.add(mesh, mirror);
    return { mesh, mirror, pegs, uniforms, key, item, lens: this.lens, home: new THREE.Vector3(), away: false };
  }

  redraw(print, item, model) {
    const { key, t } = this.face(item, model);
    print.key = key;
    print.lens = this.lens;
    print.uniforms.next.value = t;
    return (seconds) =>
      this.clock.tween(seconds, (v) => (print.uniforms.blend.value = v), ease.linear).then(() => {
        if (print.uniforms.next.value !== t) return;
        print.uniforms.map.value.dispose();
        print.uniforms.map.value = t;
        print.uniforms.blend.value = 0;
      });
  }

  /** Where the i-th of n prints floats while it is washed: in front of the camera, over the trough. */
  basin(i, n) {
    const cols = Math.min(n, this.portrait ? 3 : 7);
    const row = Math.floor(i / cols);
    const inRow = Math.min(cols, n - row * cols);
    return new THREE.Vector3((i - row * cols - (inRow - 1) / 2) * 1.66, WATER_Y + 1.62 + row * 1.45, TROUGH_Z + 0.15 - row * 1.1);
  }

  /** Water running off a sheet. */
  drip(mesh, count = 7) {
    for (let i = 0; i < count; i++) {
      const drop = new THREE.Mesh(this.dripGeometry, this.dripMaterial);
      const x = mesh.position.x + (((i * 0.618) % 1) - 0.5) * PRINT.w * 0.9;
      const from = mesh.position.y - PRINT.h * Math.cos(mesh.rotation.x) + 0.05;
      const z = mesh.position.z - PRINT.h * Math.sin(mesh.rotation.x) + 0.03;
      drop.visible = false;
      this.scene.add(drop);
      this.clock
        .tween(0.55, (v) => {
          drop.visible = true;
          drop.position.set(x, from + (WATER_Y - from) * v * v, z);
        }, ease.linear, i * 0.17)
        .then(() => {
          if (i % 2 === 0) this.room.splash(x, z, 0.3);
          this.scene.remove(drop);
        });
    }
  }

  /** Take the prints down to the water, let them change there one by one, and hang them back.
   * The camera goes with them, whoever asked for the change. */
  async wash(changes, model) {
    const clock = this.clock;
    // With one print the camera keeps its pace exactly, or the print leaves the frame on the way.
    const one = changes.length === 1;
    const framed = this.shot({ kind: 'basin', count: changes.length }, one ? 1.5 : 1.6);
    sound.water();
    const flights = changes.map(({ print, item }, i) => {
      print.away = true;
      const change = this.redraw(print, item, model);
      const from = print.mesh.position.clone();
      const float = this.basin(i, changes.length);
      const move = (a, b, lift, tilt) => (v) => {
        print.mesh.position.lerpVectors(a, b, v);
        print.mesh.position.y += Math.sin(v * Math.PI) * lift;
        print.mesh.rotation.x = tilt(v);
      };
      return { print, change, float, down: move(from, float, 1, (v) => -0.72 * v), back: () => move(float, print.home, 0.6, (v) => -0.72 * (1 - v)) };
    });
    await Promise.all([framed, ...flights.map((f, i) => clock.tween(1.5, f.down, ease.inOut, i * 0.12))]);
    await Promise.all(
      flights.map(async (f, i) => {
        await clock.wait(i * 0.45);
        this.room.splash(f.float.x, f.float.z - 0.2, 0.9);
        sound.drop();
        clock.tween(1.1, (v) => (f.print.uniforms.wet.value = v), ease.out);
        await f.change(1.9);
        this.room.splash(f.float.x + 0.25, f.float.z + 0.3, 0.6);
      }),
    );
    await clock.wait(0.7);
    this.shot({ kind: 'ids', ids: changes.map((c) => c.item.id) }, one ? 1.4 : 1.6);
    await Promise.all(
      flights.map((f, i) => {
        const back = f.back();
        clock.wait(i * 0.08 + 0.15).then(() => this.drip(f.print.mesh));
        return clock.tween(1.4, back, ease.inOut, i * 0.08);
      }),
    );
    for (const { print } of flights) {
      print.away = false;
      print.mesh.position.copy(print.home);
      print.mesh.rotation.x = 0;
      clock.tween(3, (v) => (print.uniforms.wet.value = 1 - v), ease.linear);
    }
    sound.peg();
  }

  /** Where a print belongs just now: its peg, or its place on the line of traces. */
  home(id) {
    return this.staged?.get(id) ?? this.layout?.prints.get(id);
  }

  /** Bring these prints forward on to one line that runs back into the room, in the order given.
   * Null lets them go home with the next model. */
  stage(ids) {
    if (!ids) {
      this.staged = null;
      this.rowGroup.visible = true;
      return Promise.resolve();
    }
    const step = this.portrait ? 1.62 : 1.78;
    this.staged = new Map(ids.map((id, i) => [id, [(i - (ids.length - 1) / 2) * step, 4.15, 5.8 - i * Math.min(0.5, 3.6 / ids.length)]]));
    return this.model ? this.setModel(this.model, { animate: true }) : Promise.resolve();
  }

  setModel(model, { animate = false } = {}) {
    this.model = model;
    this.wasPortrait = this.portrait;
    this.layout = layout(model, this.portrait);
    const done = [];
    const seconds = animate && !this.reduced ? 1 : 0;
    const seen = new Set();
    let arriving = 0;
    const washes = [];
    for (const item of model.items) {
      const [x, y, z] = this.home(item.id);
      seen.add(item.id);
      let print = this.prints.get(item.id);
      const fresh = !print;
      if (fresh) {
        print = this.createPrint(item, model);
        this.prints.set(item.id, print);
      }
      const previous = print.item.state;
      print.item = item;
      print.home.set(x, y, z);
      if (fresh) {
        const delay = seconds ? arriving++ * 0.22 : 0;
        const mesh = print.mesh;
        mesh.visible = !seconds;
        mesh.position.copy(print.home);
        done.push(
          this.clock.tween(seconds * 1.1, (v) => {
            mesh.visible = true;
            mesh.position.set(x, y + (1 - v) * 1.6, z + (1 - v) * 0.8);
            mesh.rotation.x = Math.sin(v * Math.PI * 3) * (1 - v) * 0.35;
            print.uniforms.opacity.value = Math.min(1, v * 3);
          }, ease.out, delay).then(() => seconds && sound.peg()),
        );
      } else if (print.key !== this.faceKey(item, model)) {
        if (seconds && (item.state === 'washed' || item.state === 'sealed') && previous !== item.state) {
          washes.push({ print, item });
        } else if (print.lens !== this.lens) {
          print.uniforms.wipe.value = 1;
          done.push(this.redraw(print, item, model)(seconds * 1.5).then(() => (print.uniforms.wipe.value = 0)));
        } else {
          // A stamp develops; being found is only an amber sweep, so that dissolving stays the wash's own.
          const stamped = previous !== item.state;
          done.push(this.redraw(print, item, model)(stamped ? seconds * 0.9 : 0));
        }
      }
      if (!fresh && !print.away && !washes.some((w) => w.print === print) && !print.mesh.position.equals(print.home)) {
        const from = print.mesh.position.clone();
        done.push(this.clock.tween(seconds, (v) => print.mesh.position.lerpVectors(from, print.home, v)));
      }
      const glow = model.hot.includes(item.id) && item.state !== 'washed' ? 1 : 0;
      const dim = this.staged ? (this.staged.has(item.id) ? 0 : 0.8) : model.target && !item.about.includes(model.target) ? 0.62 : 0;
      print.pegs.forEach((p) => (p.material = model.target && item.about.includes(model.target) ? this.hotPeg : this.pegMaterial));
      const warm = model.safelight && model.target && item.about.includes(model.target) ? 1 : 0;
      const [g0, d0, w0] = [print.uniforms.glow.value, print.uniforms.dim.value, print.uniforms.warm.value];
      if (glow && !g0 && seconds) done.push(this.clock.tween(1.1, (v) => (print.uniforms.sweep.value = v % 1), ease.linear));
      if (g0 !== glow || d0 !== dim || w0 !== warm)
        done.push(this.clock.tween(seconds * 0.8, (v) => {
          print.uniforms.glow.value = g0 + (glow - g0) * v;
          print.uniforms.dim.value = d0 + (dim - d0) * v;
          print.uniforms.warm.value = w0 + (warm - w0) * v;
        }));
    }
    for (const [id, print] of this.prints)
      if (!seen.has(id)) {
        this.scene.remove(print.mesh, print.mirror);
        print.uniforms.map.value.dispose();
        print.mesh.material.dispose();
        print.mirror.material.dispose();
        this.prints.delete(id);
      }
    if (washes.length) done.push(this.wash(washes, model));
    this.rows(model);
    this.rowGroup.visible = !this.staged;
    done.push(this.drawThreads(model, seconds));
    const safe = model.safelight ? 1 : 0;
    if (safe !== this.safe) {
      const from = this.safe;
      this.safe = safe;
      done.push(this.clock.tween(seconds * 1.6, (v) => this.room.setSafe(from + (safe - from) * v)));
    }
    this.dirty = true;
    return Promise.all(done);
  }

  rows(model) {
    const team = model.items.some((i) => i.about.length !== 1);
    const key = JSON.stringify([this.layout.rows, model.target, model.people.map((p) => [p.name, p.status]), team]);
    if (key === this.rowKey) return;
    this.rowKey = key;
    for (const child of [...this.rowGroup.children]) {
      child.material.map?.dispose();
      child.material.dispose();
      child.geometry.dispose();
      this.rowGroup.remove(child);
    }
    const cord = () => new THREE.MeshBasicMaterial({ color: '#b9d2ec', transparent: true, opacity: 0.75 });
    // Nothing hangs, and no name is shown, until there is someone to hang it for.
    for (const row of model.people.length ? this.layout.rows : []) {
      const half = row.width / 2;
      const points = [...Array(13)].map((_, i) => {
        const t = i / 12;
        return new THREE.Vector3(row.x - half + t * row.width, row.y - 0.05 + (2 * t - 1) ** 2 * 0.14 - 0.05, row.z + 0.02);
      });
      this.rowGroup.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points), 30, 0.014, 5), cord()));
      if (!row.tag || (row.key === 'team' && !team)) continue;
      const person = model.people.find((p) => p.subject_id === row.key);
      const erased = person && !person.name;
      const [source, g] = canvas(640, 128);
      drawTag(g, person ? (person.name ?? 'name erased') : 'The team’s shared work', erased, row.key === model.target);
      const tag = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 0.52), new THREE.MeshBasicMaterial({ map: texture(source), transparent: true }));
      tag.position.set(row.x, row.y + 0.3, row.z + 0.06);
      this.rowGroup.add(tag);
      if (row.key !== model.target) continue;
      // A pool of safelight on the wall behind their line.
      const [glow, gg] = canvas(128, 128);
      const radial = gg.createRadialGradient(64, 64, 0, 64, 64, 64);
      radial.addColorStop(0, 'rgba(255,178,60,0.34)');
      radial.addColorStop(1, 'rgba(255,178,60,0)');
      gg.fillStyle = radial;
      gg.fillRect(0, 0, 128, 128);
      const pool = new THREE.Mesh(new THREE.PlaneGeometry(row.width + 4.5, 5.5), new THREE.MeshBasicMaterial({ map: texture(glow), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
      pool.position.set(row.x, row.y - 1, row.z - 0.35);
      this.rowGroup.add(pool);
    }
  }

  drawThreads(model, seconds) {
    const done = [];
    const wanted = new Set();
    let drawn = 0;
    for (const { from, to } of threads(model)) {
      if (from.state === 'washed' || to.state === 'washed') continue;
      if (this.staged && !(this.staged.has(from.id) && this.staged.has(to.id))) continue;
      const id = `${from.id}>${to.id}`;
      const a = this.home(from.id);
      const b = this.home(to.id);
      const signature = `${a}|${b}`;
      const hot = model.hot.includes(from.id) && model.hot.includes(to.id);
      wanted.add(id);
      let mesh = this.threadMeshes.get(id);
      if (mesh && mesh.userData.signature !== signature) {
        this.removeThread(id);
        mesh = null;
      }
      if (!mesh) {
        const start = new THREE.Vector3(a[0], a[1] - PRINT.h + 0.12, a[2] + 0.1);
        const end = new THREE.Vector3(b[0], b[1] - PRINT.h + 0.12, b[2] + 0.1);
        const sag = Math.min(0.75, 0.2 + start.distanceTo(end) * 0.07);
        const curve = new THREE.CubicBezierCurve3(start, start.clone().add(new THREE.Vector3(0, -sag, 0.7)), end.clone().add(new THREE.Vector3(0, -sag, 0.7)), end);
        const material = new THREE.ShaderMaterial({
          ...threadShader,
          transparent: true,
          depthWrite: false,
          uniforms: { time: this.time, color: { value: new THREE.Color(CHALK) }, progress: { value: seconds ? 0 : 1 }, opacity: { value: 0.5 }, pulse: { value: 0 } },
        });
        mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 36, 0.013, 5), material);
        mesh.userData.signature = signature;
        this.scene.add(mesh);
        this.threadMeshes.set(id, mesh);
        if (seconds) done.push(this.clock.tween(1.1, (v) => (material.uniforms.progress.value = v), ease.inOut, 0.3 + drawn++ * 0.12));
      }
      const u = mesh.material.uniforms;
      u.color.value.set(hot ? AMBER : CHALK);
      u.opacity.value = hot ? 0.95 : model.target ? 0.14 : 0.5;
      u.pulse.value = hot && !this.reduced ? 1 : 0;
    }
    for (const id of this.threadMeshes.keys()) if (!wanted.has(id)) this.removeThread(id);
    return Promise.all(done);
  }

  removeThread(id) {
    const mesh = this.threadMeshes.get(id);
    this.scene.remove(mesh);
    mesh.geometry.dispose();
    mesh.material.dispose();
    this.threadMeshes.delete(id);
  }

  // -- effects --------------------------------------------------------------------------------

  /** One paper slip per query the attacker really sent, thrown at the person's line. */
  volley(queries, ids) {
    if (this.reduced || !queries.length) return Promise.resolve();
    const targets = ids.map((id) => this.prints.get(id)?.home).filter(Boolean);
    if (!targets.length) return Promise.resolve();
    return Promise.all(
      queries.map((query, i) => {
        const [source, g] = canvas(512, 112);
        drawSlip(g, query);
        const map = texture(source);
        const slip = new THREE.Mesh(SLIP, new THREE.MeshBasicMaterial({ map, side: THREE.DoubleSide, transparent: true }));
        const hit = targets[i % targets.length].clone().add(new THREE.Vector3(Math.sin(i * 7) * 0.45, -0.5 - ((i * 0.37) % 1), 0.2));
        const start = hit.clone().add(new THREE.Vector3(Math.sin(i * 3.1) * 7, 1.5 + Math.cos(i) * 2, 9));
        const land = new THREE.Vector3(hit.x, WATER_Y, TROUGH_Z - 0.6 + ((i * 0.61) % 1) * 1.6);
        slip.visible = false;
        this.scene.add(slip);
        const delay = i * 0.3;
        return this.clock
          .tween(1.3, (v) => {
            slip.visible = true;
            slip.position.lerpVectors(start, hit, v);
            slip.rotation.set((1 - v) * 1.2, Math.sin(i) * (1 - v), Math.sin(i * 2) * 0.3);
          }, ease.linear, delay)
          .then(() =>
            this.clock.tween(0.8, (v) => {
              slip.position.lerpVectors(hit, land, v * v);
              slip.rotation.set(-1.5 * v, i, v * 3);
              slip.material.opacity = 1 - v * v;
            }, ease.linear),
          )
          .then(() => {
            if (i % 3 === 0) this.room.splash(land.x, land.z, 0.5);
            this.scene.remove(slip);
            slip.material.dispose();
            map.dispose();
          });
      }),
    );
  }

  /** A slow amber sweep while the eraser is at work. */
  busy(on) {
    if (on && !this.sweep) {
      this.sweep = new THREE.Mesh(
        new THREE.PlaneGeometry(1.1, 13),
        new THREE.ShaderMaterial({
          transparent: true,
          depthWrite: false,
          blending: THREE.AdditiveBlending,
          vertexShader: `varying vec2 u; void main(){ u=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }`,
          fragmentShader: `varying vec2 u; void main(){ gl_FragColor=vec4(vec3(1.,.66,.15)*pow(1.-abs(u.x-.5)*2.,3.)*.55*smoothstep(1.,.7,u.y), 1.); }`,
        }),
      );
      this.sweep.position.set(0, 5.5, 0.8);
      this.scene.add(this.sweep);
    } else if (!on && this.sweep) {
      this.scene.remove(this.sweep);
      this.sweep.material.dispose();
      this.sweep.geometry.dispose();
      this.sweep = null;
      this.dirty = true;
    }
  }

  // -- camera ---------------------------------------------------------------------------------

  /** The points a shot has to hold, and the angle they are seen from. */
  framing(spec) {
    const points = [];
    const corners = (min, max) => {
      for (const x of [min[0], max[0]]) for (const y of [min[1], max[1]]) for (const z of [min[2], max[2]]) points.push(new THREE.Vector3(x, y, z));
    };
    const print = ([x, y, z], head = 0.55, pad = 0) => corners([x - PRINT.w / 2 - pad, y - PRINT.h - pad, z], [x + PRINT.w / 2 + pad, y + head, z]);
    const tag = (row) => corners([row.x - 1.3, row.y + 0.04, row.z], [row.x + 1.3, row.y + 0.57, row.z]);
    // Three-quarter views: the lines stand at different depths and slide against each other.
    let direction = new THREE.Vector3(0.42, 0.17, 1);
    if (spec.kind === 'ids') {
      direction = new THREE.Vector3((spec.side ?? 0.45) * (this.portrait ? 0.35 : 1), 0.12, 1);
      for (const id of spec.ids) {
        const home = this.home(id);
        if (home) print(home, 0.55, this.portrait ? 0.14 : 0.1);
      }
    } else if (spec.kind === 'report') {
      const [x, y, z] = REPORT_AT;
      corners([x - 1.75, y - 2.25, z], [x + 1.75, y + 2.25, z]);
      direction = new THREE.Vector3(this.portrait ? 0.04 : 0.14, 0.06, 1);
    } else if (spec.kind === 'proof') {
      for (const sheet of this.proofs) {
        const { x, y, z } = sheet.position;
        corners([x - 1.6, y - 1.45, z], [x + 1.6, y + 1.45, z]);
      }
      direction = new THREE.Vector3(this.portrait ? 0.05 : 0.2, 0.08, 1);
    } else if (spec.kind === 'basin') {
      const half = Math.min(spec.count, this.portrait ? 3 : 7) * 0.85;
      const up = Math.floor((spec.count - 1) / (this.portrait ? 3 : 7));
      corners([-half, 0.05, TROUGH_Z - 0.3], [half, 2.4 + up * 1.45, TROUGH_Z + 1.2]);
      direction = new THREE.Vector3(0.05, 0.5, 1);
    } else if (spec.kind === 'low') {
      corners([-4.5, 0, -1], [4.5, 5, 0]);
      direction = new THREE.Vector3(-0.6, -0.08, 1);
    } else {
      if (spec.kind === 'title') direction = new THREE.Vector3(-0.48, 0.1, 1);
      if (this.portrait) direction.x *= 0.3;
      for (const home of this.layout?.prints.values() ?? []) print(home);
      for (const row of this.layout?.rows ?? []) if (row.tag && this.model.people.length) tag(row);
    }
    if (!points.length) corners([-7, 0, -3], [7, 9, 0]);
    return { points, direction: direction.normalize() };
  }

  /** One unbroken move along the thread, from each record to what was made from it. */
  trail(ids, onArrive, seconds) {
    const homes = ids.map((id) => this.home(id)).filter(Boolean);
    const arrive = (i) => onArrive(ids[i], i);
    if (this.reduced || homes.length < 2) {
      ids.forEach((_, i) => arrive(i));
      return this.shot({ kind: 'ids', ids }, 0);
    }
    this.spec = { kind: 'ids', ids };
    this.controls.enabled = false;
    const focals = homes.map(([x, y, z]) => new THREE.Vector3(x, y - PRINT.h * 0.5, z));
    const path = new THREE.CatmullRomCurve3(focals, false, 'centripetal');
    const { w, h, insets } = this.room2d();
    const tan = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const freeW = Math.max(0.3, (w - insets.left - insets.right) / w);
    // The caption grows by the facts found on the way, so room is left for them.
    const freeH = Math.max(0.25, (h - insets.top - insets.bottom - 50) / h);
    // Near enough to read, with the neighbours in the corner of the eye.
    const distance = Math.max((this.portrait ? 1.75 : 3.6) / 2 / (tan * this.camera.aspect * freeW), 2.7 / 2 / (tan * freeH));
    const view = (t) => {
      const focal = path.getPoint(t);
      // Three-quarters on, looking down the line, so that what comes next waits in depth.
      const side = (-0.62 + 0.3 * t) * (this.portrait ? 0.25 : 1);
      return { focal, position: new THREE.Vector3(side, 0.14, 1).normalize().multiplyScalar(distance).add(focal) };
    };
    const offset = new THREE.Vector2((insets.right - insets.left) / 2, (insets.bottom - insets.top) / 2);
    const from = { p: this.camera.position.clone(), l: this.look.clone(), o: this.offset.clone() };
    const shot = ++this.shots;
    this.trailing = shot;
    let next = 0;
    const move = (v) => {
      if (this.shots !== shot) return;
      const along = v * (ids.length - 1);
      while (next < ids.length && along >= next - 0.3) arrive(next++);
      const to = view(v);
      this.base.copy(to.position);
      this.camera.position.copy(to.position);
      this.look.copy(to.focal);
      this.held = 0;
      this.dirty = true;
    };
    const start = view(0);
    return this.clock
      .tween(1.3, (v) => {
        if (this.shots !== shot) return;
        this.base.lerpVectors(from.p, start.position, v);
        this.camera.position.copy(this.base);
        this.look.lerpVectors(from.l, start.focal, v);
        this.offset.lerpVectors(from.o, offset, v);
        this.dirty = true;
      })
      // Gentle at both ends, steady between: no stop at each print.
      .then(() => this.clock.tween(seconds, move, (t) => t * 0.6 + 0.4 * t * t * (3 - 2 * t)))
      .then(() => {
        while (next < ids.length) arrive(next++);
        this.trailing = 0;
      });
  }

  /** The canvas and what the overlays take of it. */
  room2d() {
    const insets = this.insets();
    this.framed = JSON.stringify(insets);
    return { w: this.host.clientWidth || 1, h: this.host.clientHeight || 1, insets };
  }

  /** Sun-print paper: flat until exposed, then the picture comes up. */
  developing(map) {
    return new THREE.ShaderMaterial({
      transparent: true,
      side: THREE.DoubleSide,
      uniforms: { map: { value: map }, done: { value: 0 }, time: this.time },
      vertexShader: `varying vec2 u; uniform float time; void main(){ u=uv; vec3 p=position; p.z+=sin(uv.x*3.14159)*.12+sin(time+uv.x*3.)*.03*(1.-uv.y); gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.); }`,
      fragmentShader: `
        uniform sampler2D map; uniform float done, time; varying vec2 u; ${CAUSTIC}
        float hash(vec2 p){ return fract(sin(dot(p,vec2(41.3,289.1)))*43758.5453); }
        float noise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
          return mix(mix(hash(i),hash(i+vec2(1,0)),f.x), mix(hash(i+vec2(0,1)),hash(i+1.),f.x), f.y); }
        void main(){
          vec4 a = texture2D(map, u);
          if(a.a < .5) discard;
          // Unexposed paper, pale blue and mottled where it was brushed on; the picture comes up out of it, blotch by blotch.
          vec3 raw = mix(vec3(.54,.66,.77), vec3(.74,.82,.89), noise(u*vec2(2.5,3.5))*.7 + u.y*.3) + (noise(u*90.)-.5)*.035;
          float n = noise(u*vec2(3.,4.))*.6 + noise(u*13.)*.25 + (1.-u.y)*.3;
          float t = done*1.6 - .25;
          float in_ = smoothstep(n-.12, n+.12, t);
          vec3 col = mix(raw, a.rgb, in_);
          col = mix(col, vec3(.07,.36,.45), (1.-smoothstep(0.,.2,abs(n-t)))*.6);
          col += vec3(.25,.4,.55)*caustic(u*7., time)*.16*(1.-in_*.6);
          gl_FragColor = vec4(col, 1.);
        }`,
    });
  }

  /** Before and after, as two large prints hung in the room. The second stays unexposed until proofAfter(). */
  proof(first, { before, after }) {
    this.clearProof();
    const said = (n, tail) => `${n === 1 ? 'answer' : 'answers'} ${tail}`;
    const sheets = [
      [`Before: asked for ${first}’s name, phone and email`, before, said(before, 'led to them')],
      ['After the wash: the same questions again', after, said(after, after === 1 ? 'leads to them now' : 'lead to them now')],
    ];
    const still = this.reduced ? 0 : 1;
    this.proofs = sheets.map(([lead, n, rest], i) => {
      const [source, g] = canvas(...PROOF_PX);
      drawProof(g, lead, n, rest, i === 0);
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(3, 2.7, 14, 10), this.developing(texture(source)));
      if (this.portrait) mesh.position.set(0, i ? 2.3 : 5.15, 5);
      else {
        mesh.position.set(i ? 1.7 : -1.7, 3.3, i ? 4.6 : 5.4);
        mesh.rotation.y = i ? -0.16 : 0.16;
      }
      mesh.renderOrder = 3;
      this.scene.add(mesh);
      return mesh;
    });
    this.rowGroup.visible = false;
    for (const thread of this.threadMeshes.values()) thread.visible = false;
    for (const print of this.prints.values()) print.uniforms.dim.value = 0.7;
    this.room.splash(0, 3.5, 1);
    sound.water(2);
    this.expose(0, 0.4 * still);
    return this.shot({ kind: 'proof' }, 1.6 * still);
  }

  expose(i, delay = 0) {
    const uniforms = this.proofs[i]?.material.uniforms;
    if (uniforms) this.clock.tween(this.reduced ? 0 : 1.6, (v) => (uniforms.done.value = v), ease.linear, delay);
  }

  proofAfter() {
    this.expose(1);
  }

  clearProof() {
    if (!this.proofs.length) return;
    for (const mesh of this.proofs) {
      this.scene.remove(mesh);
      mesh.material.uniforms.map.value.dispose();
      mesh.material.dispose();
      mesh.geometry.dispose();
    }
    this.proofs = [];
    this.rowGroup.visible = !this.staged;
    this.fadeRoom(null);
    this.dirty = true;
  }

  /** The report as a large print that comes out of the trough and develops. */
  develop(report, proof) {
    this.clearReport();
    const [source, g] = canvas(...REPORT_PX);
    drawReport(g, report, proof);
    const map = texture(source);
    const material = this.developing(map);
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 4.43, 16, 16), material);
    const [x, y, z] = REPORT_AT;
    mesh.renderOrder = 3;
    this.scene.add(mesh);
    this.sheet = mesh;
    this.fadeRoom(0.72);
    const still = this.reduced ? 0 : 1;
    const framed = this.shot({ kind: 'report' }, 1.8 * still);
    this.room.splash(x, z, 1);
    sound.water(3.2);
    const rise = this.clock.tween(1.8 * still, (v) => mesh.position.set(x, y - 4.6 * (1 - v), z), ease.out);
    const up = this.clock.tween(3.6 * still, (v) => (material.uniforms.done.value = v), ease.linear, 0.9 * still);
    return Promise.all([framed, rise, up]);
  }

  clearReport() {
    if (!this.sheet) return;
    this.scene.remove(this.sheet);
    this.sheet.material.uniforms.map.value.dispose();
    this.sheet.material.dispose();
    this.sheet.geometry.dispose();
    this.sheet = null;
    this.fadeRoom(null);
    this.dirty = true;
  }

  /** Dim every print behind the report, or put each back as the model has it. */
  fadeRoom(dim) {
    for (const print of this.prints.values()) {
      const target = this.model?.target;
      print.uniforms.dim.value = dim ?? (target && !print.item.about.includes(target) ? 0.62 : 0);
    }
    for (const mesh of this.rowGroup.children) mesh.visible = dim === null;
    for (const mesh of this.threadMeshes.values()) mesh.visible = dim === null;
    for (const print of this.prints.values()) print.mesh.visible = dim === null;
  }

  shot(spec, seconds = 2.6) {
    this.spec = spec;
    this.controls.enabled = false;
    if (spec.kind !== 'proof') this.clearProof();
    const { points, direction } = this.framing(spec);
    if (spec.kind !== 'report' && this.sheet) this.clearReport();
    const { w, h, insets } = this.room2d();
    const shot = ++this.shots;
    const freeW = Math.max(0.3, (w - insets.left - insets.right) / w);
    const freeH = Math.max(0.25, (h - insets.top - insets.bottom) / h);
    const tan = Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    const [tx, ty] = [tan * this.camera.aspect * freeW, tan * freeH];
    // The nearest camera from which every point falls inside the part of the screen the overlays leave.
    const right = new THREE.Vector3(0, 1, 0).cross(direction).normalize();
    const up = direction.clone().cross(right);
    const middle = new THREE.Box3().setFromPoints(points).getCenter(new THREE.Vector3());
    const local = points.map((p) => p.clone().sub(middle)).map((p) => [p.dot(right), p.dot(up), p.dot(direction)]);
    const span = (axis, t) => [Math.max(...local.map((p) => p[axis] + p[2] * t)), Math.min(...local.map((p) => p[axis] - p[2] * t))];
    const [across, high] = [span(0, tx), span(1, ty)];
    const distance = Math.max((across[0] - across[1]) / 2 / tx, (high[0] - high[1]) / 2 / ty, 3) * 1.04;
    const centre = middle.addScaledVector(right, (across[0] + across[1]) / 2).addScaledVector(up, (high[0] + high[1]) / 2);
    const position = centre.clone().addScaledVector(direction, distance);
    position.y = Math.max(position.y, 0.8);
    const offset = new THREE.Vector2((insets.right - insets.left) / 2, (insets.bottom - insets.top) / 2);
    const from = { p: this.camera.position.clone(), l: this.look.clone(), o: this.offset.clone() };
    const duration = this.reduced ? 0 : seconds;
    this.arrives = this.clock.now + duration;
    return this.clock.tween(duration, (v) => {
      if (this.shots !== shot) return;
      this.base.lerpVectors(from.p, position, v);
      this.camera.position.copy(this.base);
      this.look.lerpVectors(from.l, centre, v);
      this.offset.lerpVectors(from.o, offset, v);
      this.held = 0;
      this.dirty = true;
    });
  }

  /** Frame the current shot again if the overlays have changed size since. */
  reframe(seconds = 1.2) {
    // A move along the thread is never cut short, and a slow push keeps its pace.
    if (this.controls.enabled || this.trailing === this.shots) return;
    if (JSON.stringify(this.insets()) !== this.framed) this.shot(this.spec, Math.max(seconds, (this.arrives ?? 0) - this.clock.now));
  }

  explore(on) {
    if (on) {
      this.shot(this.spec, 0);
      this.controls.target.copy(this.look);
      this.controls.enabled = true;
      this.controls.update();
    } else this.controls.enabled = false;
  }

  /** Keyboard movement in explore mode. */
  nudge(dx, dy, zoom = 1) {
    if (!this.controls.enabled) return;
    const move = new THREE.Vector3(dx, dy, 0);
    this.camera.position.add(move);
    this.controls.target.add(move);
    this.camera.position.sub(this.controls.target).multiplyScalar(zoom).add(this.controls.target);
    this.controls.update();
    this.dirty = true;
  }

  render(dt) {
    const still = this.clock.paused || this.reduced;
    if (!still) this.time.value += dt;
    if (still && !this.dirty && !this.clock.jobs.size && !this.controls.enabled) return;
    this.dirty = false;
    const t = this.time.value;
    this.room.animate(t);
    if (!still) this.held += dt;
    for (const print of this.prints.values()) {
      print.mirror.position.copy(print.mesh.position);
      print.mirror.rotation.copy(print.mesh.rotation);
      print.mirror.visible = print.mesh.visible && !print.away;
    }
    if (this.sweep) this.sweep.position.x = Math.sin(t * 1.5) * 6.5;
    const w = this.host.clientWidth || 1;
    const h = this.host.clientHeight || 1;
    this.camera.setViewOffset(w, h, this.offset.x, this.offset.y, w, h);
    if (this.controls.enabled) this.controls.update();
    else {
      // A slow dolly to either side, so that the lines slide against each other while a frame is held.
      if (!this.reduced) {
        const reach = this.base.distanceTo(this.look) * (this.portrait ? 0.008 : 0.024);
        // A held frame keeps creeping in, so that nothing ever stands still.
        const creep = 1 - (this.portrait ? 0.02 : 0.06) * Math.min(1, this.held / 9);
        this.camera.position.copy(this.base).sub(this.look).multiplyScalar(creep).add(this.look);
        this.camera.position.x += Math.sin(t * 0.21) * reach;
        this.camera.position.y += Math.sin(t * 0.29) * reach * 0.35;
      }
      this.camera.lookAt(this.look);
    }
    this.renderer.render(this.scene, this.camera);
    // A machine that cannot keep up gets fewer pixels rather than fewer frames.
    this.slow = dt > 0.045 ? this.slow + 1 : Math.max(0, this.slow - 1);
    if (this.slow > 40 && this.ratio > 0.75) {
      this.ratio = Math.max(0.75, this.ratio - 0.25);
      this.renderer.setPixelRatio(this.ratio);
      this.fit();
      this.slow = 0;
    }
  }
}
