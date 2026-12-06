// Shared motion presets for the design mockup, so every surface moves the same way.
import type { Transition } from "motion/react";

export const spring: Transition = { type: "spring", stiffness: 420, damping: 36, mass: 0.8 };
export const soft: Transition = { type: "spring", stiffness: 260, damping: 30 };
export const ease: Transition = { duration: 0.28, ease: [0.22, 1, 0.36, 1] };

export const rise = {
  initial: { opacity: 0, y: 8, filter: "blur(4px)" },
  animate: { opacity: 1, y: 0, filter: "blur(0px)" },
  exit: { opacity: 0, y: -4, filter: "blur(2px)" },
  transition: ease,
};

export const pop = {
  initial: { opacity: 0, scale: 0.97, y: -4 },
  animate: { opacity: 1, scale: 1, y: 0 },
  exit: { opacity: 0, scale: 0.98, y: -2 },
  transition: spring,
};

export const collapse = {
  initial: { height: 0, opacity: 0 },
  animate: { height: "auto", opacity: 1 },
  exit: { height: 0, opacity: 0 },
  transition: soft,
};
