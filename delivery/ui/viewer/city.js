import { Streamlit } from "streamlit-component-lib";
import {
  AmbientLight, BoxGeometry, CanvasTexture, Color, ConeGeometry, CylinderGeometry, DirectionalLight,
  Group, InstancedMesh, Mesh, MeshBasicMaterial, MeshStandardMaterial, Object3D, OrthographicCamera,
  Plane, Raycaster, RingGeometry, SRGBColorSpace, Scene, Sprite, SpriteMaterial, Vector2, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const byId = (id) => document.getElementById(id);
const viewport = byId("viewport");
const status = byId("status");
const play = byId("play");
const range = byId("frame");
const topView = byId("top-view");
const resetView = byId("reset-view");
const colors = {
  terrain: ["#485f70", "#8aaf70", "#b78965", "#56a9c9"],
  names: ["Road", "Grass", "Mud", "Ford"],
  building: "#879ba9",
  depot: "#4584d1",
  stop: "#e1a734",
  agent: "#267df1",
  rival: "#ed5759",
  route: "#009975",
  preview: "#a6c5cf",
};
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

let viewer;
let data;
let cityKey;
let routeKey;
let frame = 0;
let frameRequest;
let viewHeight;

function tilePosition(cell, city, height = 0) {
  const center = (city.grid.length - 1) / 2;
  return new Vector3(cell[1] - center, height, cell[0] - center);
}

function tileReport(row, col) {
  const terrain = data.city.grid[row]?.[col];
  if (terrain === undefined) {
    byId("coordinates").textContent = "";
    return;
  }
  const label = terrain < 0
    ? "Blocked"
    : `${colors.names[terrain]} · Cost ${data.city.costs[terrain]}`;
  byId("coordinates").textContent = `Row ${row} · Col ${col} · ${label}`;
}

function cleanGroup(group) {
  const resources = new Set();
  group.traverse((item) => {
    if (item.geometry) resources.add(item.geometry);
    if (item.material?.map) resources.add(item.material.map);
    if (item.material) resources.add(item.material);
    if (item.isInstancedMesh) resources.add(item);
  });
  for (const resource of resources) resource.dispose();
  group.clear();
}

function batch(group, geometry, pieces, material = new MeshStandardMaterial({ roughness: 0.86 })) {
  if (!pieces.length) {
    geometry.dispose();
    material.dispose();
    return null;
  }
  const mesh = new InstancedMesh(geometry, material, pieces.length);
  const transform = new Object3D();
  const color = new Color();
  pieces.forEach(({ x, y, z, width, height, depth, shade, rotation = 0 }, index) => {
    transform.position.set(x, y, z);
    transform.scale.set(width, height, depth);
    transform.rotation.y = rotation;
    transform.updateMatrix();
    mesh.setMatrixAt(index, transform.matrix);
    mesh.setColorAt(index, color.set(shade));
  });
  mesh.instanceMatrix.needsUpdate = true;
  mesh.instanceColor.needsUpdate = true;
  group.add(mesh);
  return mesh;
}

const boxes = (group, pieces, material) => batch(group, new BoxGeometry(), pieces, material);
const piece = (x, y, z, width, height, depth, shade, rotation) => ({
  x, y, z, width, height, depth, shade, rotation,
});

function marker(label, shade) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext("2d");
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  const tag = new Sprite(new SpriteMaterial({ map: texture, depthTest: false, transparent: true }));
  tag.scale.set(1.26, 1.26, 1.26);
  tag.renderOrder = 3;
  let color;
  tag.userData.draw = (nextColor) => {
    if (color === nextColor) return;
    color = nextColor;
    ctx.clearRect(0, 0, 128, 128);
    ctx.shadowColor = "#182d4b60";
    ctx.shadowBlur = 8;
    ctx.beginPath();
    ctx.arc(64, 60, 39, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.lineWidth = 4;
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.font = "700 51px system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, 64, 60);
    texture.needsUpdate = true;
  };
  tag.userData.draw(shade);
  return tag;
}

function buildTerrain(group, city) {
  const pavement = [];
  const details = [];
  const trees = [];
  const stopTags = [];
  const n = city.grid.length;
  pavement.push(piece(0, -0.46, 0, n + 0.45, 0.48, n + 0.45, "#365069"));
  pavement.push(piece(0, -0.69, 0, n + 0.66, 0.13, n + 0.66, "#a6bdcb"));
  const facades = ["#91a8b8", "#7592a8", "#b2bdc4", "#667f95", "#94a6ad"];
  const parkColors = ["#688e65", "#548653", "#7d9f60", "#5e8f68"];
  const tileColor = new Color();
  for (let row = 0; row < n; row += 1) {
    for (let col = 0; col < n; col += 1) {
      const terrain = city.grid[row][col];
      const { x, z } = tilePosition([row, col], city);
      const pattern = (row * 97 + col * 43 + row * col * 7) % 113;
      const shade = terrain < 0 ? "#b6c5cf" : colors.terrain[terrain];
      tileColor.set(shade).multiplyScalar(0.94 + (pattern % 15) / 100);
      pavement.push(piece(x, -0.11, z, .975, .22, .975, tileColor.getHex()));
      if (terrain < 0) {
        const height = .5 + (pattern % 11) * .105;
        const width = .60 + (pattern % 3) * .07;
        const depth = .57 + (pattern % 4) * .06;
        const wall = facades[pattern % facades.length];
        details.push(piece(x, height / 2, z, width, height, depth, wall));
        details.push(piece(x, height + .035, z, width + .034, .076, depth + .034, "#d3e0e6"));
        details.push(piece(x + .11, height + .092, z - .1, .22, .09, .19, "#6d869b"));
        for (let y = .18; y < height - .12; y += .20) {
          for (const offset of [-.16, .08]) {
            const windowShade = pattern % 4 === 0 ? "#f7d992" : "#c7dce9";
            details.push(piece(x + offset, y, z + depth / 2, .093, .064, .012, windowShade));
            details.push(piece(x + width / 2, y, z + offset, .012, .064, .089, windowShade));
          }
        }
      } else if (terrain === 0) {
        const north = city.grid[row - 1]?.[col] === 0;
        const east = city.grid[row]?.[col + 1] === 0;
        const south = city.grid[row + 1]?.[col] === 0;
        const west = city.grid[row]?.[col - 1] === 0;
        if (north && south && !east && !west) details.push(piece(x, .006, z, .028, .012, .34, "#aec5cc"));
        if (east && west && !north && !south) details.push(piece(x, .006, z, .34, .012, .028, "#aec5cc"));
      } else if (terrain === 1 && pattern % 3 !== 0) {
        const offset = pattern % 2 ? .29 : -.31;
        details.push(piece(x + offset, .10, z - .29, .055, .20, .055, "#765c43"));
        const height = .34 + (pattern % 4) * .06;
        trees.push(piece(x + offset, height * .5 + .09, z - .29, .3, height, .3, parkColors[pattern % 4]));
      } else if (terrain === 3) {
        for (const offset of [-.24, .17]) {
          details.push(piece(x + offset, .006, z - offset, .25, .012, .017, "#9bd1df", .18));
        }
      } else if (terrain === 2) {
        details.push(piece(x - .28, .009, z + .18, .22, .018, .08, "#a47555", .32));
      }
    }
  }
  for (const [label, cell, shade] of [["D", city.start, colors.depot],
    ...city.stops.map((cell, index) => [String(index + 1), cell, colors.stop])]) {
    const { x, z } = tilePosition(cell, city);
    details.push(piece(x, .048, z, .72, .095, .72, shade, Math.PI / 4));
    const tag = marker(label, shade);
    tag.position.set(x, .92, z);
    group.add(tag);
    if (label !== "D") stopTags.push(tag);
  }
  boxes(group, pavement);
  boxes(group, details);
  batch(group, new ConeGeometry(.5, 1, 5), trees);
  return stopTags;
}

function van(shade, label) {
  const group = new Group();
  const body = new Group();
  boxes(body, [
    piece(0, .20, 0, .45, .22, .67, shade),
    piece(0, .34, .09, .40, .19, .41, shade),
    piece(0, .34, -.145, .33, .115, .10, "#cce3ee"),
    piece(0, .18, -.34, .33, .055, .021, "#f3e8ae"),
    piece(0, .18, .34, .32, .043, .018, "#9e2539"),
  ]);
  const roofPieces = label === "C"
    ? [piece(0, .49, .13, .27, .12, .27, "#ffca63"), piece(0, .56, .13, .055, .025, .28, "#704220")]
    : [piece(0, .46, .06, .35, .085, .09, "#fff3dd")];
  const detail = boxes(body, roofPieces);
  batch(body, new CylinderGeometry(.5, .5, 1, 9).rotateZ(Math.PI / 2),
    [-.232, .232].flatMap((x) => [-.185, .195].map((z) => piece(x, .097, z, .07, .165, .165, "#263641"))));
  const tag = marker(label, shade);
  const halo = new Mesh(new RingGeometry(.48, .66, 32).rotateX(-Math.PI / 2),
    new MeshBasicMaterial({color: shade}));
  halo.position.y = .10;
  tag.renderOrder = 4;
  group.add(body, halo, tag);
  group.userData.sizeAvatar = (large, unitsPerPixel) => {
    body.scale.setScalar(large ? 1.8 : 1);
    detail.visible = large;
    halo.visible = large;
    tag.position.y = large ? 2.2 : 1.58;
    tag.scale.setScalar(large ? Math.max(2.2, unitsPerPixel * 46) : 1.03);
  };
  return group;
}

function routeMesh(group, city, path, shade, altitude, width) {
  const blocks = path.slice(1).map((cell, index) => {
    const a = tilePosition(path[index], city);
    const b = tilePosition(cell, city);
    const length = a.distanceTo(b);
    return piece((a.x + b.x) / 2, altitude, (a.z + b.z) / 2, width, .047, length + width, shade,
      Math.atan2(b.x - a.x, b.z - a.z));
  });
  return boxes(group, blocks, new MeshBasicMaterial());
}

function createScene() {
  const renderer = new WebGLRenderer({ antialias: true, powerPreference: "low-power" });
  renderer.domElement.tabIndex = 0;
  renderer.domElement.setAttribute("aria-label", "3D city. Drag to orbit or use arrow keys to pan.");
  viewport.append(renderer.domElement);
  renderer.outputColorSpace = SRGBColorSpace;
  const scene = new Scene();
  scene.background = new Color("#e2ecf6");
  scene.add(new AmbientLight("#eff7ff", 1.15));
  const sun = new DirectionalLight("#fff4dd", 2.0);
  sun.position.set(-16, 30, 12);
  scene.add(sun);
  const fill = new DirectionalLight("#b3cee9", .55);
  fill.position.set(12, 9, -14);
  scene.add(fill);
  const camera = new OrthographicCamera(-1, 1, 1, -1, .1, 200);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.maxPolarAngle = Math.PI * .48;
  controls.minZoom = .55;
  controls.maxZoom = 4.5;
  controls.listenToKeyEvents(renderer.domElement);
  const terrain = new Group();
  const paths = new Group();
  const courier = van(colors.agent, "C");
  const rival = van(colors.rival, "R");
  scene.add(terrain, paths, courier, rival);
  const raycaster = new Raycaster();
  const floor = new Plane(new Vector3(0, 1, 0), 0);
  let trail;
  let city;
  let stopTags = [];
  let arrival = [];

  const draw = () => {
    if (!viewport.clientWidth || !viewport.clientHeight) return;
    const unitsPerPixel = (camera.top - camera.bottom) / (camera.zoom * viewport.clientHeight);
    courier.userData.sizeAvatar(data.large_avatars, unitsPerPixel);
    rival.userData.sizeAvatar(data.large_avatars, unitsPerPixel);
    renderer.render(scene, camera);
    const north = new Vector3(0, 0, -1).project(camera).sub(new Vector3().project(camera));
    byId("north-arrow").style.transform = `rotate(${Math.atan2(north.x * viewport.clientWidth,
      north.y * viewport.clientHeight)}rad)`;
  };
  const resize = () => {
    if (!city || !viewport.clientWidth) return;
    const { clientWidth: width, clientHeight: height } = viewport;
    const ratio = width / height;
    const half = Math.max(city.grid.length * .54, city.grid.length * .71 / ratio);
    Object.assign(camera, { top: half, bottom: -half, left: -half * ratio, right: half * ratio });
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(width, height, false);
    draw();
  };
  const reset = (overhead = false) => {
    if (!city) return;
    const n = city.grid.length;
    camera.position.set(overhead ? 0 : n * .74, n * 1.03, overhead ? .001 : n * .87);
    camera.zoom = 1;
    controls.target.set(0, 0, 0);
    controls.update();
    camera.updateProjectionMatrix();
    topView.setAttribute("aria-pressed", String(overhead));
    draw();
  };
  controls.addEventListener("change", draw);
  resetView.addEventListener("click", () => reset());
  topView.addEventListener("click", () => reset(topView.getAttribute("aria-pressed") !== "true"));
  renderer.domElement.addEventListener("pointermove", (event) => {
    if (!city) return;
    const rect = renderer.domElement.getBoundingClientRect();
    raycaster.setFromCamera(new Vector2((event.clientX - rect.left) * 2 / rect.width - 1,
      1 - (event.clientY - rect.top) * 2 / rect.height), camera);
    const point = raycaster.ray.intersectPlane(floor, new Vector3());
    if (point) {
      const center = (city.grid.length - 1) / 2;
      tileReport(Math.round(point.z + center), Math.round(point.x + center));
    }
  });
  renderer.domElement.addEventListener("pointerleave", () => { byId("coordinates").textContent = ""; });
  renderer.domElement.addEventListener("webglcontextlost", (event) => {
    event.preventDefault();
    status.textContent = "The 3D renderer lost its graphics context. Select the 2D map or reload.";
    status.hidden = false;
  });
  renderer.domElement.addEventListener("webglcontextrestored", () => {
    status.hidden = true;
    draw();
  });
  new ResizeObserver(resize).observe(viewport);

  function pose(actor, history, fallback, position) {
    const index = Math.floor(position);
    const before = history?.[index] ?? fallback;
    actor.visible = Boolean(before);
    if (!before) return;
    const after = history?.[index + 1] ?? before;
    const a = tilePosition(before, city);
    const b = tilePosition(after, city);
    actor.position.copy(a).lerp(b, position - index);
    const previous = history?.[index - 1];
    const delta = b.clone().sub(a);
    if (delta.lengthSq() === 0 && previous) delta.copy(a).sub(tilePosition(previous, city));
    if (delta.lengthSq() > 0) actor.rotation.y = Math.atan2(-delta.x, -delta.z);
  }

  return {
    build(nextCity) {
      city = nextCity;
      cleanGroup(terrain);
      stopTags = buildTerrain(terrain, city);
      reset();
      resize();
    },
    routes() {
      cleanGroup(paths);
      arrival = city.stops.map(([row, col]) => data.route.findIndex((cell) => cell[0] === row && cell[1] === col));
      routeMesh(paths, city, data.planned_route, colors.preview, .079, .125);
      if (data.route_kind === "planned") {
        trail = routeMesh(paths, city, data.route, colors.route, .11, .15);
      } else {
        routeMesh(paths, city, data.route, "#91c8b8", .096, .105);
        trail = routeMesh(paths, city, data.route, colors.route, .123, .16);
      }
    },
    render(position) {
      if (trail) trail.count = data.route_kind === "planned"
        ? data.route.length - 1 : Math.min(Math.floor(position), data.route.length - 1);
      pose(courier, data.route, data.agent, position);
      pose(rival, data.rival_route, data.rival, position);
      stopTags.forEach((tag, index) => {
        const delivered = (data.delivered_mask & (1 << index)) && arrival[index] >= 0 && position >= arrival[index];
        tag.userData.draw(delivered ? "#2f8657" : colors.stop);
      });
      draw();
    },
  };
}

function createFallback() {
  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-label", "2D city fallback");
  viewport.append(canvas);
  const ctx = canvas.getContext("2d");
  resetView.hidden = topView.hidden = true;
  byId("controls-help").textContent = "WebGL is unavailable. The 2D map remains interactive.";

  function draw(position) {
    if (!data || !viewport.clientWidth) return;
    const { clientWidth: width, clientHeight: height } = viewport;
    canvas.width = width;
    canvas.height = height;
    const n = data.city.grid.length;
    const cell = (Math.min(width, height) - 24) / n;
    const ox = (width - cell * n) / 2;
    const oy = (height - cell * n) / 2;
    const center = ([r, c]) => [ox + (c + .5) * cell, oy + (r + .5) * cell];
    data.city.grid.forEach((row, r) => row.forEach((terrain, c) => {
      ctx.fillStyle = terrain < 0 ? colors.building : colors.terrain[terrain];
      ctx.fillRect(ox + c * cell, oy + r * cell, cell - .5, cell - .5);
    }));
    for (const [path, color] of [[data.planned_route, colors.preview],
      [data.route.slice(0, data.route_kind === "planned" ? data.route.length : Math.floor(position) + 1), colors.route]]) {
      ctx.beginPath();
      path.forEach((point) => ctx.lineTo(...center(point)));
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(2, cell / 4);
      ctx.stroke();
    }
    const dots = [[data.city.start, colors.depot, "D"],
      ...data.city.stops.map((stop, i) => [stop, colors.stop, String(i + 1)]),
      [data.route[Math.floor(position)] ?? data.agent, colors.agent, "C", true],
      [data.rival_route[Math.floor(position)] ?? data.rival, colors.rival, "R", true]];
    for (const [point, shade, label, actor] of dots) {
      if (!point) continue;
      const [x, y] = center(point);
      const radius = actor && data.large_avatars ? Math.max(11, cell * .77) : cell * .39;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fillStyle = shade;
      ctx.fill();
      if (actor) {
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      ctx.fillStyle = "#fff";
      ctx.font = `700 ${Math.max(8, radius * 1.28)}px system-ui`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(label, x, y);
    }
    canvas.onpointermove = (event) => {
      const rect = canvas.getBoundingClientRect();
      tileReport(Math.floor((event.clientY - rect.top - oy) / cell), Math.floor((event.clientX - rect.left - ox) / cell));
    };
    canvas.onpointerleave = () => { byId("coordinates").textContent = ""; };
  }
  new ResizeObserver(() => draw(frame)).observe(viewport);
  return { build() {}, routes() {}, render: draw };
}

function updateFrame(position) {
  frame = position;
  if (data.replay) {
    range.value = String(Math.floor(position));
    byId("frame-status").textContent = `Step ${Math.floor(position)} / ${Math.max(0, data.route.length - 1)}`;
  }
  viewer.render(position);
}

function stopPlayback() {
  cancelAnimationFrame(frameRequest);
  frameRequest = undefined;
  play.textContent = frame >= data.route.length - 1 ? "Replay" :
    (data.route_kind === "planned" ? "Play preview" : "Play");
}

function startPlayback(start) {
  const final = data.route.length - 1;
  if (final <= 0) return;
  const from = start >= final ? 0 : start;
  const began = performance.now();
  const duration = Math.max(45, data.delay_ms || 90);
  play.textContent = "Pause";
  const animate = (now) => {
    const position = Math.min(final, from + (now - began) / duration);
    updateFrame(position);
    if (position < final) frameRequest = requestAnimationFrame(animate);
    else stopPlayback();
  };
  frameRequest = requestAnimationFrame(animate);
}

play.addEventListener("click", () => {
  if (frameRequest !== undefined) stopPlayback();
  else startPlayback(frame);
});
range.addEventListener("input", () => {
  updateFrame(Number(range.value));
  stopPlayback();
});

function onRender(event) {
  const next = event.detail.args.scene;
  if (!next || !next.city?.grid?.length) return;
  const newCityKey = JSON.stringify(next.city);
  const newRouteKey = JSON.stringify([next.route, next.planned_route, next.rival_route, next.route_kind]);
  const changed = newCityKey !== cityKey || newRouteKey !== routeKey || next.frame !== data?.frame
    || next.title !== data?.title;
  const auto = next.autoplay_from !== null && (changed || data?.autoplay_from !== next.autoplay_from);
  data = next;
  if (!viewer) {
    try { viewer = createScene(); }
    catch { viewer = createFallback(); }
  }
  if (newCityKey !== cityKey) viewer.build(data.city);
  if (newCityKey !== cityKey || newRouteKey !== routeKey) viewer.routes();
  cityKey = newCityKey;
  routeKey = newRouteKey;
  byId("title").textContent = data.title;
  byId("detail").textContent = `${data.city.id} · ${data.city.grid.length} × ${data.city.grid.length} · ${data.city.stops.length} stops`;
  byId("stamp").textContent = data.stamp;
  byId("rival-legend").hidden = !(data.rival || data.rival_route.some(Boolean));
  byId("route-legend").hidden = data.route.length < 2;
  byId("route-label").textContent = data.route_kind === "planned" ? "Planned route" : "Executed route";
  byId("playback").hidden = !data.replay || data.route.length < 2;
  range.max = String(Math.max(0, data.route.length - 1));
  status.hidden = true;
  if (changed || auto) {
    updateFrame(data.frame);
    stopPlayback();
    if (auto && !reducedMotion.matches) startPlayback(data.autoplay_from);
  }
}

new ResizeObserver(() => {
  const height = Math.ceil(document.body.getBoundingClientRect().height);
  if (height && height !== viewHeight) {
    viewHeight = height;
    Streamlit.setFrameHeight(height);
  }
}).observe(document.body);
Streamlit.events.addEventListener(Streamlit.RENDER_EVENT, onRender);
Streamlit.setComponentReady();
