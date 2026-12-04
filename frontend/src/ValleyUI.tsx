import type { CSSProperties, ReactNode } from "react";
import dogMark from "./assets/valley/lucky-mark.png";

const icons = {
  home: ["...ooo...", "..onnno..", ".onnnnno.", "onnnnnnno", ".obpppbo.", ".obgppbo.", ".obgpbbo.", ".ooooooo."],
  book: [".ooo.ooo.", "opppooppo", "opnpoopno", "opppooppo", "opnpoopno", "opppooppo", ".ooo.ooo."],
  map: [".ggo.ggo.", "ggoggyogo", "go.gg.ogg", "goobb.ogo", "go.gboogg", "go.gg.ogo", ".go.ggoo."],
  shop: [".ooooooo.", ".nknknkn.", "onknknkno", ".ooooooo.", ".obbpbbo.", ".obgpboo.", ".obgpboo.", ".ooooooo."],
  chat: [".ooooooo.", "opppppppo", "opbpbpbpo", "opppppppo", ".oooooo..", "..oo.....", "..o......"],
  board: ["..ooo....", ".obnoboo.", "opooooopo", "opgpppppo", "opggnbbpo", "opgpppppo", "opggnbbpo", ".ooooooo."],
  coin: ["..oooo...", ".oyyyyo..", "oyyyknyo.", "oyyknnyo.", "oyyknnyo.", "oyyyknyo.", ".oyyyyo..", "..oooo..."],
  heart: [".oo..oo..", "okkookko.", "oknkkkko.", ".okkkko..", "..okko...", "...oo...."],
  star: ["....o....", "...oyo...", "oooyyyooo", ".oykkyyo.", "..oyyyo..", "..oyoyo..", ".oo...oo."],
  leaf: ["......oo.", "....oogo.", "...oggggo", "..oggygo.", ".oggygo..", ".oggoo...", ".oogo....", "o........"],
  steps: ["...oo....", "..oggo...", "..oggo...", "...oo.oo.", ".....oggo", ".oo..oggo", "oggo..oo.", ".oo......"],
  flame: ["....o....", "...ono...", "...onno..", ".o.onnno.", "ononnnno.", "onynynyno", ".onyyyno.", "..ooooo.."],
  moon: ["...oooo..", "..oyyoo..", ".oyyo....", ".oyyo....", ".oyyoo.oo", "..oyyyyyo", "...ooooo."],
  activity: [".oo...oo.", "oggogoggo", ".ogggggo.", "..ogogo..", "...ogo..."],
  strength: ["oo.....oo", "ooboooboo", "oggbbbggo", "ooboooboo", "oo.....oo"],
  rest: ["..ooooo..", ".obbbbbo.", "oppppbbbo", "oppppbbbo", "ooooooooo", "o.......o"],
  food: [".o.....o.", "ogo...ogo", "ogo...ogo", ".o....ogo", ".o....oo.", ".o.....o.", ".o.....o."],
  check: ["........o", ".......og", "......ogo", "o....ogo.", "go..ogo..", ".googo...", "..ggo....", "...o....."],
  fish: ["..ooo...o", ".obgbo.oo", "obpbgobgo", ".obgbo.oo", "..ooo...o"],
  bone: [".oo...oo.", "opooooopo", "oppbbbppo", ".ooooooo.", "opp...ppo", ".oo...oo."],
  feather: ["......oo.", "....ooyo.", "...oynno.", "..oynno..", ".onnyo...", ".oyoo....", "o........"],
  ball: ["..ooooo..", ".onkknko.", "onnknkkoo", "onknkknko", "oknknknko", ".oknnkko.", "..ooooo.."],
  scarf: [".oooooo..", "oknknkno.", "oknknkno.", ".ooookno.", "....okno.", "....onno.", "....oooo."],
  bed: ["..ooooo..", ".okkkkko.", "oppppkkko", "onnnnnnno", "ooooooooo"],
  picture: ["ooooooooo", "onpppppno", "onpypppno", "onppgppno", "onpgbgpno", "onggbggno", "onpppppno", "ooooooooo"],
  postcard: ["ooooooooo", "oppppppno", "opppppnno", "opobpppno", "oppppppno", "opbbpppno", "ooooooooo"],
} as const;

const colors = { o: "#392923", n: "#bd7548", p: "#fff0c0", b: "#63a8b5", g: "#63804b", y: "#ffc85d", k: "#c7524c" };
const pixelPaths = Object.fromEntries(Object.entries(icons).map(([icon, rows]) => {
  const byColor: Record<string, string> = {};
  rows.forEach((row, y) => [...row].forEach((color, x) => {
    if (color === ".") return;
    byColor[color] = (byColor[color] ?? "") + `M${x} ${y}h1v1h-1z`;
  }));
  return [icon, Object.entries(byColor)];
}));

export type PixelName = keyof typeof icons;

export function PixelIcon({ name, size = 22 }: { name: PixelName; size?: number }) {
  return <svg aria-hidden="true" viewBox="0 0 9 9" width={size} height={size} shapeRendering="crispEdges" className="pixel-icon">
    {pixelPaths[name].map(([color, path]) => <path key={color} fill={colors[color as keyof typeof colors]} d={path} />)}
  </svg>;
}

export function ValleyMark({ className }: { className?: string }) {
  return <img className={className} src={dogMark} alt="" width="64" height="64" />;
}

export function WoodTag({ children, tone = "neutral" }: {
  children: ReactNode;
  tone?: "neutral" | "pending" | "active" | "warning";
}) {
  return <span className={`wood-tag wood-tag--${tone}`}>{children}</span>;
}

export function ValleyClouds() {
  return <div className="valley-clouds" aria-hidden="true">
    {[0, 1].map(i => <svg key={i} viewBox="0 0 28 9" shapeRendering="crispEdges" style={{ "--cloud": i } as CSSProperties}>
      <path fill="#fff1d8" d="M0 6h4V4h5V2h3V0h7v2h3v2h4v2h2v2H0z"/>
      <path fill="#c9e2e9" d="M0 7h5v1h13V7h10v2H0z"/>
    </svg>)}
  </div>;
}
