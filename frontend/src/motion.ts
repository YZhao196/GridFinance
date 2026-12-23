// anime.js drives the JS-side motion (figures counting, chart reveals, staggered cards,
// tile entrances); CSS keeps the transitions it owns. Every helper honours the app's
// no-anim switch and the OS reduced-motion preference.
import { animate, cubicBezier, stagger } from "animejs";

const enter = cubicBezier(0, 0, 0.38, 0.9);
const exit = cubicBezier(0.2, 0, 1, 0.9);

export const motionOff = () =>
  typeof document !== "undefined" &&
  (document.body.classList.contains("no-anim") ||
    !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);

/** Count a figure from one value to another; returns a cancel function. */
export function countTo(from: number, to: number, onUpdate: (v: number) => void, duration = 700): () => void {
  if (motionOff() || from === to) {
    onUpdate(to);
    return () => {};
  }
  const box = { value: from };
  const anim = animate(box, {
    value: to,
    duration,
    ease: "outCubic",
    onUpdate: () => onUpdate(box.value),
  });
  return () => anim.cancel();
}

/** A chart or grid arriving: 400ms, up 4px. Matches the mockup's reveal. */
export function revealIn(el: HTMLElement | null, duration = 400) {
  if (!el || motionOff()) return;
  animate(el, { opacity: [0, 1], y: [4, 0], duration, ease: enter });
}

/** Cards arriving one after another, 18ms apart. */
export function staggerIn(els: ArrayLike<Element>, duration = 240, delay = 18) {
  if (!els.length || motionOff()) return;
  animate(Array.from(els), { opacity: [0, 1], y: [6, 0], duration, ease: enter, delay: stagger(delay) });
}

/** A toast arriving: 240ms, up 8px. */
export function slideIn(el: HTMLElement | null, duration = 240) {
  if (!el || motionOff()) return;
  animate(el, { opacity: [0, 1], y: [8, 0], duration, ease: enter });
}

/** A tile (or any surface) arriving: 240ms scale from 96%. */
export function popIn(el: HTMLElement | null, duration = 240) {
  if (!el || motionOff()) return;
  // A leftover transform would make the tile the containing block of its fixed options menu.
  animate(el, { opacity: [0, 1], scale: [0.96, 1], duration, ease: enter, onComplete: () => el.style.removeProperty("transform") });
}

/** A tile leaving: 110ms fade and shrink, then `done`. */
export function fadeOut(el: HTMLElement | null, done: () => void, duration = 110) {
  if (!el || motionOff()) {
    done();
    return;
  }
  animate(el, { opacity: [1, 0], scale: [1, 0.96], duration, ease: exit, onComplete: done });
}
