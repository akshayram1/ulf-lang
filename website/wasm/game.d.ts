// Made by ulf from game.ulf. Do not edit.
// Whole numbers of 64 bits come back as bigint, because number cannot hold them all.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).

export function won(b: (number | bigint)[], p: number | bigint): boolean;
export function can_play(b: (number | bigint)[], at: number | bigint): boolean;
export function full(b: (number | bigint)[]): boolean;
export function best_move(b: (number | bigint)[]): bigint;
