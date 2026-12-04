import { useEffect, useState, type CSSProperties } from "react";
import dogSheet from "./assets/valley/dog-sprites.png";
import catSheet from "./assets/valley/cat-sprites.png";

const rows = { idle: 0, sit: 1, walk: 2, run: 3, sleep: 4, happy: 5, pet: 6, reward: 7 } as const;
export type PetPose = keyof typeof rows;
type PetStage = "baby" | "youth" | "adult";
type Species = "cat" | "dog";
const poseName: Record<PetPose, string> = {
  idle: "待机", sit: "坐下", walk: "走路", run: "跑步",
  sleep: "休息", happy: "开心", pet: "抚摸", reward: "庆祝",
};

export default function PetArt({
  species = "dog", stage = "baby", pose = "idle",
}: {
  species?: Species;
  stage?: PetStage;
  pose?: PetPose;
}) {
  const style = {
    "--sprite-sheet": `url("${species === "cat" ? catSheet : dogSheet}")`,
    "--sprite-row": `${rows[pose] * 100 / 7}%`,
  } as CSSProperties;
  return <span role="img" aria-label={`${species === "cat" ? "猫咪" : "小狗"}伙伴 · ${{ baby: "幼崽", youth: "少年", adult: "成年" }[stage]}形象`}
    data-pose={pose} className={`pet-sprite pet-sprite--${stage}`} style={style} />;
}

export type PetCue = { pose: PetPose };
const playground = [
  ["sit", "坐下"],
  ["walk", "散步"],
  ["run", "奔跑"],
] as const;

export function ValleyPet({ species, stage, resting, cue }: {
  species: Species; stage: PetStage; resting: boolean; cue: PetCue | null;
}) {
  const [local, setLocal] = useState<PetCue | null>(null);
  const [finishedCue, setFinishedCue] = useState<PetCue | null>(null);
  const shownCue = cue !== finishedCue ? cue : null;
  const pose = shownCue?.pose ?? local?.pose ?? (resting ? "sleep" : "idle");
  useEffect(() => {
    if (!shownCue) return;
    const timer = window.setTimeout(() => setFinishedCue(shownCue), 1400);
    return () => window.clearTimeout(timer);
  }, [shownCue]);
  useEffect(() => {
    if (!local) return;
    const timer = window.setTimeout(() => setLocal(null), 1700);
    return () => window.clearTimeout(timer);
  }, [local]);
  return (
    <div className="valley-pet">
      <button type="button" className="pet-touch" onClick={() => setLocal({ pose: "pet" })} aria-label="轻拍伙伴">
        <PetArt species={species} stage={stage} pose={pose} />
      </button>
      <div className="pet-play" aria-label="场景互动">
        {playground.map(([action, label]) => <button key={action} type="button"
          aria-pressed={pose === action} onClick={() => setLocal({ pose: action })}>{label}</button>)}
      </div>
      <span className="pet-pose-label">{poseName[pose]} · 点击伙伴轻拍</span>
    </div>
  );
}
